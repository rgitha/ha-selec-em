"""Sensors for Selec meters."""

from __future__ import annotations

import logging
from dataclasses import dataclass
from typing import TYPE_CHECKING, Any, override

from homeassistant.components.sensor import (
    SensorDeviceClass,
    SensorEntity,
    SensorEntityDescription,
    SensorStateClass,
)
from homeassistant.const import (
    UnitOfApparentPower,
    UnitOfElectricCurrent,
    UnitOfElectricPotential,
    UnitOfEnergy,
    UnitOfFrequency,
    UnitOfPower,
    UnitOfReactiveEnergy,
    UnitOfReactivePower,
)
from homeassistant.helpers.restore_state import RestoreEntity
from homeassistant.util import dt as dt_util

from .const import (
    BILLING_KEYS,
    CONF_MODEL,
    GROUP_ENERGY,
    GROUP_LIVE,
    MODEL_EM2M,
    MODEL_EM4M,
)
from .counters import COUNTER_TOP, is_reset, is_wrap
from .entity import SelecEntity, SelecEntityDescription
from .selec_em_modbus import EM4M, SelecMeter

if TYPE_CHECKING:
    from collections.abc import Callable, Mapping
    from datetime import datetime

    from homeassistant.core import HomeAssistant
    from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback

    from .billing import BillingCycle
    from .coordinator import SelecConfigEntry

_LOGGER = logging.getLogger(__name__)

# Coordinators poll; entities only read what they fetched.
PARALLEL_UPDATES = 0

UNIT_APPARENT_ENERGY = "kVAh"


@dataclass(frozen=True, kw_only=True)
class SelecSensorDescription(SelecEntityDescription, SensorEntityDescription):
    """Describe a Selec sensor."""

    value_fn: Callable[[SelecMeter], Any]
    detect_resets: bool = False
    """A net counter: it may fall during export, so resets are detected."""


def _field(component: str, name: str) -> Callable[[SelecMeter], Any]:
    """Read one field of a meter component."""
    return lambda meter: getattr(getattr(meter, component), name)


def _live(
    key: str,
    kind: str,
    *,
    enabled: bool = True,
) -> SelecSensorDescription:
    """Describe a live measurement read straight from the live component."""
    return SelecSensorDescription(
        key=key,
        translation_key=key,
        group=GROUP_LIVE,
        components=("live",),
        entity_registry_enabled_default=enabled,
        value_fn=_field("live", key),
        **_KINDS[kind],
    )


def _energy(
    key: str,
    kind: str,
    *,
    enabled: bool = True,
    state_class: SensorStateClass = SensorStateClass.TOTAL_INCREASING,
) -> SelecSensorDescription:
    """Describe an energy counter, as the register reads."""
    return SelecSensorDescription(
        key=key,
        translation_key=key,
        group=GROUP_ENERGY,
        components=("energy",),
        entity_registry_enabled_default=enabled,
        value_fn=_field("energy", key),
        detect_resets=state_class is SensorStateClass.TOTAL,
        **{**_KINDS[kind], "state_class": state_class},
    )


def _demand(key: str, kind: str, *, enabled: bool = True) -> SelecSensorDescription:
    """Describe a maximum demand reading."""
    return SelecSensorDescription(
        key=key,
        translation_key=key,
        group=GROUP_ENERGY,
        components=("energy",),
        entity_registry_enabled_default=enabled,
        value_fn=_field("energy", key),
        **_KINDS[kind],
    )


_KINDS: dict[str, dict[str, Any]] = {
    "voltage": {
        "device_class": SensorDeviceClass.VOLTAGE,
        "native_unit_of_measurement": UnitOfElectricPotential.VOLT,
        "state_class": SensorStateClass.MEASUREMENT,
        "suggested_display_precision": 1,
    },
    "current": {
        "device_class": SensorDeviceClass.CURRENT,
        "native_unit_of_measurement": UnitOfElectricCurrent.AMPERE,
        "state_class": SensorStateClass.MEASUREMENT,
        "suggested_display_precision": 2,
    },
    "power": {
        "device_class": SensorDeviceClass.POWER,
        "native_unit_of_measurement": UnitOfPower.KILO_WATT,
        "state_class": SensorStateClass.MEASUREMENT,
        "suggested_display_precision": 3,
    },
    "reactive_power": {
        "device_class": SensorDeviceClass.REACTIVE_POWER,
        "native_unit_of_measurement": UnitOfReactivePower.KILO_VOLT_AMPERE_REACTIVE,
        "state_class": SensorStateClass.MEASUREMENT,
        "suggested_display_precision": 3,
    },
    "apparent_power": {
        "device_class": SensorDeviceClass.APPARENT_POWER,
        "native_unit_of_measurement": UnitOfApparentPower.KILO_VOLT_AMPERE,
        "state_class": SensorStateClass.MEASUREMENT,
        "suggested_display_precision": 3,
    },
    "power_factor": {
        "device_class": SensorDeviceClass.POWER_FACTOR,
        "state_class": SensorStateClass.MEASUREMENT,
        "suggested_display_precision": 2,
    },
    "frequency": {
        "device_class": SensorDeviceClass.FREQUENCY,
        "native_unit_of_measurement": UnitOfFrequency.HERTZ,
        "state_class": SensorStateClass.MEASUREMENT,
        "suggested_display_precision": 2,
    },
    "energy": {
        "device_class": SensorDeviceClass.ENERGY,
        "native_unit_of_measurement": UnitOfEnergy.KILO_WATT_HOUR,
        "suggested_display_precision": 2,
    },
    "reactive_energy": {
        "device_class": SensorDeviceClass.REACTIVE_ENERGY,
        "native_unit_of_measurement": (
            UnitOfReactiveEnergy.KILO_VOLT_AMPERE_REACTIVE_HOUR
        ),
        "suggested_display_precision": 2,
    },
    # Home Assistant has no apparent energy device class.
    "apparent_energy": {
        "native_unit_of_measurement": UNIT_APPARENT_ENERGY,
        "suggested_display_precision": 2,
    },
}

# Net totals can fall when energy is exported, so they are TOTAL: a fall is
# counted as negative energy. A fall faster than the meter can measure is a
# reset or a wrap past 99999.99, and sets last_reset instead.
_NET = SensorStateClass.TOTAL

EM4M_SENSORS: tuple[SelecSensorDescription, ...] = (
    _live("voltage_l1_n", "voltage"),
    _live("voltage_l2_n", "voltage"),
    _live("voltage_l3_n", "voltage"),
    _live("voltage_ln_average", "voltage", enabled=False),
    _live("voltage_l1_l2", "voltage", enabled=False),
    _live("voltage_l2_l3", "voltage", enabled=False),
    _live("voltage_l3_l1", "voltage", enabled=False),
    _live("voltage_ll_average", "voltage", enabled=False),
    _live("current_l1", "current"),
    _live("current_l2", "current"),
    _live("current_l3", "current"),
    _live("current_average", "current", enabled=False),
    _live("active_power_l1", "power"),
    _live("active_power_l2", "power"),
    _live("active_power_l3", "power"),
    _live("reactive_power_l1", "reactive_power", enabled=False),
    _live("reactive_power_l2", "reactive_power", enabled=False),
    _live("reactive_power_l3", "reactive_power", enabled=False),
    _live("apparent_power_l1", "apparent_power", enabled=False),
    _live("apparent_power_l2", "apparent_power", enabled=False),
    _live("apparent_power_l3", "apparent_power", enabled=False),
    _live("active_power_total", "power"),
    _live("reactive_power_total", "reactive_power", enabled=False),
    _live("apparent_power_total", "apparent_power", enabled=False),
    _live("power_factor_l1", "power_factor", enabled=False),
    _live("power_factor_l2", "power_factor", enabled=False),
    _live("power_factor_l3", "power_factor", enabled=False),
    _live("power_factor_average", "power_factor"),
    _live("frequency", "frequency"),
    SelecSensorDescription(
        key="grid_power",
        translation_key="grid_power",
        value_fn=lambda meter: meter.grid_power if isinstance(meter, EM4M) else None,
        **_KINDS["power"],
    ),
    SelecSensorDescription(
        key="dg_power",
        translation_key="dg_power",
        value_fn=lambda meter: meter.dg_power if isinstance(meter, EM4M) else None,
        **_KINDS["power"],
    ),
    _energy("mains_active_energy", "energy", state_class=_NET),
    _energy(
        "mains_reactive_energy", "reactive_energy", enabled=False, state_class=_NET
    ),
    _energy(
        "mains_apparent_energy", "apparent_energy", enabled=False, state_class=_NET
    ),
    _energy("dg_active_energy", "energy", state_class=_NET),
    _energy(
        "dg_reactive_energy",
        "reactive_energy",
        enabled=False,
        state_class=_NET,
    ),
    _energy(
        "dg_apparent_energy",
        "apparent_energy",
        enabled=False,
        state_class=_NET,
    ),
    _demand("max_demand_active_power", "power"),
    _demand("max_demand_reactive_power", "reactive_power", enabled=False),
    _demand("max_demand_apparent_power", "apparent_power", enabled=False),
    _energy("import_active_energy_l1", "energy", enabled=False),
    _energy("import_active_energy_l2", "energy", enabled=False),
    _energy("import_active_energy_l3", "energy", enabled=False),
    _energy("export_active_energy_l1", "energy", enabled=False),
    _energy("export_active_energy_l2", "energy", enabled=False),
    _energy("export_active_energy_l3", "energy", enabled=False),
    _energy("import_active_energy_total", "energy", enabled=False),
    _energy("export_active_energy_total", "energy", enabled=False),
    _energy("import_reactive_energy_l1", "reactive_energy", enabled=False),
    _energy("import_reactive_energy_l2", "reactive_energy", enabled=False),
    _energy("import_reactive_energy_l3", "reactive_energy", enabled=False),
    _energy("export_reactive_energy_l1", "reactive_energy", enabled=False),
    _energy("export_reactive_energy_l2", "reactive_energy", enabled=False),
    _energy("export_reactive_energy_l3", "reactive_energy", enabled=False),
    _energy("import_reactive_energy_total", "reactive_energy", enabled=False),
    _energy("export_reactive_energy_total", "reactive_energy", enabled=False),
    _energy("apparent_energy_l1", "apparent_energy", enabled=False),
    _energy("apparent_energy_l2", "apparent_energy", enabled=False),
    _energy("apparent_energy_l3", "apparent_energy", enabled=False),
)

EM2M_SENSORS: tuple[SelecSensorDescription, ...] = (
    _live("active_power", "power"),
    _live("reactive_power", "reactive_power", enabled=False),
    _live("apparent_power", "apparent_power", enabled=False),
    _live("voltage", "voltage"),
    _live("current", "current"),
    _live("power_factor", "power_factor"),
    _live("frequency", "frequency"),
    _energy("active_energy_total", "energy", state_class=_NET),
    _energy(
        "reactive_energy_total", "reactive_energy", enabled=False, state_class=_NET
    ),
    _energy("apparent_energy", "apparent_energy", enabled=False),
    _energy("import_active_energy", "energy", enabled=False),
    _energy("export_active_energy", "energy", enabled=False),
    _energy("import_reactive_energy", "reactive_energy", enabled=False),
    _energy("export_reactive_energy", "reactive_energy", enabled=False),
    _demand("max_demand_active_power", "power"),
    _demand("max_demand_reactive_power", "reactive_power", enabled=False),
    _demand("max_demand_apparent_power", "apparent_power", enabled=False),
)

SENSORS: dict[str, tuple[SelecSensorDescription, ...]] = {
    MODEL_EM4M: EM4M_SENSORS,
    MODEL_EM2M: EM2M_SENSORS,
}


CURRENT_CYCLE = "current_cycle"
LAST_CYCLE = "last_cycle"


def _cycle(source: str, cycle: str) -> SelecSensorDescription:
    """Describe the energy used on ``source`` in the current or last cycle."""
    current = cycle == CURRENT_CYCLE
    return SelecSensorDescription(
        key=f"{source}_{cycle}",
        translation_key=f"{source}_{cycle}",
        group=GROUP_ENERGY,
        # The last cycle is fixed: it needs no answer from the meter.
        components=("energy",) if current else (),
        value_fn=lambda _meter: None,
        **{
            **_KINDS["energy"],
            "state_class": SensorStateClass.TOTAL if current else None,
        },
    )


async def async_setup_entry(
    hass: HomeAssistant,
    entry: SelecConfigEntry,
    async_add_entities: AddConfigEntryEntitiesCallback,
) -> None:
    """Set up the sensors of one meter."""
    entities: list[SelecSensor] = [
        (SelecNetEnergySensor if description.detect_resets else SelecSensor)(
            entry, description
        )
        for description in SENSORS[entry.data[CONF_MODEL]]
    ]
    billing = entry.runtime_data.billing
    if billing is not None:
        source = BILLING_KEYS[entry.data[CONF_MODEL]]
        entities.extend(
            SelecCycleSensor(entry, _cycle(source, cycle), billing)
            for cycle in (CURRENT_CYCLE, LAST_CYCLE)
        )
    async_add_entities(entities)


class SelecSensor(SelecEntity, SensorEntity):
    """A reading of a Selec meter."""

    entity_description: SelecSensorDescription

    @property
    @override
    def native_value(self) -> Any:
        """The value from the last poll."""
        return self.entity_description.value_fn(self.coordinator.meter)


def _duration(hours: float) -> str:
    """Say how long a span was, in the unit that reads best."""
    seconds = hours * 3600
    if seconds < 120:  # noqa: PLR2004
        return f"{seconds:.0f} s"
    if hours < 2:  # noqa: PLR2004
        return f"{seconds / 60:.0f} min"
    return f"{hours:.1f} h"


class SelecNetEnergySensor(SelecSensor, RestoreEntity):
    """
    A net energy counter, which falls during export.

    A fall faster than the meter can measure is a reset or a wrap instead: it
    sets last_reset, so statistics start a new cycle rather than counting the
    fall as negative energy. The last reading is restored after a restart, so a
    reset while Home Assistant was down is caught too.
    """

    _last_reading: tuple[float, datetime] | None = None

    @override
    async def async_added_to_hass(self) -> None:
        """Pick up the last reading and last reset from before a restart."""
        await super().async_added_to_hass()
        if (state := await self.async_get_last_state()) is not None:
            try:
                self._last_reading = (float(state.state), state.last_reported)
            except ValueError:
                self._last_reading = None
            if last_reset := state.attributes.get("last_reset"):
                self._attr_last_reset = dt_util.parse_datetime(str(last_reset))
        self._track()

    @override
    def _handle_coordinator_update(self) -> None:
        self._track()
        super()._handle_coordinator_update()

    def _track(self) -> None:
        """Compare the new reading with the last one; mark a reset or wrap."""
        if not self.available:
            return
        value = self.native_value
        if value is None:
            return
        now = dt_util.utcnow()
        if self._last_reading is not None:
            last, at = self._last_reading
            hours = (now - at).total_seconds() / 3600
            max_power = self.coordinator.meter.max_power
            if is_reset(last, value, hours, max_power):
                self._attr_last_reset = now
                _LOGGER.warning(
                    "%s fell from %.2f to %.2f %s in %s, taken as %s; "
                    "counting on from 0",
                    self.entity_id,
                    last,
                    value,
                    self.native_unit_of_measurement,
                    _duration(hours),
                    f"a wrap past {COUNTER_TOP}"
                    if is_wrap(last, value, hours, max_power)
                    else "a meter reset",
                )
        self._last_reading = (value, now)


class SelecCycleSensor(SelecSensor):
    """Energy used in the current or last billing cycle."""

    def __init__(
        self,
        entry: SelecConfigEntry,
        description: SelecSensorDescription,
        billing: BillingCycle,
    ) -> None:
        """Initialize the sensor."""
        super().__init__(entry, description)
        self._billing = billing
        self._current = description.key.endswith(CURRENT_CYCLE)

    @override
    async def async_added_to_hass(self) -> None:
        """Follow the cycle tracker as well as the meter."""
        await super().async_added_to_hass()
        self.async_on_remove(
            self._billing.async_add_listener(self.async_write_ha_state)
        )

    @property
    @override
    def native_value(self) -> float | None:
        """The energy used in the cycle."""
        if self._current:
            return self._billing.current_cycle()
        return self._billing.last_cycle()

    @property
    @override
    def last_reset(self) -> datetime | None:
        """When the current cycle started."""
        return self._billing.start if self._current else None

    @property
    @override
    def extra_state_attributes(self) -> Mapping[str, Any]:
        """The cycle's bounds, and whether history covers all of it."""
        billing = self._billing
        if self._current:
            return {
                "cycle_start": billing.start.isoformat(),
                "partial": billing.start_partial,
            }
        return {
            "cycle_start": billing.previous_start.isoformat(),
            "cycle_end": billing.start.isoformat(),
            "partial": billing.previous_partial,
        }
