"""Adding, configuring and reconfiguring meters."""

from __future__ import annotations

from contextlib import asynccontextmanager
from typing import TYPE_CHECKING, Any
from unittest.mock import AsyncMock, patch

import pytest
from homeassistant.config_entries import SOURCE_USER, ConfigEntryState
from homeassistant.const import CONF_DEVICE, CONF_HOST, CONF_PORT, CONF_TYPE
from homeassistant.data_entry_flow import FlowResultType, section
from homeassistant.exceptions import HomeAssistantError
from modbus_connection import ModbusTimeoutError

from custom_components.selec_em.const import (
    CONF_BAUDRATE,
    CONF_BILLING,
    CONF_BUS,
    CONF_ENERGY_INTERVAL,
    CONF_LIVE_INTERVAL,
    CONF_MODEL,
    CONF_PARITY,
    CONF_POLLING,
    CONF_READING_DAY,
    CONF_STOPBITS,
    CONF_UNIT_ID,
    DOMAIN,
    MODEL_EM2M,
    MODEL_EM4M,
    NEW_BUS,
    TYPE_RTU_OVER_TCP,
    TYPE_SERIAL,
    TYPE_TCP,
)

from .conftest import BUS_DATA, EM2M_DATA, EM4M_DATA, PORT
from .meters import EM2M_UNIT, EM4M_UNIT

if TYPE_CHECKING:
    from collections.abc import AsyncIterator

    from homeassistant.core import HomeAssistant
    from modbus_connection.mock import MockModbusConnection, MockModbusUnit
    from pytest_homeassistant.common import MockConfigEntry

pytestmark = pytest.mark.usefixtures("mock_get_unit", "mock_setup_entry")

SERIAL_INPUT = {
    CONF_DEVICE: PORT,
    CONF_BAUDRATE: "9600",
    CONF_PARITY: "n",
    CONF_STOPBITS: "1",
}


async def _start_new_bus(hass: HomeAssistant, connection_type: str) -> dict[str, Any]:
    """Run a fresh flow up to the form of a new bus."""
    result = await hass.config_entries.flow.async_init(
        DOMAIN, context={"source": SOURCE_USER}
    )
    if result["type"] is FlowResultType.FORM and result["step_id"] == "user":
        result = await hass.config_entries.flow.async_configure(
            result["flow_id"], {CONF_BUS: NEW_BUS}
        )
    assert result["type"] is FlowResultType.MENU
    assert result["step_id"] == "connection"
    result = await hass.config_entries.flow.async_configure(
        result["flow_id"], {"next_step_id": connection_type}
    )
    assert result["type"] is FlowResultType.FORM
    assert result["step_id"] == connection_type
    return result


async def test_first_meter_on_a_serial_bus(hass: HomeAssistant) -> None:
    result = await _start_new_bus(hass, TYPE_SERIAL)
    result = await hass.config_entries.flow.async_configure(
        result["flow_id"], SERIAL_INPUT
    )
    assert result["type"] is FlowResultType.FORM
    assert result["step_id"] == "meter"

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
    assert result["title"] == "Selec EM4M unit 10"
    assert result["data"] == EM4M_DATA
    assert result["options"] == {
        CONF_LIVE_INTERVAL: 10,
        CONF_ENERGY_INTERVAL: 60,
        CONF_READING_DAY: 0,
    }
    assert result["result"].unique_id == f"serial:{PORT}_10"


async def test_polling_chosen_at_setup(hass: HomeAssistant) -> None:
    result = await _start_new_bus(hass, TYPE_SERIAL)
    result = await hass.config_entries.flow.async_configure(
        result["flow_id"], SERIAL_INPUT
    )
    result = await hass.config_entries.flow.async_configure(
        result["flow_id"],
        {
            CONF_MODEL: MODEL_EM2M,
            CONF_UNIT_ID: EM2M_UNIT,
            CONF_POLLING: {CONF_LIVE_INTERVAL: "5", CONF_ENERGY_INTERVAL: "300"},
            CONF_BILLING: {CONF_READING_DAY: "15"},
        },
    )

    assert result["type"] is FlowResultType.CREATE_ENTRY
    assert result["options"] == {
        CONF_LIVE_INTERVAL: 5,
        CONF_ENERGY_INTERVAL: 300,
        CONF_READING_DAY: 15,
    }


async def test_second_meter_reuses_the_bus(
    hass: HomeAssistant, em4m_entry: MockConfigEntry
) -> None:
    em4m_entry.add_to_hass(hass)

    result = await hass.config_entries.flow.async_init(
        DOMAIN, context={"source": SOURCE_USER}
    )
    assert result["type"] is FlowResultType.FORM
    assert result["step_id"] == "user"
    bus_options = result["data_schema"].schema[CONF_BUS].config["options"]
    assert [option["label"] for option in bus_options] == [
        f"{PORT} (9600 8N1)",
        "New bus",
    ]

    result = await hass.config_entries.flow.async_configure(
        result["flow_id"], {CONF_BUS: bus_options[0]["value"]}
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

    assert result["type"] is FlowResultType.CREATE_ENTRY
    assert result["data"] == EM2M_DATA


async def _load(hass: HomeAssistant, *entries: MockConfigEntry) -> None:
    for entry in entries:
        entry.add_to_hass(hass)
        assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done(wait_background_tasks=True)


async def test_new_line_settings_change_the_meters_on_the_port(
    hass: HomeAssistant, em4m_entry: MockConfigEntry, mock_setup_entry: AsyncMock
) -> None:
    await _load(hass, em4m_entry)

    result = await _start_new_bus(hass, TYPE_SERIAL)
    result = await hass.config_entries.flow.async_configure(
        result["flow_id"], {**SERIAL_INPUT, CONF_BAUDRATE: "19200"}
    )
    assert result["type"] is FlowResultType.FORM
    assert result["step_id"] == "line_settings"
    assert result["description_placeholders"] == {
        "bus": f"{PORT} (19200 8N1)",
        "count": "1",
        "meters": "Selec EM4M unit 10",
    }

    result = await hass.config_entries.flow.async_configure(result["flow_id"], {})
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
    await hass.async_block_till_done(wait_background_tasks=True)

    assert result["type"] is FlowResultType.CREATE_ENTRY
    assert result["data"][CONF_BAUDRATE] == 19200
    assert em4m_entry.data == {**EM4M_DATA, CONF_BAUDRATE: 19200}
    assert em4m_entry.state is ConfigEntryState.LOADED
    # Set up, then again on the new settings, plus the new meter.
    assert mock_setup_entry.call_count == 3


async def test_new_meter_not_answering_leaves_the_port_as_it_was(
    hass: HomeAssistant,
    em4m_entry: MockConfigEntry,
    mock_connection: MockModbusConnection,
) -> None:
    await _load(hass, em4m_entry)
    mock_connection.for_unit(EM2M_UNIT).fail_requests(ModbusTimeoutError("silent"))

    result = await _start_new_bus(hass, TYPE_SERIAL)
    result = await hass.config_entries.flow.async_configure(
        result["flow_id"], {**SERIAL_INPUT, CONF_BAUDRATE: "19200"}
    )
    result = await hass.config_entries.flow.async_configure(result["flow_id"], {})
    result = await hass.config_entries.flow.async_configure(
        result["flow_id"],
        {
            CONF_MODEL: MODEL_EM2M,
            CONF_UNIT_ID: EM2M_UNIT,
            CONF_POLLING: {},
            CONF_BILLING: {},
        },
    )
    await hass.async_block_till_done(wait_background_tasks=True)

    assert result["errors"] == {"base": "cannot_connect"}
    assert em4m_entry.data == EM4M_DATA
    assert em4m_entry.state is ConfigEntryState.LOADED


async def test_em2m_on_the_port_refuses_its_baud_rate(
    hass: HomeAssistant, em2m_entry: MockConfigEntry
) -> None:
    em2m_entry.add_to_hass(hass)

    result = await _start_new_bus(hass, TYPE_SERIAL)
    result = await hass.config_entries.flow.async_configure(
        result["flow_id"], {**SERIAL_INPUT, CONF_BAUDRATE: "38400"}
    )

    assert result["errors"] == {"base": "em2m_baudrate"}
    assert result["description_placeholders"]["meters"] == "Selec EM2M unit 11"


async def test_new_em2m_refuses_its_baud_rate(hass: HomeAssistant) -> None:
    result = await _start_new_bus(hass, TYPE_SERIAL)
    result = await hass.config_entries.flow.async_configure(
        result["flow_id"], {**SERIAL_INPUT, CONF_BAUDRATE: "4800"}
    )
    result = await hass.config_entries.flow.async_configure(
        result["flow_id"],
        {
            CONF_MODEL: MODEL_EM2M,
            CONF_UNIT_ID: EM2M_UNIT,
            CONF_POLLING: {},
            CONF_BILLING: {},
        },
    )

    assert result["errors"] == {"base": "em2m_baudrate"}
    assert result["description_placeholders"]["meters"] == "this meter"


async def test_meter_already_added(
    hass: HomeAssistant, em4m_entry: MockConfigEntry
) -> None:
    em4m_entry.add_to_hass(hass)

    result = await _start_new_bus(hass, TYPE_SERIAL)
    result = await hass.config_entries.flow.async_configure(
        result["flow_id"], SERIAL_INPUT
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

    assert result["type"] is FlowResultType.ABORT
    assert result["reason"] == "already_configured"


async def test_wrong_model_then_right_one(hass: HomeAssistant) -> None:
    result = await _start_new_bus(hass, TYPE_SERIAL)
    result = await hass.config_entries.flow.async_configure(
        result["flow_id"], SERIAL_INPUT
    )
    result = await hass.config_entries.flow.async_configure(
        result["flow_id"],
        {
            CONF_MODEL: MODEL_EM2M,
            CONF_UNIT_ID: EM4M_UNIT,
            CONF_POLLING: {},
            CONF_BILLING: {},
        },
    )
    assert result["type"] is FlowResultType.FORM
    assert result["errors"] == {"base": "wrong_model"}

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


async def test_silent_meter(hass: HomeAssistant, em4m_unit: MockModbusUnit) -> None:
    em4m_unit.fail_requests(ModbusTimeoutError("no answer"))

    result = await _start_new_bus(hass, TYPE_SERIAL)
    result = await hass.config_entries.flow.async_configure(
        result["flow_id"], SERIAL_INPUT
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

    assert result["type"] is FlowResultType.FORM
    assert result["errors"] == {"base": "cannot_connect"}
    assert "no answer" in result["description_placeholders"]["error"]


async def test_port_held_by_another_integration(hass: HomeAssistant) -> None:
    @asynccontextmanager
    async def in_use(*args: Any) -> AsyncIterator[None]:
        msg = "in use"
        raise HomeAssistantError(msg)
        yield

    result = await _start_new_bus(hass, TYPE_SERIAL)
    result = await hass.config_entries.flow.async_configure(
        result["flow_id"], SERIAL_INPUT
    )
    with patch(
        "custom_components.selec_em.config_flow.async_get_temporary_unit",
        side_effect=in_use,
    ):
        result = await hass.config_entries.flow.async_configure(
            result["flow_id"],
            {
                CONF_MODEL: MODEL_EM4M,
                CONF_UNIT_ID: EM4M_UNIT,
                CONF_POLLING: {},
                CONF_BILLING: {},
            },
        )

    assert result["errors"] == {"base": "port_in_use"}


@pytest.mark.parametrize(
    ("connection_type", "port", "unique_id"),
    [
        (TYPE_RTU_OVER_TCP, 8899, "serial:socket://192.168.1.50:8899_10"),
        (TYPE_TCP, 502, "tcp:192.168.1.50:502_10"),
    ],
)
async def test_meter_behind_a_gateway(
    hass: HomeAssistant, connection_type: str, port: int, unique_id: str
) -> None:
    result = await _start_new_bus(hass, connection_type)
    result = await hass.config_entries.flow.async_configure(
        result["flow_id"], {CONF_HOST: "192.168.1.50", CONF_PORT: port}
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
    assert result["data"] == {
        CONF_TYPE: connection_type,
        CONF_HOST: "192.168.1.50",
        CONF_PORT: port,
        CONF_MODEL: MODEL_EM4M,
        CONF_UNIT_ID: EM4M_UNIT,
    }
    assert result["result"].unique_id == unique_id


async def test_options_flow_shows_plain_fields(
    hass: HomeAssistant, em4m_entry: MockConfigEntry
) -> None:
    em4m_entry.add_to_hass(hass)

    result = await hass.config_entries.options.async_init(em4m_entry.entry_id)
    assert result["type"] is FlowResultType.FORM
    assert set(result["data_schema"].schema) == {
        CONF_LIVE_INTERVAL,
        CONF_ENERGY_INTERVAL,
        CONF_READING_DAY,
    }

    result = await hass.config_entries.options.async_configure(
        result["flow_id"],
        {CONF_LIVE_INTERVAL: "2", CONF_ENERGY_INTERVAL: "900", CONF_READING_DAY: "0"},
    )

    assert result["type"] is FlowResultType.CREATE_ENTRY
    assert em4m_entry.options == {
        CONF_LIVE_INTERVAL: 2,
        CONF_ENERGY_INTERVAL: 900,
        CONF_READING_DAY: 0,
    }


async def _start_reconfigure(
    hass: HomeAssistant, entry: MockConfigEntry, connection_type: str
) -> dict[str, Any]:
    result = await entry.start_reconfigure_flow(hass)
    assert result["type"] is FlowResultType.MENU
    result = await hass.config_entries.flow.async_configure(
        result["flow_id"], {"next_step_id": f"reconfigure_{connection_type}"}
    )
    assert result["type"] is FlowResultType.FORM
    return result


async def test_reconfigure_new_port_and_unit(
    hass: HomeAssistant, em4m_entry: MockConfigEntry
) -> None:
    em4m_entry.add_to_hass(hass)

    result = await _start_reconfigure(hass, em4m_entry, TYPE_SERIAL)
    result = await hass.config_entries.flow.async_configure(
        result["flow_id"],
        {**SERIAL_INPUT, CONF_DEVICE: "/dev/ttyUSB1", CONF_UNIT_ID: EM4M_UNIT},
    )

    assert result["type"] is FlowResultType.ABORT
    assert result["reason"] == "reconfigure_successful"
    assert em4m_entry.data[CONF_DEVICE] == "/dev/ttyUSB1"
    assert em4m_entry.data[CONF_MODEL] == MODEL_EM4M
    assert em4m_entry.unique_id == "serial:/dev/ttyUSB1_10"


async def test_reconfigure_to_a_taken_unit(
    hass: HomeAssistant, em4m_entry: MockConfigEntry, em2m_entry: MockConfigEntry
) -> None:
    em4m_entry.add_to_hass(hass)
    em2m_entry.add_to_hass(hass)

    result = await _start_reconfigure(hass, em4m_entry, TYPE_SERIAL)
    result = await hass.config_entries.flow.async_configure(
        result["flow_id"], {**SERIAL_INPUT, CONF_UNIT_ID: EM2M_UNIT}
    )

    assert result["type"] is FlowResultType.FORM
    assert result["errors"] == {"base": "already_configured"}


async def test_reconfigure_line_settings_change_the_meters_on_the_port(
    hass: HomeAssistant, em4m_entry: MockConfigEntry, em2m_entry: MockConfigEntry
) -> None:
    await _load(hass, em4m_entry, em2m_entry)

    result = await _start_reconfigure(hass, em4m_entry, TYPE_SERIAL)
    result = await hass.config_entries.flow.async_configure(
        result["flow_id"],
        {**SERIAL_INPUT, CONF_BAUDRATE: "19200", CONF_UNIT_ID: EM4M_UNIT},
    )
    assert result["type"] is FlowResultType.FORM
    assert result["step_id"] == "reconfigure_line_settings"
    assert result["description_placeholders"]["meters"] == "Selec EM2M unit 11"

    result = await hass.config_entries.flow.async_configure(result["flow_id"], {})
    await hass.async_block_till_done(wait_background_tasks=True)

    assert result["type"] is FlowResultType.ABORT
    assert result["reason"] == "reconfigure_successful"
    assert em4m_entry.data[CONF_BAUDRATE] == 19200
    assert em2m_entry.data == {**EM2M_DATA, CONF_BAUDRATE: 19200}
    assert em4m_entry.state is ConfigEntryState.LOADED
    assert em2m_entry.state is ConfigEntryState.LOADED


async def test_reconfigure_line_settings_failing_restores_the_port(
    hass: HomeAssistant,
    em4m_entry: MockConfigEntry,
    em2m_entry: MockConfigEntry,
    em4m_unit: MockModbusUnit,
) -> None:
    await _load(hass, em4m_entry, em2m_entry)
    em4m_unit.fail_requests(ModbusTimeoutError("silent"))

    result = await _start_reconfigure(hass, em4m_entry, TYPE_SERIAL)
    result = await hass.config_entries.flow.async_configure(
        result["flow_id"],
        {**SERIAL_INPUT, CONF_BAUDRATE: "19200", CONF_UNIT_ID: EM4M_UNIT},
    )
    result = await hass.config_entries.flow.async_configure(result["flow_id"], {})
    await hass.async_block_till_done(wait_background_tasks=True)

    assert result["type"] is FlowResultType.FORM
    assert result["step_id"] == "reconfigure_serial"
    assert result["errors"] == {"base": "cannot_connect"}
    suggested = {
        str(key): key.description["suggested_value"]
        for key in result["data_schema"].schema
        if key.description
    }
    assert suggested[CONF_BAUDRATE] == "19200"
    assert em4m_entry.data == EM4M_DATA
    assert em2m_entry.data == EM2M_DATA
    assert em4m_entry.state is ConfigEntryState.LOADED
    assert em2m_entry.state is ConfigEntryState.LOADED


async def test_reconfigure_to_a_baud_rate_an_em2m_refuses(
    hass: HomeAssistant, em4m_entry: MockConfigEntry, em2m_entry: MockConfigEntry
) -> None:
    await _load(hass, em4m_entry, em2m_entry)

    result = await _start_reconfigure(hass, em4m_entry, TYPE_SERIAL)
    result = await hass.config_entries.flow.async_configure(
        result["flow_id"],
        {**SERIAL_INPUT, CONF_BAUDRATE: "38400", CONF_UNIT_ID: EM4M_UNIT},
    )

    assert result["errors"] == {"base": "em2m_baudrate"}
    assert result["description_placeholders"]["meters"] == "Selec EM2M unit 11"


async def test_reconfigure_prefills_current_settings(
    hass: HomeAssistant, em4m_entry: MockConfigEntry
) -> None:
    em4m_entry.add_to_hass(hass)

    result = await _start_reconfigure(hass, em4m_entry, TYPE_SERIAL)

    suggested = {
        str(key): key.description["suggested_value"]
        for key in result["data_schema"].schema
        if key.description
    }
    assert suggested[CONF_DEVICE] == PORT
    assert suggested[CONF_BAUDRATE] == "9600"
    assert suggested[CONF_UNIT_ID] == EM4M_UNIT


@pytest.mark.parametrize(
    ("connection_type", "host"),
    [(TYPE_RTU_OVER_TCP, "gw.local"), (TYPE_TCP, "192.168.1.50")],
)
async def test_reconfigure_onto_a_gateway(
    hass: HomeAssistant,
    em4m_entry: MockConfigEntry,
    connection_type: str,
    host: str,
) -> None:
    """A serial meter moves behind a gateway; the form keeps only its unit id."""
    em4m_entry.add_to_hass(hass)

    result = await _start_reconfigure(hass, em4m_entry, connection_type)
    suggested = {
        str(key): key.description["suggested_value"]
        for key in result["data_schema"].schema
        if key.description
    }
    assert suggested == {CONF_UNIT_ID: EM4M_UNIT}

    result = await hass.config_entries.flow.async_configure(
        result["flow_id"], {CONF_HOST: host, CONF_PORT: 8899, CONF_UNIT_ID: EM4M_UNIT}
    )

    assert result["type"] is FlowResultType.ABORT
    assert result["reason"] == "reconfigure_successful"
    assert em4m_entry.data[CONF_TYPE] == connection_type
    assert em4m_entry.data[CONF_HOST] == host


async def test_reconfigure_new_line_settings_of_a_loaded_meter(
    hass: HomeAssistant, em4m_entry: MockConfigEntry, mock_setup_entry: AsyncMock
) -> None:
    em4m_entry.add_to_hass(hass)
    assert await hass.config_entries.async_setup(em4m_entry.entry_id)
    await hass.async_block_till_done(wait_background_tasks=True)
    assert em4m_entry.state is ConfigEntryState.LOADED

    result = await _start_reconfigure(hass, em4m_entry, TYPE_SERIAL)
    result = await hass.config_entries.flow.async_configure(
        result["flow_id"],
        {**SERIAL_INPUT, CONF_BAUDRATE: "19200", CONF_UNIT_ID: EM4M_UNIT},
    )

    assert result["type"] is FlowResultType.ABORT
    assert result["reason"] == "reconfigure_successful"
    assert em4m_entry.data[CONF_BAUDRATE] == 19200
    assert BUS_DATA[CONF_BAUDRATE] == 9600


def _suggested(schema: Any) -> dict[str, Any]:
    """Collect a form's suggested values, sections included, as shown."""
    values: dict[str, Any] = {}
    for key, value in schema.schema.items():
        if isinstance(value, section):
            values[str(key)] = _suggested(value.schema)
        elif key.description and "suggested_value" in key.description:
            values[str(key)] = key.description["suggested_value"]
    return values


async def _resubmit(hass: HomeAssistant, result: dict[str, Any]) -> dict[str, Any]:
    """Send a form back unchanged, as the frontend does with its suggestions."""
    return await hass.config_entries.flow.async_configure(
        result["flow_id"], _suggested(result["data_schema"])
    )


async def test_meter_form_resubmitted_after_an_error(
    hass: HomeAssistant, em4m_unit: MockModbusUnit
) -> None:
    em4m_unit.fail_requests(ModbusTimeoutError("no answer"))
    result = await _start_new_bus(hass, TYPE_SERIAL)
    result = await hass.config_entries.flow.async_configure(
        result["flow_id"], SERIAL_INPUT
    )
    result = await hass.config_entries.flow.async_configure(
        result["flow_id"],
        {
            CONF_MODEL: MODEL_EM4M,
            CONF_UNIT_ID: EM4M_UNIT,
            CONF_POLLING: {CONF_LIVE_INTERVAL: "5", CONF_ENERGY_INTERVAL: "300"},
            CONF_BILLING: {CONF_READING_DAY: "15"},
        },
    )
    assert result["errors"] == {"base": "cannot_connect"}

    em4m_unit.fail_requests(None)
    result = await _resubmit(hass, result)

    assert result["type"] is FlowResultType.CREATE_ENTRY
    assert result["options"] == {
        CONF_LIVE_INTERVAL: 5,
        CONF_ENERGY_INTERVAL: 300,
        CONF_READING_DAY: 15,
    }


async def test_bus_form_resubmitted_after_an_error(
    hass: HomeAssistant, em2m_entry: MockConfigEntry
) -> None:
    em2m_entry.add_to_hass(hass)
    result = await _start_new_bus(hass, TYPE_SERIAL)
    result = await hass.config_entries.flow.async_configure(
        result["flow_id"], {**SERIAL_INPUT, CONF_BAUDRATE: "38400", CONF_STOPBITS: "2"}
    )
    assert result["errors"] == {"base": "em2m_baudrate"}

    result = await _resubmit(hass, result)

    # Accepted by the form, so refused by the same check rather than validation.
    assert result["errors"] == {"base": "em2m_baudrate"}


async def test_reconfigure_form_resubmitted_after_an_error(
    hass: HomeAssistant, em4m_entry: MockConfigEntry, em4m_unit: MockModbusUnit
) -> None:
    await _load(hass, em4m_entry)
    em4m_unit.fail_requests(ModbusTimeoutError("no answer"))
    result = await _start_reconfigure(hass, em4m_entry, TYPE_SERIAL)
    result = await hass.config_entries.flow.async_configure(
        result["flow_id"],
        {**SERIAL_INPUT, CONF_DEVICE: "/dev/ttyUSB1", CONF_UNIT_ID: EM4M_UNIT},
    )
    assert result["errors"] == {"base": "cannot_connect"}

    em4m_unit.fail_requests(None)
    result = await _resubmit(hass, result)

    assert result["type"] is FlowResultType.ABORT
    assert result["reason"] == "reconfigure_successful"
