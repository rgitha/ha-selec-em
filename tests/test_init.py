"""Setting up meters and the entities they get."""

from __future__ import annotations

from datetime import timedelta
from typing import TYPE_CHECKING
from unittest.mock import patch

import pytest
from homeassistant.config_entries import ConfigEntryState
from homeassistant.const import STATE_OFF, STATE_ON, STATE_UNAVAILABLE
from homeassistant.helpers import device_registry as dr
from homeassistant.helpers import entity_registry as er
from modbus_connection import ModbusTimeoutError
from modbus_connection.encode import encode_float32
from pytest_homeassistant.common import MockConfigEntry, async_fire_time_changed

from custom_components.selec_em.const import (
    CONF_ENERGY_INTERVAL,
    CONF_LIVE_INTERVAL,
    CONF_READING_DAY,
    DOMAIN,
)

from .conftest import EM2M_DATA, OPTIONS
from .meters import EM4M_UNIT, seed_em4m

if TYPE_CHECKING:
    from freezegun.api import FrozenDateTimeFactory
    from homeassistant.core import HomeAssistant
    from modbus_connection.mock import MockModbusConnection, MockModbusUnit

pytestmark = pytest.mark.usefixtures("mock_get_unit")


async def _setup(hass: HomeAssistant, entry: MockConfigEntry) -> None:
    entry.add_to_hass(hass)
    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done(wait_background_tasks=True)


def _entity_id(
    hass: HomeAssistant, entry: MockConfigEntry, key: str, domain: str = "sensor"
) -> str:
    entity_id = er.async_get(hass).async_get_entity_id(
        domain, DOMAIN, f"{entry.entry_id}_{key}"
    )
    assert entity_id is not None, key
    return entity_id


async def test_em4m_entities(hass: HomeAssistant, em4m_entry: MockConfigEntry) -> None:
    await _setup(hass, em4m_entry)

    assert em4m_entry.state is ConfigEntryState.LOADED

    def state(key: str, domain: str = "sensor") -> str:
        return hass.states.get(_entity_id(hass, em4m_entry, key, domain)).state

    assert state("voltage_l1_n") == "231.2"
    assert state("current_l1") == "12.345"
    assert state("active_power_total") == "6.877"
    assert state("frequency") == "50.02"
    assert state("grid_power") == "6.877"
    assert state("dg_power") == "0.0"
    assert state("dg_running", "binary_sensor") == STATE_OFF
    assert state("mains_active_energy") == "1234.12"
    assert state("dg_active_energy") == "56.78"
    assert state("max_demand_active_power") == "9.876"

    device = dr.async_get(hass).async_get_device_by_identifier(
        (DOMAIN, em4m_entry.entry_id), em4m_entry.entry_id
    )
    assert device is not None
    assert device.manufacturer == "Selec"
    assert device.model == "EM4M-3P-C-100A"
    assert device.serial_number == "00A1B2C3"


async def test_em4m_disabled_by_default(
    hass: HomeAssistant, em4m_entry: MockConfigEntry
) -> None:
    await _setup(hass, em4m_entry)
    registry = er.async_get(hass)

    for key in ("voltage_l1_l2", "reactive_power_l1", "import_active_energy_l1"):
        entry = registry.async_get(_entity_id(hass, em4m_entry, key))
        assert entry is not None
        assert entry.disabled_by is er.RegistryEntryDisabler.INTEGRATION


async def test_em4m_on_dg(
    hass: HomeAssistant, em4m_entry: MockConfigEntry, em4m_unit: MockModbusUnit
) -> None:
    em4m_unit.input[0x2C6] = 1
    await _setup(hass, em4m_entry)

    assert (
        hass.states.get(
            _entity_id(hass, em4m_entry, "dg_running", "binary_sensor")
        ).state
        == STATE_ON
    )
    assert hass.states.get(_entity_id(hass, em4m_entry, "grid_power")).state == "0.0"
    assert hass.states.get(_entity_id(hass, em4m_entry, "dg_power")).state == "6.877"


async def test_em4m_without_dual_source_keeps_dg_entities(
    hass: HomeAssistant, em4m_entry: MockConfigEntry, em4m_unit: MockModbusUnit
) -> None:
    em4m_unit.holding[11] = 0
    await _setup(hass, em4m_entry)

    for domain, key in (
        ("binary_sensor", "dg_running"),
        ("sensor", "grid_power"),
        ("sensor", "dg_power"),
        ("sensor", "dg_active_energy"),
    ):
        assert hass.states.get(_entity_id(hass, em4m_entry, key, domain)), key
    assert (
        hass.states.get(_entity_id(hass, em4m_entry, "dual_source", "switch")).state
        == STATE_OFF
    )


async def test_em2m_entities(hass: HomeAssistant, em2m_entry: MockConfigEntry) -> None:
    await _setup(hass, em2m_entry)

    def state(key: str) -> str:
        return hass.states.get(_entity_id(hass, em2m_entry, key)).state

    assert state("active_power") == "1.234"
    assert state("voltage") == "229.7"
    assert state("frequency") == "49.98"
    assert state("active_energy_total") == "3456.78"
    assert state("max_demand_active_power") == "2.345"
    assert (
        er.async_get(hass).async_get_entity_id(
            "binary_sensor", DOMAIN, f"{em2m_entry.entry_id}_dg_running"
        )
        is None
    )


async def test_two_meters_on_one_bus(
    hass: HomeAssistant, em4m_entry: MockConfigEntry, em2m_entry: MockConfigEntry
) -> None:
    await _setup(hass, em4m_entry)
    await _setup(hass, em2m_entry)

    assert em4m_entry.state is ConfigEntryState.LOADED
    assert em2m_entry.state is ConfigEntryState.LOADED


async def test_silent_meter_loads_unavailable(
    hass: HomeAssistant,
    em4m_entry: MockConfigEntry,
    em4m_unit: MockModbusUnit,
    freezer: FrozenDateTimeFactory,
) -> None:
    """A meter that does not answer loads anyway and fills in once it does."""
    em4m_unit.fail_requests(ModbusTimeoutError())
    await _setup(hass, em4m_entry)

    assert em4m_entry.state is ConfigEntryState.LOADED
    voltage = _entity_id(hass, em4m_entry, "voltage_l1_n")
    assert hass.states.get(voltage).state == "unavailable"
    registry = dr.async_get(hass)
    device = registry.async_get_device_by_identifier(
        (DOMAIN, em4m_entry.entry_id), em4m_entry.entry_id
    )
    assert device is not None
    assert device.serial_number is None

    em4m_unit.fail_requests(None)
    freezer.tick(timedelta(seconds=10))
    async_fire_time_changed(hass)
    await hass.async_block_till_done(wait_background_tasks=True)

    assert hass.states.get(voltage).state == "231.2"
    device = registry.async_get(device.id)
    assert device is not None
    assert device.serial_number == "00A1B2C3"


async def test_setup_waits_for_no_reads(
    hass: HomeAssistant, em4m_entry: MockConfigEntry
) -> None:
    """Setup returns with every entity before any poll, and polls after."""
    em4m_entry.add_to_hass(hass)
    with patch(
        "custom_components.selec_em._async_first_polls", return_value=None
    ) as polls:
        assert await hass.config_entries.async_setup(em4m_entry.entry_id)
    polls.assert_called_once()
    assert hass.states.get(_entity_id(hass, em4m_entry, "voltage_l1_n")) is not None
    terminals = er.async_get(hass).async_get_entity_id(
        "select", DOMAIN, f"{em4m_entry.entry_id}_input_terminals"
    )
    assert terminals is not None


async def test_groups_poll_on_their_own_intervals(
    hass: HomeAssistant,
    em4m_entry: MockConfigEntry,
    em4m_unit: MockModbusUnit,
    freezer: FrozenDateTimeFactory,
) -> None:
    await _setup(hass, em4m_entry)
    em4m_unit.input[0x2A] = encode_float32(5.5)
    em4m_unit.input[0x3A] = encode_float32(1300.0)

    freezer.tick(timedelta(seconds=10))
    async_fire_time_changed(hass)
    await hass.async_block_till_done(wait_background_tasks=True)

    assert (
        hass.states.get(_entity_id(hass, em4m_entry, "active_power_total")).state
        == "5.5"
    )
    assert (
        hass.states.get(_entity_id(hass, em4m_entry, "mains_active_energy")).state
        == "1234.12"
    )

    freezer.tick(timedelta(seconds=50))
    async_fire_time_changed(hass)
    await hass.async_block_till_done(wait_background_tasks=True)

    assert (
        hass.states.get(_entity_id(hass, em4m_entry, "mains_active_energy")).state
        == "1300.0"
    )


async def test_options_change_intervals_without_reload(
    hass: HomeAssistant, em4m_entry: MockConfigEntry
) -> None:
    await _setup(hass, em4m_entry)
    runtime = em4m_entry.runtime_data

    hass.config_entries.async_update_entry(
        em4m_entry, options={CONF_LIVE_INTERVAL: 2, CONF_ENERGY_INTERVAL: 300}
    )
    await hass.async_block_till_done(wait_background_tasks=True)

    assert em4m_entry.runtime_data is runtime
    assert runtime.live.update_interval == timedelta(seconds=2)
    assert runtime.energy.update_interval == timedelta(seconds=300)


async def test_failed_live_poll_makes_live_entities_unavailable(
    hass: HomeAssistant,
    em4m_entry: MockConfigEntry,
    em4m_unit: MockModbusUnit,
    freezer: FrozenDateTimeFactory,
) -> None:
    await _setup(hass, em4m_entry)
    em4m_unit.fail_requests(ModbusTimeoutError())

    freezer.tick(timedelta(seconds=10))
    async_fire_time_changed(hass)
    await hass.async_block_till_done(wait_background_tasks=True)

    assert (
        hass.states.get(_entity_id(hass, em4m_entry, "voltage_l1_n")).state
        == STATE_UNAVAILABLE
    )
    assert (
        hass.states.get(_entity_id(hass, em4m_entry, "mains_active_energy")).state
        == "1234.12"
    )


async def test_unload(hass: HomeAssistant, em4m_entry: MockConfigEntry) -> None:
    await _setup(hass, em4m_entry)

    assert await hass.config_entries.async_unload(em4m_entry.entry_id)
    await hass.async_block_till_done(wait_background_tasks=True)

    assert em4m_entry.state is ConfigEntryState.NOT_LOADED


async def test_diagnostics(hass: HomeAssistant, em4m_entry: MockConfigEntry) -> None:
    from custom_components.selec_em.diagnostics import (  # noqa: PLC0415
        async_get_config_entry_diagnostics,
    )

    await _setup(hass, em4m_entry)

    diagnostics = await async_get_config_entry_diagnostics(hass, em4m_entry)

    assert diagnostics["model"] == "EM4M-3P-C-100A"
    assert diagnostics["selec_em_modbus"]
    assert diagnostics["live"]["voltage_l1_n"] == 231.2
    assert diagnostics["energy"]["mains_active_energy"] == 1234.12
    assert diagnostics["em4m"]["word_order"] == "big"


async def test_unused_fixtures_are_importable(
    mock_connection: MockModbusConnection,
) -> None:
    seed_em4m(mock_connection.for_unit(EM4M_UNIT))


async def test_billing_without_recorder(hass: HomeAssistant) -> None:
    entry = MockConfigEntry(
        domain=DOMAIN,
        title="Selec EM2M unit 11",
        data=EM2M_DATA,
        options={**OPTIONS, CONF_READING_DAY: 1},
    )
    await _setup(hass, entry)

    # Without history the cycle counts from the first reading seen.

    current = er.async_get(hass).async_get_entity_id(
        "sensor", DOMAIN, f"{entry.entry_id}_active_energy_total_current_cycle"
    )
    assert hass.states.get(current).state == "0.0"


@pytest.mark.parametrize(
    ("key", "enabled"),
    [
        ("active_power_total", True),
        ("power_factor_average", True),
        ("mains_active_energy", True),
        ("dg_active_energy", True),
        ("max_demand_active_power", True),
        ("voltage_ln_average", False),
        ("voltage_ll_average", False),
        ("current_average", False),
        ("reactive_power_total", False),
        ("apparent_power_total", False),
        ("mains_reactive_energy", False),
        ("mains_apparent_energy", False),
        ("dg_reactive_energy", False),
        ("dg_apparent_energy", False),
        ("max_demand_reactive_power", False),
        ("max_demand_apparent_power", False),
    ],
)
async def test_em4m_entities_shown_by_default(
    hass: HomeAssistant, em4m_entry: MockConfigEntry, key: str, *, enabled: bool
) -> None:
    await _setup(hass, em4m_entry)

    entity = er.async_get(hass).async_get(_entity_id(hass, em4m_entry, key))
    assert (entity.disabled_by is None) is enabled
