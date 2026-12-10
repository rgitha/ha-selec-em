"""Fixtures for the Selec integration tests."""

from __future__ import annotations

from contextlib import asynccontextmanager
from typing import TYPE_CHECKING, Any
from unittest.mock import AsyncMock, patch

import probatio
import pytest
from homeassistant import data_entry_flow
from homeassistant.const import CONF_DEVICE, CONF_TYPE
from homeassistant.helpers import config_validation as cv
from modbus_connection.mock import MockModbusConnection, MockModbusUnit
from pytest_homeassistant.common import MockConfigEntry

from custom_components.selec_em.const import (
    CONF_BAUDRATE,
    CONF_ENERGY_INTERVAL,
    CONF_LIVE_INTERVAL,
    CONF_MODEL,
    CONF_PARITY,
    CONF_STOPBITS,
    CONF_UNIT_ID,
    DOMAIN,
    MODEL_EM2M,
    MODEL_EM4M,
    TYPE_SERIAL,
)
from custom_components.selec_em.helpers import meter_unique_id

from .meters import EM2M_UNIT, EM4M_UNIT, seed_em2m, seed_em4m

if TYPE_CHECKING:
    from collections.abc import AsyncIterator, Generator

    from homeassistant.core import HomeAssistant

PORT = "/dev/serial/by-id/usb-FTDI_FT232R_USB_UART-if00-port0"

BUS_DATA: dict[str, Any] = {
    CONF_TYPE: TYPE_SERIAL,
    CONF_DEVICE: PORT,
    CONF_BAUDRATE: 9600,
    CONF_PARITY: "N",
    CONF_STOPBITS: 1,
}

EM4M_DATA = {**BUS_DATA, CONF_MODEL: MODEL_EM4M, CONF_UNIT_ID: EM4M_UNIT}
EM2M_DATA = {**BUS_DATA, CONF_MODEL: MODEL_EM2M, CONF_UNIT_ID: EM2M_UNIT}
OPTIONS = {CONF_LIVE_INTERVAL: 10, CONF_ENERGY_INTERVAL: 60}


@pytest.fixture(autouse=True)
def auto_enable_custom_integrations(enable_custom_integrations: None) -> None:
    """Load the integration from custom_components."""


@pytest.fixture(autouse=True)
def forms_serialize() -> Generator[None]:
    """
    Serialize every form shown, as the frontend's request for it does.

    A validator Home Assistant cannot serialize only fails there, with a bare
    "Error" in the frontend; driving a flow directly never touches it.
    """
    show_form = data_entry_flow.FlowHandler.async_show_form

    def checked(self: data_entry_flow.FlowHandler, **kwargs: Any) -> Any:
        if (schema := kwargs.get("data_schema")) is not None:
            probatio.to_field_list(schema, custom_serializer=cv.custom_serializer)
        return show_form(self, **kwargs)

    with patch.object(data_entry_flow.FlowHandler, "async_show_form", checked):
        yield


@pytest.fixture
def mock_connection() -> MockModbusConnection:
    """Build a mock bus with an EM4M at unit 10 and an EM2M at unit 11."""
    connection = MockModbusConnection()
    seed_em4m(connection.for_unit(EM4M_UNIT))
    seed_em2m(connection.for_unit(EM2M_UNIT))
    return connection


@pytest.fixture
def em4m_unit(mock_connection: MockModbusConnection) -> MockModbusUnit:
    """Return the EM4M's unit on the mock bus."""
    return mock_connection.for_unit(EM4M_UNIT)


@pytest.fixture
def mock_get_unit(mock_connection: MockModbusConnection) -> Generator[None]:
    """Hand out units on the mock bus to entries and config flows."""

    @asynccontextmanager
    async def temporary_unit(
        hass: HomeAssistant, params: Any, unit_id: int
    ) -> AsyncIterator[MockModbusUnit]:
        yield mock_connection.for_unit(unit_id)

    with (
        patch(
            "custom_components.selec_em.async_get_unit",
            side_effect=lambda hass, entry, params, unit_id: mock_connection.for_unit(
                unit_id
            ),
        ),
        patch(
            "custom_components.selec_em.config_flow.async_get_temporary_unit",
            side_effect=temporary_unit,
        ),
    ):
        yield


@pytest.fixture
def mock_setup_entry() -> Generator[AsyncMock]:
    """Skip setting up entries a config flow creates."""
    with patch(
        "custom_components.selec_em.async_setup_entry", return_value=True
    ) as mock_setup:
        yield mock_setup


@pytest.fixture
def em4m_entry() -> MockConfigEntry:
    """Build a config entry for the EM4M."""
    return MockConfigEntry(
        domain=DOMAIN,
        title="Selec EM4M unit 10",
        unique_id=meter_unique_id(EM4M_DATA),
        data=EM4M_DATA,
        options=OPTIONS,
    )


@pytest.fixture
def em2m_entry() -> MockConfigEntry:
    """Build a config entry for the EM2M."""
    return MockConfigEntry(
        domain=DOMAIN,
        title="Selec EM2M unit 11",
        unique_id=meter_unique_id(EM2M_DATA),
        data=EM2M_DATA,
        options=OPTIONS,
    )
