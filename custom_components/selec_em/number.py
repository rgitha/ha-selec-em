"""Numbers for Selec meter settings: backlight off."""

from __future__ import annotations

from dataclasses import dataclass
from typing import TYPE_CHECKING, override

from homeassistant.components.number import (
    NumberDeviceClass,
    NumberEntity,
    NumberEntityDescription,
    NumberMode,
)
from homeassistant.const import UnitOfTime

from .const import CONF_MODEL, MODEL_EM2M, MODEL_EM4M
from .entity import SelecSettingDescription, SelecSettingEntity

if TYPE_CHECKING:
    from homeassistant.core import HomeAssistant
    from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback

    from .coordinator import SelecConfigEntry

# Writes go out one at a time; reads come from the coordinators.
PARALLEL_UPDATES = 1


@dataclass(frozen=True, kw_only=True)
class SelecNumberDescription(SelecSettingDescription, NumberEntityDescription):
    """Describe a numeric setting."""


# 0 keeps the backlight on; the meters take up to two hours.
BACKLIGHT_OFF = SelecNumberDescription(
    key="backlight_off",
    translation_key="backlight_off",
    components=("settings",),
    field="backlight_off",
    device_class=NumberDeviceClass.DURATION,
    native_unit_of_measurement=UnitOfTime.SECONDS,
    native_min_value=0,
    native_max_value=7200,
    native_step=1,
    mode=NumberMode.BOX,
)

NUMBERS: dict[str, tuple[SelecNumberDescription, ...]] = {
    MODEL_EM4M: (BACKLIGHT_OFF,),
    MODEL_EM2M: (BACKLIGHT_OFF,),
}


async def async_setup_entry(
    hass: HomeAssistant,
    entry: SelecConfigEntry,
    async_add_entities: AddConfigEntryEntitiesCallback,
) -> None:
    """Set up the numeric settings the meter serves."""
    meter = entry.runtime_data.meter
    async_add_entities(
        SelecSettingNumber(entry, description)
        for description in NUMBERS.get(entry.data[CONF_MODEL], ())
        if description.served_by(meter)
    )


class SelecSettingNumber(SelecSettingEntity, NumberEntity):
    """A numeric meter setting."""

    @property
    @override
    def native_value(self) -> int | None:
        """The setting from the last read, in whole seconds."""
        value = self.setting
        return None if value is None else int(value)

    @override
    async def async_set_native_value(self, value: float) -> None:
        """Write the value to the meter."""
        await self.async_write(round(value))
