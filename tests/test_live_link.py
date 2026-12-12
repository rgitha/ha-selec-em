"""
Two meters behind one RTU-over-TCP gateway, over a real Modbus link.

Nothing on Home Assistant's side is mocked: the config flow and the entries
get their units from the modbus integration, which shares one connection
between the two meters.
"""

from __future__ import annotations

import asyncio
import socket
from contextlib import asynccontextmanager
from typing import TYPE_CHECKING, Any

import pytest
from homeassistant.components.modbus.connection import async_get_connection_info
from homeassistant.config_entries import SOURCE_USER, ConfigEntryState
from homeassistant.const import CONF_HOST, CONF_PORT
from homeassistant.data_entry_flow import FlowResultType
from homeassistant.helpers import entity_registry as er
from modbus_connection.mock import MockModbusConnection
from tmodbus.exceptions import IllegalDataAddressError
from tmodbus.pdu import ReadHoldingRegistersPDU, ReadInputRegistersPDU
from tmodbus.server import AsyncRtuOverTcpServer, ModbusRequestRouter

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
)

from .meters import EM2M_UNIT, EM4M_UNIT, seed_em2m, seed_em4m

if TYPE_CHECKING:
    from collections.abc import AsyncIterator

    from homeassistant.core import HomeAssistant

HOST = "127.0.0.1"


def _free_port() -> int:
    with socket.socket() as sock:
        sock.bind((HOST, 0))
        return int(sock.getsockname()[1])


def _registers(store: dict[int, Any]) -> dict[int, int]:
    """Flatten a mock unit's store into one word per address."""
    flat: dict[int, int] = {}
    for address, value in store.items():
        words = value if isinstance(value, list) else [value]
        for offset, word in enumerate(words):
            flat[address + offset] = int(word)
    return flat


@asynccontextmanager
async def _gateway(port: int) -> AsyncIterator[None]:
    """Serve an EM4M at unit 10 and an EM2M at unit 11 the way a gateway does."""
    seeded = MockModbusConnection()
    seed_em4m(seeded.for_unit(EM4M_UNIT))
    seed_em2m(seeded.for_unit(EM2M_UNIT))
    units = {
        uid: (
            _registers(seeded.for_unit(uid).input),
            _registers(seeded.for_unit(uid).holding),
        )
        for uid in (EM4M_UNIT, EM2M_UNIT)
    }
    router = ModbusRequestRouter()

    def read(uid: int, space: int, request: Any) -> list[int]:
        if uid not in units:
            raise IllegalDataAddressError(request.function_code)
        registers = units[uid][space]
        return [
            registers.get(request.start_address + i, 0) for i in range(request.quantity)
        ]

    @router.register(ReadInputRegistersPDU)
    async def read_input(uid: int, request: ReadInputRegistersPDU) -> list[int]:
        return read(uid, 0, request)

    @router.register(ReadHoldingRegistersPDU)
    async def read_holding(uid: int, request: ReadHoldingRegistersPDU) -> list[int]:
        return read(uid, 1, request)

    server = AsyncRtuOverTcpServer(HOST, router, port=port)
    live: set[asyncio.StreamWriter] = set()

    async def track(reader: asyncio.StreamReader, writer: asyncio.StreamWriter) -> None:
        live.add(writer)
        try:
            await server.handle_client(reader, writer)
        finally:
            live.discard(writer)

    listener = await asyncio.start_server(track, HOST, port)
    try:
        yield
    finally:
        listener.close()
        for writer in live:
            writer.transport.abort()
        await listener.wait_closed()


async def _add_meter(
    hass: HomeAssistant, port: int, model: str, unit_id: int
) -> dict[str, Any]:
    result = await hass.config_entries.flow.async_init(
        DOMAIN, context={"source": SOURCE_USER}
    )
    if result["type"] is FlowResultType.FORM:
        # A bus is known already: pick it.
        bus = result["data_schema"].schema[CONF_BUS].config["options"][0]["value"]
        result = await hass.config_entries.flow.async_configure(
            result["flow_id"], {CONF_BUS: bus}
        )
    else:
        result = await hass.config_entries.flow.async_configure(
            result["flow_id"], {"next_step_id": TYPE_RTU_OVER_TCP}
        )
        result = await hass.config_entries.flow.async_configure(
            result["flow_id"], {CONF_HOST: HOST, CONF_PORT: port}
        )
    return await hass.config_entries.flow.async_configure(
        result["flow_id"],
        {CONF_MODEL: model, CONF_UNIT_ID: unit_id, CONF_POLLING: {}, CONF_BILLING: {}},
    )


@pytest.mark.enable_socket
async def test_two_meters_share_one_gateway(hass: HomeAssistant) -> None:
    port = _free_port()
    async with _gateway(port):
        em4m = await _add_meter(hass, port, MODEL_EM4M, EM4M_UNIT)
        assert em4m["type"] is FlowResultType.CREATE_ENTRY, em4m
        em2m = await _add_meter(hass, port, MODEL_EM2M, EM2M_UNIT)
        assert em2m["type"] is FlowResultType.CREATE_ENTRY, em2m
        await hass.async_block_till_done(wait_background_tasks=True)

        entries = hass.config_entries.async_entries(DOMAIN)
        assert [entry.state for entry in entries] == [ConfigEntryState.LOADED] * 2

        registry = er.async_get(hass)

        def state(entry_id: str, key: str) -> str:
            entity_id = registry.async_get_entity_id(
                "sensor", DOMAIN, f"{entry_id}_{key}"
            )
            assert entity_id is not None
            return hass.states.get(entity_id).state

        em4m_id = em4m["result"].entry_id
        em2m_id = em2m["result"].entry_id
        assert state(em4m_id, "voltage_l1_n") == "231.2"
        assert state(em4m_id, "mains_active_energy") == "1234.12"
        assert state(em2m_id, "voltage") == "229.7"
        assert state(em2m_id, "active_energy_total") == "3456.78"

        connections = async_get_connection_info(hass)
        assert len(connections) == 1
        assert connections[0].units == {em4m_id: [EM4M_UNIT], em2m_id: [EM2M_UNIT]}

        for entry in entries:
            assert await hass.config_entries.async_unload(entry.entry_id)
        await hass.async_block_till_done(wait_background_tasks=True)
        assert async_get_connection_info(hass) == []
