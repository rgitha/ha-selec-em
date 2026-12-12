"""The meter settings: wiring, input terminals, dual source and backlight off."""

from __future__ import annotations

from typing import TYPE_CHECKING, Any

import pytest
from homeassistant.const import ATTR_ENTITY_ID, EntityCategory
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers import entity_registry as er
from modbus_connection import IllegalDataAddressError, IllegalFunctionError

from custom_components.selec_em.const import DOMAIN

if TYPE_CHECKING:
    from homeassistant.core import HomeAssistant
    from modbus_connection.mock import MockModbusConnection, MockModbusUnit
    from pytest_homeassistant.common import MockConfigEntry

from .meters import EM2M_UNIT

pytestmark = pytest.mark.usefixtures("mock_get_unit")


async def _setup(hass: HomeAssistant, entry: MockConfigEntry) -> None:
    entry.add_to_hass(hass)
    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done(wait_background_tasks=True)


def _entity_id(
    hass: HomeAssistant, entry: MockConfigEntry, domain: str, key: str
) -> str | None:
    return er.async_get(hass).async_get_entity_id(
        domain, DOMAIN, f"{entry.entry_id}_{key}"
    )


async def _call(
    hass: HomeAssistant, domain: str, service: str, entity_id: str, **data: Any
) -> None:
    await hass.services.async_call(
        domain, service, {ATTR_ENTITY_ID: entity_id, **data}, blocking=True
    )


async def test_em4m_settings(hass: HomeAssistant, em4m_entry: MockConfigEntry) -> None:
    await _setup(hass, em4m_entry)
    registry = er.async_get(hass)

    expected = {
        ("select", "wiring"): "3p4w",
        ("select", "input_terminals"): "bottom",
        ("switch", "dual_source"): "on",
        ("number", "backlight_off"): "60",
    }
    for (domain, key), state in expected.items():
        entity_id = _entity_id(hass, em4m_entry, domain, key)
        assert entity_id is not None, key
        assert hass.states.get(entity_id).state == state, key
        entity = registry.async_get(entity_id)
        assert entity is not None
        assert entity.entity_category is EntityCategory.CONFIG


async def test_em2m_settings(hass: HomeAssistant, em2m_entry: MockConfigEntry) -> None:
    await _setup(hass, em2m_entry)

    entity_id = _entity_id(hass, em2m_entry, "number", "backlight_off")
    assert entity_id is not None
    assert hass.states.get(entity_id).state == "30"
    for domain, key in (
        ("select", "wiring"),
        ("select", "input_terminals"),
        ("switch", "dual_source"),
    ):
        assert _entity_id(hass, em2m_entry, domain, key) is None


@pytest.mark.parametrize(
    ("domain", "key", "service", "data", "address", "written", "state"),
    [
        ("select", "wiring", "select_option", {"option": "1p2w_p2"}, 4, 3, "1p2w_p2"),
        (
            "select",
            "input_terminals",
            "select_option",
            {"option": "top"},
            46,
            1,
            "top",
        ),
        ("switch", "dual_source", "turn_off", {}, 11, 0, "off"),
        ("number", "backlight_off", "set_value", {"value": 600}, 15, 600, "600"),
    ],
)
async def test_write_em4m_setting(
    hass: HomeAssistant,
    em4m_entry: MockConfigEntry,
    em4m_unit: MockModbusUnit,
    domain: str,
    key: str,
    service: str,
    data: dict[str, Any],
    address: int,
    written: int,
    state: str,
) -> None:
    await _setup(hass, em4m_entry)
    entity_id = _entity_id(hass, em4m_entry, domain, key)
    assert entity_id is not None

    await _call(hass, domain, service, entity_id, **data)

    assert em4m_unit.holding[address] == written
    assert hass.states.get(entity_id).state == state


async def test_write_em2m_backlight(
    hass: HomeAssistant,
    em2m_entry: MockConfigEntry,
    mock_connection: MockModbusConnection,
) -> None:
    await _setup(hass, em2m_entry)
    entity_id = _entity_id(hass, em2m_entry, "number", "backlight_off")
    assert entity_id is not None

    await _call(hass, "number", "set_value", entity_id, value=0)

    assert mock_connection.for_unit(EM2M_UNIT).holding[13] == 0
    assert hass.states.get(entity_id).state == "0"


async def test_write_refused_by_the_meter(
    hass: HomeAssistant, em4m_entry: MockConfigEntry, em4m_unit: MockModbusUnit
) -> None:
    await _setup(hass, em4m_entry)
    entity_id = _entity_id(hass, em4m_entry, "switch", "dual_source")
    assert entity_id is not None
    em4m_unit.fail_write(11, IllegalFunctionError())

    with pytest.raises(HomeAssistantError) as err:
        await _call(hass, "switch", "turn_off", entity_id)

    assert err.value.translation_key == "setting_not_written"
    assert hass.states.get(entity_id).state == "on"


async def test_write_the_meter_does_not_keep(
    hass: HomeAssistant, em4m_entry: MockConfigEntry, em4m_unit: MockModbusUnit
) -> None:
    await _setup(hass, em4m_entry)
    entity_id = _entity_id(hass, em4m_entry, "number", "backlight_off")
    assert entity_id is not None
    em4m_unit.on_write(lambda event: em4m_unit.holding.update({15: 60}))

    with pytest.raises(HomeAssistantError) as err:
        await _call(hass, "number", "set_value", entity_id, value=600)

    assert err.value.translation_key == "setting_not_kept"
    assert hass.states.get(entity_id).state == "60"


async def test_change_on_the_front_panel_shows_after_an_energy_poll(
    hass: HomeAssistant, em4m_entry: MockConfigEntry, em4m_unit: MockModbusUnit
) -> None:
    await _setup(hass, em4m_entry)
    entity_id = _entity_id(hass, em4m_entry, "select", "wiring")
    assert entity_id is not None
    em4m_unit.holding[4] = 1

    await em4m_entry.runtime_data.energy.async_refresh()
    await hass.async_block_till_done(wait_background_tasks=True)

    assert hass.states.get(entity_id).state == "3p3w"


async def test_meter_without_input_terminals(
    hass: HomeAssistant, em4m_entry: MockConfigEntry, em4m_unit: MockModbusUnit
) -> None:
    em4m_unit.fail_read(46, IllegalDataAddressError())
    await _setup(hass, em4m_entry)

    # Every setting is created; one the meter refuses is unavailable.
    terminals = _entity_id(hass, em4m_entry, "select", "input_terminals")
    assert terminals is not None
    assert hass.states.get(terminals).state == "unavailable"
    wiring = _entity_id(hass, em4m_entry, "select", "wiring")
    assert wiring is not None
    assert hass.states.get(wiring).state != "unavailable"
