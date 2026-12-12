"""Billing cycles measured from the meter reading day."""

from __future__ import annotations

from datetime import date, datetime, timedelta
from typing import TYPE_CHECKING

import pytest
from homeassistant.components.recorder.models import StatisticMeanType
from homeassistant.components.recorder.statistics import async_import_statistics
from homeassistant.const import STATE_UNKNOWN
from homeassistant.helpers import entity_registry as er
from homeassistant.util import dt as dt_util
from modbus_connection.encode import encode_float32
from pytest_homeassistant.common import MockConfigEntry, async_fire_time_changed
from pytest_homeassistant.components.recorder.common import async_wait_recording_done

from custom_components.selec_em.billing import cycle_starts
from custom_components.selec_em.const import CONF_READING_DAY, DOMAIN

from .conftest import EM2M_DATA, OPTIONS
from .meters import EM2M_UNIT

if TYPE_CHECKING:
    from freezegun.api import FrozenDateTimeFactory
    from homeassistant.components.recorder import Recorder
    from homeassistant.core import HomeAssistant
    from modbus_connection.mock import MockModbusConnection

pytestmark = pytest.mark.usefixtures("mock_get_unit")


@pytest.fixture(autouse=True)
def auto_enable_custom_integrations(
    recorder_mock: Recorder, enable_custom_integrations: None
) -> None:
    """Start the recorder before Home Assistant, then load the integration."""


SOURCE = "sensor.meter_energy"
CURRENT = "sensor.meter_energy_current_cycle"
LAST = "sensor.meter_energy_last_cycle"


def _midnight(year: int, month: int, day: int) -> datetime:
    return dt_util.start_of_local_day(date(year, month, day))


@pytest.mark.parametrize(
    ("now", "day", "expected"),
    [
        # Before this month's reading day: the cycle began last month.
        ((2026, 12, 8), 15, ((2026, 10, 15), (2026, 11, 15), (2026, 12, 15))),
        # On the reading day itself the new cycle has begun.
        ((2026, 12, 15), 15, ((2026, 11, 15), (2026, 12, 15), (2027, 1, 15))),
        # Across the new year.
        ((2027, 1, 3), 5, ((2026, 11, 5), (2026, 12, 5), (2027, 1, 5))),
        # Day 31 falls on the last day of shorter months.
        ((2027, 3, 10), 31, ((2027, 1, 31), (2027, 2, 28), (2027, 3, 31))),
        ((2028, 3, 1), 30, ((2028, 1, 30), (2028, 2, 29), (2028, 3, 30))),
    ],
)
def test_cycle_starts(
    hass: HomeAssistant,
    now: tuple[int, int, int],
    day: int,
    expected: tuple[tuple[int, int, int], ...],
) -> None:
    at = _midnight(*now) + timedelta(hours=12)
    assert cycle_starts(at, day) == tuple(_midnight(*bound) for bound in expected)


def _entry(day: int) -> MockConfigEntry:
    return MockConfigEntry(
        domain=DOMAIN,
        title="Selec EM2M unit 11",
        data=EM2M_DATA,
        options={**OPTIONS, CONF_READING_DAY: day},
    )


def _name_entities(hass: HomeAssistant, entry: MockConfigEntry) -> None:
    """Fix the entity ids the test reads."""
    registry = er.async_get(hass)
    for key, object_id in (
        ("active_energy_total", "meter_energy"),
        ("active_energy_total_current_cycle", "meter_energy_current_cycle"),
        ("active_energy_total_last_cycle", "meter_energy_last_cycle"),
    ):
        registry.async_get_or_create(
            "sensor",
            DOMAIN,
            f"{entry.entry_id}_{key}",
            suggested_object_id=object_id,
            config_entry=entry,
        )


async def _import_readings(
    hass: HomeAssistant, readings: dict[datetime, float | tuple[float, float]]
) -> None:
    """
    Record the meter reading and the sum at the end of each given hour.

    A plain number is both; a pair is the reading and the sum, which differ
    once the meter has been reset. The recorder keeps the state only of
    statistics with a sum, as an energy sensor's are.
    """
    metadata = {
        "mean_type": StatisticMeanType.NONE,
        "has_sum": True,
        "name": None,
        "source": "recorder",
        "statistic_id": SOURCE,
        "unit_class": "energy",
        "unit_of_measurement": "kWh",
    }
    stats = []
    for end, value in sorted(readings.items()):
        state, total = value if isinstance(value, tuple) else (value, value)
        stats.append({"start": end - timedelta(hours=1), "state": state, "sum": total})
    async_import_statistics(hass, metadata, stats)
    await async_wait_recording_done(hass)


async def _setup(hass: HomeAssistant, entry: MockConfigEntry) -> None:
    entry.add_to_hass(hass)
    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done(wait_background_tasks=True)


async def test_cycles_from_history(
    hass: HomeAssistant, freezer: FrozenDateTimeFactory
) -> None:
    freezer.move_to(_midnight(2026, 12, 8) + timedelta(hours=12))
    entry = _entry(1)
    entry.add_to_hass(hass)
    _name_entities(hass, entry)
    await _import_readings(
        hass,
        {
            _midnight(2026, 10, 31) + timedelta(hours=12): 2900.0,
            _midnight(2026, 11, 1): 3000.0,
            _midnight(2026, 11, 20): 3200.0,
            _midnight(2026, 12, 1): 3400.0,
            _midnight(2026, 12, 5): 3430.0,
        },
    )

    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done(wait_background_tasks=True)

    current = hass.states.get(CURRENT)
    assert current.state == "56.78"  # The meter reads 3456.78.
    assert current.attributes["state_class"] == "total"
    assert current.attributes["last_reset"] == _midnight(2026, 12, 1).isoformat()
    assert current.attributes["partial"] is False
    last = hass.states.get(LAST)
    assert last.state == "400.0"
    assert "state_class" not in last.attributes
    assert last.attributes["cycle_start"] == _midnight(2026, 11, 1).isoformat()
    assert last.attributes["cycle_end"] == _midnight(2026, 12, 1).isoformat()
    assert last.attributes["partial"] is False


async def test_history_starts_mid_cycle(
    hass: HomeAssistant, freezer: FrozenDateTimeFactory
) -> None:
    freezer.move_to(_midnight(2026, 12, 8) + timedelta(hours=12))
    entry = _entry(1)
    entry.add_to_hass(hass)
    _name_entities(hass, entry)
    await _import_readings(hass, {_midnight(2026, 12, 3): 3410.0})

    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done(wait_background_tasks=True)

    current = hass.states.get(CURRENT)
    assert current.state == "46.78"
    assert current.attributes["partial"] is True
    # History does not reach back to the last cycle.
    assert hass.states.get(LAST).state == STATE_UNKNOWN


async def test_no_history_then_next_cycle(
    hass: HomeAssistant, freezer: FrozenDateTimeFactory
) -> None:
    freezer.move_to(_midnight(2026, 12, 8) + timedelta(hours=12))
    entry = _entry(10)
    await _setup(hass, entry)

    current = er.async_get(hass).async_get_entity_id(
        "sensor", DOMAIN, f"{entry.entry_id}_active_energy_total_current_cycle"
    )
    last = er.async_get(hass).async_get_entity_id(
        "sensor", DOMAIN, f"{entry.entry_id}_active_energy_total_last_cycle"
    )
    # Counting starts at the first reading seen.
    assert hass.states.get(current).state == "0.0"
    assert hass.states.get(current).attributes["partial"] is True
    assert hass.states.get(last).state == STATE_UNKNOWN

    freezer.move_to(_midnight(2026, 12, 10))
    async_fire_time_changed(hass)
    await hass.async_block_till_done(wait_background_tasks=True)

    # The cycle that ended was only partly seen; the new one starts clean.
    assert hass.states.get(last).state == "0.0"
    assert hass.states.get(last).attributes["partial"] is True
    assert hass.states.get(current).attributes["partial"] is False
    assert (
        hass.states.get(current).attributes["cycle_start"]
        == _midnight(2026, 12, 10).isoformat()
    )


async def test_cycles_across_meter_resets(
    hass: HomeAssistant, freezer: FrozenDateTimeFactory
) -> None:
    freezer.move_to(_midnight(2026, 12, 8) + timedelta(hours=12))
    entry = _entry(1)
    entry.add_to_hass(hass)
    _name_entities(hass, entry)
    await _import_readings(
        hass,
        {
            _midnight(2026, 11, 1): (9000.0, 9000.0),
            # Reset in the last cycle: the reading starts again, the sum goes on.
            _midnight(2026, 11, 20): (50.0, 9600.0),
            _midnight(2026, 12, 1): (450.0, 10000.0),
            # And again in this one.
            _midnight(2026, 12, 4): (20.0, 10100.0),
            _midnight(2026, 12, 8) + timedelta(hours=12): (3456.78, 13536.78),
        },
    )

    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done(wait_background_tasks=True)

    assert hass.states.get(LAST).state == "1000.0"
    assert hass.states.get(CURRENT).state == "3536.78"


async def test_reset_during_the_cycle(
    hass: HomeAssistant,
    freezer: FrozenDateTimeFactory,
    mock_connection: MockModbusConnection,
) -> None:
    freezer.move_to(_midnight(2026, 12, 8) + timedelta(hours=12))
    entry = _entry(1)
    entry.add_to_hass(hass)
    _name_entities(hass, entry)
    await _import_readings(hass, {_midnight(2026, 12, 1): 3400.0})
    unit = mock_connection.for_unit(EM2M_UNIT)

    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done(wait_background_tasks=True)
    assert hass.states.get(CURRENT).state == "56.78"

    async def poll(reading: float) -> None:
        unit.input[0x00] = encode_float32(reading, word_order="little")
        freezer.tick(timedelta(seconds=60))
        async_fire_time_changed(hass)
        await hass.async_block_till_done(wait_background_tasks=True)

    # Export: a small fall counts against the cycle.
    await poll(3456.28)
    assert hass.states.get(CURRENT).state == "56.28"
    # Reset: the meter starts again from 0, and the cycle counts on from there.
    await poll(0.5)
    assert hass.states.get(CURRENT).state == "56.78"
    await poll(1.5)
    assert hass.states.get(CURRENT).state == "57.78"


async def test_reading_day_off_has_no_cycle_sensors(hass: HomeAssistant) -> None:
    entry = _entry(0)
    await _setup(hass, entry)

    registry = er.async_get(hass)
    assert not any(
        entity.unique_id.endswith("_cycle")
        for entity in er.async_entries_for_config_entry(registry, entry.entry_id)
    )


async def test_setting_a_reading_day_reloads(hass: HomeAssistant) -> None:
    entry = _entry(0)
    await _setup(hass, entry)

    hass.config_entries.async_update_entry(
        entry, options={**OPTIONS, CONF_READING_DAY: 5}
    )
    await hass.async_block_till_done(wait_background_tasks=True)

    assert er.async_get(hass).async_get_entity_id(
        "sensor", DOMAIN, f"{entry.entry_id}_active_energy_total_current_cycle"
    )
