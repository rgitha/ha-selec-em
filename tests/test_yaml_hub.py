"""A YAML modbus hub on a meter's port, which cannot share the link."""

from __future__ import annotations

from types import SimpleNamespace
from typing import TYPE_CHECKING

import pytest
from homeassistant.components.modbus.const import DATA_MODBUS_HUBS
from homeassistant.config_entries import SOURCE_USER
from homeassistant.const import CONF_DEVICE, CONF_HOST, CONF_PORT
from homeassistant.data_entry_flow import FlowResultType
from homeassistant.helpers import issue_registry as ir

from custom_components.selec_em.const import (
    CONF_BILLING,
    CONF_BUS,
    CONF_MODEL,
    CONF_POLLING,
    CONF_UNIT_ID,
    DOMAIN,
    MODEL_EM2M,
    MODEL_EM4M,
    TYPE_RTU_OVER_TCP,
    TYPE_TCP,
)

from .conftest import PORT
from .meters import EM2M_UNIT, EM4M_UNIT
from .test_config_flow import SERIAL_INPUT, _start_new_bus

if TYPE_CHECKING:
    from homeassistant.core import HomeAssistant
    from pytest_homeassistant.common import MockConfigEntry

pytestmark = pytest.mark.usefixtures("mock_get_unit")


def _add_yaml_hub(hass: HomeAssistant, name: str, endpoint: tuple) -> None:
    hass.data.setdefault(DATA_MODBUS_HUBS, {})[name] = SimpleNamespace(
        endpoint=endpoint
    )


@pytest.mark.usefixtures("mock_setup_entry")
async def test_serial_port_used_by_yaml(hass: HomeAssistant) -> None:
    _add_yaml_hub(hass, "hub1", ("serial", PORT))

    result = await _start_new_bus(hass, "serial")
    result = await hass.config_entries.flow.async_configure(
        result["flow_id"], SERIAL_INPUT
    )

    assert result["type"] is FlowResultType.FORM
    assert result["errors"] == {"base": "yaml_hub_on_bus"}
    assert result["description_placeholders"]["hubs"] == "hub1"


@pytest.mark.usefixtures("mock_setup_entry")
async def test_yaml_hub_on_another_port(hass: HomeAssistant) -> None:
    _add_yaml_hub(hass, "hub1", ("serial", "/dev/ttyUSB9"))

    result = await _start_new_bus(hass, "serial")
    result = await hass.config_entries.flow.async_configure(
        result["flow_id"], SERIAL_INPUT
    )

    assert result["step_id"] == "meter"


@pytest.mark.usefixtures("mock_setup_entry")
async def test_gateway_used_by_yaml(hass: HomeAssistant) -> None:
    # Host names compare without regard to case, as the hub stores them.
    _add_yaml_hub(hass, "gateway", ("tcp", "gw.local", 8899))

    result = await _start_new_bus(hass, TYPE_RTU_OVER_TCP)
    result = await hass.config_entries.flow.async_configure(
        result["flow_id"], {CONF_HOST: "GW.local", CONF_PORT: 8899}
    )

    assert result["errors"] == {"base": "yaml_hub_on_bus"}


@pytest.mark.usefixtures("mock_setup_entry")
async def test_modbus_tcp_gateway_can_be_shared(hass: HomeAssistant) -> None:
    _add_yaml_hub(hass, "gateway", ("tcp", "192.168.1.50", 502))

    result = await _start_new_bus(hass, TYPE_TCP)
    result = await hass.config_entries.flow.async_configure(
        result["flow_id"], {CONF_HOST: "192.168.1.50", CONF_PORT: 502}
    )
    result = await hass.config_entries.flow.async_configure(
        result["flow_id"],
        {
            CONF_MODEL: MODEL_EM4M,
            CONF_UNIT_ID: EM4M_UNIT,
            CONF_POLLING: {},
            CONF_BILLING: {},
        },
    )

    assert result["type"] is FlowResultType.CREATE_ENTRY


async def test_repair_issue_while_a_hub_shares_the_port(
    hass: HomeAssistant, em4m_entry: MockConfigEntry
) -> None:
    _add_yaml_hub(hass, "hub1", ("serial", PORT))
    em4m_entry.add_to_hass(hass)
    assert await hass.config_entries.async_setup(em4m_entry.entry_id)
    await hass.async_block_till_done(wait_background_tasks=True)

    issue_id = f"yaml_hub_on_bus_{em4m_entry.entry_id}"
    issue = ir.async_get(hass).async_get_issue(DOMAIN, issue_id)
    assert issue is not None
    assert issue.translation_placeholders["hubs"] == "hub1"

    # The hub is gone after the next restart.
    hass.data[DATA_MODBUS_HUBS].clear()
    assert await hass.config_entries.async_reload(em4m_entry.entry_id)
    await hass.async_block_till_done(wait_background_tasks=True)
    assert ir.async_get(hass).async_get_issue(DOMAIN, issue_id) is None


@pytest.mark.usefixtures("mock_setup_entry")
async def test_meter_on_a_bus_a_yaml_hub_took_since(
    hass: HomeAssistant, em4m_entry: MockConfigEntry
) -> None:
    """A meter added to a known bus is refused once a YAML hub drives it."""
    em4m_entry.add_to_hass(hass)
    _add_yaml_hub(hass, "hub1", ("serial", PORT))

    result = await hass.config_entries.flow.async_init(
        DOMAIN, context={"source": SOURCE_USER}
    )
    bus = result["data_schema"].schema[CONF_BUS].config["options"][0]["value"]
    result = await hass.config_entries.flow.async_configure(
        result["flow_id"], {CONF_BUS: bus}
    )
    assert result["step_id"] == "meter"
    result = await hass.config_entries.flow.async_configure(
        result["flow_id"],
        {
            CONF_MODEL: MODEL_EM2M,
            CONF_UNIT_ID: EM2M_UNIT,
            CONF_POLLING: {},
            CONF_BILLING: {},
        },
    )

    assert result["type"] is FlowResultType.FORM
    assert result["errors"] == {"base": "yaml_hub_on_bus"}
    assert result["description_placeholders"]["hubs"] == "hub1"


async def test_reconfigure_onto_a_port_a_yaml_hub_uses(
    hass: HomeAssistant, em4m_entry: MockConfigEntry
) -> None:
    """Reconfiguring a meter onto a YAML hub's port is refused."""
    em4m_entry.add_to_hass(hass)
    _add_yaml_hub(hass, "hub1", ("serial", "/dev/ttyUSB9"))

    result = await em4m_entry.start_reconfigure_flow(hass)
    result = await hass.config_entries.flow.async_configure(
        result["flow_id"], {"next_step_id": "reconfigure_serial"}
    )
    result = await hass.config_entries.flow.async_configure(
        result["flow_id"],
        {**SERIAL_INPUT, CONF_DEVICE: "/dev/ttyUSB9", CONF_UNIT_ID: EM4M_UNIT},
    )

    assert result["type"] is FlowResultType.FORM
    assert result["errors"] == {"base": "yaml_hub_on_bus"}
    assert result["description_placeholders"]["hubs"] == "hub1"
