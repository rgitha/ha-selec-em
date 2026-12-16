"""Binary sensors for Selec meters."""

from __future__ import annotations

from dataclasses import dataclass
from typing import TYPE_CHECKING

from homeassistant.components.binary_sensor import (
    BinarySensorDeviceClass,
    BinarySensorEntity,
    BinarySensorEntityDescription,
)

from .const import CONF_MODEL, MODEL_EM4M
from .entity import SelecEntity, SelecEntityDescription
from .selec_em_modbus import EM4M

if TYPE_CHECKING:
    from homeassistant.core import HomeAssistant
    from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback

    from .coordinator import SelecConfigEntry

# Coordinators poll; entities only read what they fetched.
PARALLEL_UPDATES = 0


@dataclass(frozen=True, kw_only=True)
class SelecBinarySensorDescription(
    SelecEntityDescription, BinarySensorEntityDescription
):
    """Describe a Selec binary sensor."""


DG_RUNNING = SelecBinarySensorDescription(
    key="dg_running",
    translation_key="dg_running",
    device_class=BinarySensorDeviceClass.RUNNING,
)


async def async_setup_entry(
    hass: HomeAssistant,
    entry: SelecConfigEntry,
    async_add_entities: AddConfigEntryEntitiesCallback,
) -> None:
    """Set up the DG running sensor of an EM4M."""
    if entry.data[CONF_MODEL] == MODEL_EM4M:
        async_add_entities([SelecDgRunningSensor(entry, DG_RUNNING)])


class SelecDgRunningSensor(SelecEntity, BinarySensorEntity):
    """Whether the EM4M's DG sensing input reports the DG supplying the load."""

    entity_description: SelecBinarySensorDescription

    @property
    def is_on(self) -> bool | None:
        """The DG state from the last live poll."""
        meter = self.coordinator.meter
        return meter.dg_running if isinstance(meter, EM4M) else None
