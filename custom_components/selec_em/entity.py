"""Base entity for Selec meters."""

from __future__ import annotations

from dataclasses import dataclass
from typing import TYPE_CHECKING, Any, override

from homeassistant.const import EntityCategory
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers import device_registry as dr
from homeassistant.helpers.entity import EntityDescription
from homeassistant.helpers.update_coordinator import CoordinatorEntity
from modbus_connection import ModbusError

from .const import DOMAIN, GROUP_ENERGY, GROUP_LIVE, MANUFACTURER
from .coordinator import SelecConfigEntry, SelecCoordinator
from .selec_em_modbus import EM4M, SelecWriteError

if TYPE_CHECKING:
    from .selec_em_modbus import SelecMeter


@dataclass(frozen=True, kw_only=True)
class SelecEntityDescription(EntityDescription):
    """Describe a Selec entity."""

    group: str = GROUP_LIVE
    """Which coordinator polls the entity: live or energy."""

    components: tuple[str, ...] = ("live",)
    """The meter components that must have answered for the entity to be available."""


def device_info(entry: SelecConfigEntry) -> dr.DeviceInfo:
    """Describe the meter as a device."""
    meter = entry.runtime_data.meter
    info = dr.DeviceInfo(
        identifiers={(DOMAIN, entry.entry_id)},
        manufacturer=MANUFACTURER,
        model=meter.model,
        name=entry.title,
    )
    if isinstance(meter, EM4M) and meter.serial_number:
        info["serial_number"] = meter.serial_number
    return info


class SelecEntity(CoordinatorEntity[SelecCoordinator]):
    """An entity of one Selec meter."""

    _attr_has_entity_name = True
    entity_description: SelecEntityDescription

    def __init__(
        self, entry: SelecConfigEntry, description: SelecEntityDescription
    ) -> None:
        """Initialize the entity."""
        runtime = entry.runtime_data
        super().__init__(
            runtime.live if description.group == GROUP_LIVE else runtime.energy
        )
        self.entity_description = description
        # The entry id, not the bus and unit id: those change on reconfigure.
        self._attr_unique_id = f"{entry.entry_id}_{description.key}"
        self._attr_device_info = device_info(entry)

    @property
    @override
    def available(self) -> bool:
        """Whether every component the entity reads answered the last poll."""
        if not super().available or self.coordinator.data is None:
            return False
        return not any(
            name in self.coordinator.data.failed
            for name in self.entity_description.components
        )


@dataclass(frozen=True, kw_only=True)
class SelecSettingDescription(SelecEntityDescription):
    """Describe a meter setting, read with each energy poll and writable."""

    group: str = GROUP_ENERGY
    component: str = "settings"
    """The meter component that holds the setting."""
    field: str
    """The setting's field in that component."""

    def served_by(self, meter: SelecMeter) -> bool:
        """Whether the meter serves the setting's component."""
        return getattr(meter, self.component, None) is not None

    def read(self, meter: SelecMeter) -> Any:
        """Return the setting from the last poll; ``None`` before one."""
        component = getattr(meter, self.component, None)
        return None if component is None else getattr(component, self.field)


class SelecSettingEntity(SelecEntity):
    """A setting of a Selec meter, written to the meter and read back."""

    _attr_entity_category = EntityCategory.CONFIG
    entity_description: SelecSettingDescription

    @property
    def setting(self) -> Any:
        """The setting's value from the last read."""
        return self.entity_description.read(self.coordinator.meter)

    async def async_write(self, value: int) -> None:
        """Write the setting, confirm the meter kept it and show it."""
        description = self.entity_description
        try:
            await self.coordinator.meter.async_write_setting(
                description.component, description.field, value
            )
        except SelecWriteError as err:
            raise HomeAssistantError(
                translation_domain=DOMAIN,
                translation_key="setting_not_kept",
                translation_placeholders={"error": str(err)},
            ) from err
        except (ModbusError, ValueError) as err:
            raise HomeAssistantError(
                translation_domain=DOMAIN,
                translation_key="setting_not_written",
                translation_placeholders={"error": str(err)},
            ) from err
        self.coordinator.async_update_listeners()
