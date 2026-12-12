"""Net energy counters: export, resets and wraps."""

from __future__ import annotations

from datetime import timedelta
from typing import TYPE_CHECKING

import pytest
from homeassistant.core import State
from homeassistant.helpers import entity_registry as er
from homeassistant.util import dt as dt_util
from modbus_connection.encode import encode_float32
from pytest_homeassistant.common import async_fire_time_changed, mock_restore_cache

from custom_components.selec_em.const import DOMAIN

if TYPE_CHECKING:
    from freezegun.api import FrozenDateTimeFactory
    from homeassistant.core import HomeAssistant
    from modbus_connection.mock import MockModbusUnit
    from pytest_homeassistant.common import MockConfigEntry

pytestmark = pytest.mark.usefixtures("mock_get_unit")

GRID = "sensor.meter_grid_energy"
GRID_KEY = "mains_active_energy"


async def _setup(hass: HomeAssistant, entry: MockConfigEntry) -> None:
    entry.add_to_hass(hass)
    er.async_get(hass).async_get_or_create(
        "sensor",
        DOMAIN,
        f"{entry.entry_id}_{GRID_KEY}",
        suggested_object_id="meter_grid_energy",
        config_entry=entry,
    )
    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done(wait_background_tasks=True)


async def _energy_poll(
    hass: HomeAssistant,
    unit: MockModbusUnit,
    freezer: FrozenDateTimeFactory,
    reading: float,
) -> None:
    """Set the grid energy register and let the next energy poll read it."""
    unit.input[0x3A] = encode_float32(reading)
    freezer.tick(timedelta(seconds=60))
    async_fire_time_changed(hass)
    await hass.async_block_till_done(wait_background_tasks=True)


async def test_grid_energy_is_a_net_total(
    hass: HomeAssistant, em4m_entry: MockConfigEntry
) -> None:
    await _setup(hass, em4m_entry)

    state = hass.states.get(GRID)
    assert state.state == "1234.12"
    assert state.attributes["state_class"] == "total"
    assert (
        "last_reset" not in state.attributes or state.attributes["last_reset"] is None
    )


async def test_export_is_not_a_reset(
    hass: HomeAssistant,
    em4m_entry: MockConfigEntry,
    em4m_unit: MockModbusUnit,
    freezer: FrozenDateTimeFactory,
    caplog: pytest.LogCaptureFixture,
) -> None:
    await _setup(hass, em4m_entry)

    # 1.2 kWh in a minute: within what 85.5 kW can export.
    await _energy_poll(hass, em4m_unit, freezer, 1232.92)

    state = hass.states.get(GRID)
    assert state.state == "1232.92"
    assert state.attributes.get("last_reset") is None
    assert "fell from" not in caplog.text


@pytest.mark.parametrize(
    ("before", "after", "taken_as"),
    [
        (1234.12, 0.5, "a meter reset"),  # from the menu or over Modbus
        (99999.5, 0.3, "a wrap past 99999.99"),
    ],
)
async def test_reset_or_wrap_sets_last_reset(
    hass: HomeAssistant,
    em4m_entry: MockConfigEntry,
    em4m_unit: MockModbusUnit,
    freezer: FrozenDateTimeFactory,
    caplog: pytest.LogCaptureFixture,
    before: float,
    after: float,
    taken_as: str,
) -> None:
    em4m_unit.input[0x3A] = encode_float32(before)
    await _setup(hass, em4m_entry)

    await _energy_poll(hass, em4m_unit, freezer, after)

    state = hass.states.get(GRID)
    assert float(state.state) == pytest.approx(after, abs=0.01)
    assert dt_util.parse_datetime(state.attributes["last_reset"]) == dt_util.utcnow()
    (warning,) = [r for r in caplog.records if "fell from" in r.getMessage()]
    assert warning.levelname == "WARNING"
    assert warning.getMessage().startswith(f"{GRID} fell from {before:.2f} to ")
    assert warning.getMessage().endswith(f", taken as {taken_as}; counting on from 0")


async def test_reset_while_home_assistant_was_down(
    hass: HomeAssistant,
    em4m_entry: MockConfigEntry,
    freezer: FrozenDateTimeFactory,
    caplog: pytest.LogCaptureFixture,
) -> None:
    # Before the restart, an hour ago, the meter read 5000; it now reads 1234.12.
    mock_restore_cache(
        hass,
        [
            State(
                GRID,
                "5000.0",
                last_reported=dt_util.utcnow() - timedelta(hours=1),
            )
        ],
    )

    await _setup(hass, em4m_entry)

    state = hass.states.get(GRID)
    assert state.state == "1234.12"
    assert dt_util.parse_datetime(state.attributes["last_reset"]) == dt_util.utcnow()
    assert "fell from 5000.00 to 1234.12 kWh in 60 min, taken as a meter reset" in (
        caplog.text
    )


async def test_last_reset_survives_a_restart(
    hass: HomeAssistant, em4m_entry: MockConfigEntry
) -> None:
    earlier = dt_util.utcnow() - timedelta(days=3)
    mock_restore_cache(
        hass,
        [
            State(
                GRID,
                "1234.0",
                {"last_reset": earlier.isoformat()},
                last_reported=dt_util.utcnow() - timedelta(minutes=5),
            )
        ],
    )

    await _setup(hass, em4m_entry)

    state = hass.states.get(GRID)
    assert dt_util.parse_datetime(state.attributes["last_reset"]) == earlier
