"""Switches for Selec meter settings: dual source."""

from __future__ import annotations

from dataclasses import dataclass
from typing import TYPE_CHECKING, Any, override

from homeassistant.components.switch import SwitchEntity, SwitchEntityDescription

from .const import CONF_MODEL, MODEL_EM4M
from .entity import SelecSettingDescription, SelecSettingEntity

if TYPE_CHECKING:
    from homeassistant.core import HomeAssistant
    from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback

    from .coordinator import SelecConfigEntry

# Writes go out one at a time; reads come from the coordinators.
PARALLEL_UPDATES = 1


@dataclass(frozen=True, kw_only=True)
class SelecSwitchDescription(SelecSettingDescription, SwitchEntityDescription):
    """Describe an on or off setting."""


SWITCHES: dict[str, tuple[SelecSwitchDescription, ...]] = {
    MODEL_EM4M: (
        SelecSwitchDescription(
            key="dual_source",
            translation_key="dual_source",
            components=("settings",),
            field="dual_source",
        ),
    ),
}


async def async_setup_entry(
    hass: HomeAssistant,
    entry: SelecConfigEntry,
    async_add_entities: AddConfigEntryEntitiesCallback,
) -> None:
    """Set up the on or off settings the meter serves."""
    meter = entry.runtime_data.meter
    async_add_entities(
        SelecSettingSwitch(entry, description)
        for description in SWITCHES.get(entry.data[CONF_MODEL], ())
        if description.served_by(meter)
    )


class SelecSettingSwitch(SelecSettingEntity, SwitchEntity):
    """A meter setting that is on or off."""

    @property
    @override
    def is_on(self) -> bool | None:
        """Whether the meter has the setting on."""
        value = self.setting
        return None if value is None else bool(value)

    @override
    async def async_turn_on(self, **kwargs: Any) -> None:
        """Turn the setting on in the meter."""
        await self.async_write(1)

    @override
    async def async_turn_off(self, **kwargs: Any) -> None:
        """Turn the setting off in the meter."""
        await self.async_write(0)
