"""Selects for Selec meter settings: wiring and input terminals."""

from __future__ import annotations

from dataclasses import dataclass
from typing import TYPE_CHECKING, override

from homeassistant.components.select import SelectEntity, SelectEntityDescription

from .const import CONF_MODEL, MODEL_EM4M
from .entity import SelecSettingDescription, SelecSettingEntity
from .selec_em_modbus import Em4mInputTerminals, Em4mWiring

if TYPE_CHECKING:
    from collections.abc import Mapping
    from enum import IntEnum

    from homeassistant.core import HomeAssistant
    from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback

    from .coordinator import SelecConfigEntry

# Writes go out one at a time; reads come from the coordinators.
PARALLEL_UPDATES = 1


@dataclass(frozen=True, kw_only=True)
class SelecSelectDescription(SelecSettingDescription, SelectEntityDescription):
    """Describe a setting with a fixed set of values."""

    choices: Mapping[str, IntEnum]
    """Each option, by its translation key, and the value it writes."""


SELECTS: dict[str, tuple[SelecSelectDescription, ...]] = {
    MODEL_EM4M: (
        SelecSelectDescription(
            key="wiring",
            translation_key="wiring",
            components=("settings",),
            field="wiring",
            choices={
                "3p4w": Em4mWiring.THREE_PHASE_FOUR_WIRE,
                "3p3w": Em4mWiring.THREE_PHASE_THREE_WIRE,
                "1p2w_p1": Em4mWiring.SINGLE_PHASE_L1,
                "1p2w_p2": Em4mWiring.SINGLE_PHASE_L2,
                "1p2w_p3": Em4mWiring.SINGLE_PHASE_L3,
            },
        ),
        SelecSelectDescription(
            key="input_terminals",
            translation_key="input_terminals",
            component="terminals",
            components=("terminals",),
            field="input_terminals",
            choices={
                "bottom": Em4mInputTerminals.BOTTOM,
                "top": Em4mInputTerminals.TOP,
            },
        ),
    ),
}


async def async_setup_entry(
    hass: HomeAssistant,
    entry: SelecConfigEntry,
    async_add_entities: AddConfigEntryEntitiesCallback,
) -> None:
    """Set up the select settings the meter serves."""
    meter = entry.runtime_data.meter
    async_add_entities(
        SelecSettingSelect(entry, description)
        for description in SELECTS.get(entry.data[CONF_MODEL], ())
        if description.served_by(meter)
    )


class SelecSettingSelect(SelecSettingEntity, SelectEntity):
    """A meter setting picked from a list."""

    entity_description: SelecSelectDescription

    def __init__(
        self, entry: SelecConfigEntry, description: SelecSelectDescription
    ) -> None:
        """Initialize the select."""
        super().__init__(entry, description)
        self._attr_options = list(description.choices)

    @property
    @override
    def current_option(self) -> str | None:
        """The option the meter is set to; ``None`` for a value not listed."""
        value = self.setting
        return next(
            (
                option
                for option, choice in self.entity_description.choices.items()
                if choice == value
            ),
            None,
        )

    @override
    async def async_select_option(self, option: str) -> None:
        """Write the chosen option to the meter."""
        await self.async_write(int(self.entity_description.choices[option]))
