"""Helpers for the Selec integration."""

from typing import TYPE_CHECKING, Any

from homeassistant.components.modbus.const import DATA_MODBUS_HUBS
from homeassistant.const import CONF_DEVICE, CONF_HOST, CONF_PORT, CONF_TYPE
from modbus_connection import ModbusSerialParams, ModbusTcpParams

from .const import (
    CONF_BAUDRATE,
    CONF_PARITY,
    CONF_STOPBITS,
    CONF_UNIT_ID,
    DEFAULT_BAUDRATE,
    DEFAULT_PARITY,
    DEFAULT_STOPBITS,
    TYPE_RTU_OVER_TCP,
    TYPE_SERIAL,
)

if TYPE_CHECKING:
    from collections.abc import Mapping

    from homeassistant.core import HomeAssistant

# The line speed Home Assistant's modbus integration gives a serial link carried
# over a socket, so a gateway shared with another integration matches it.
_SOCKET_BAUDRATE = 115200

BUS_KEYS = (
    CONF_TYPE,
    CONF_DEVICE,
    CONF_BAUDRATE,
    CONF_PARITY,
    CONF_STOPBITS,
    CONF_HOST,
    CONF_PORT,
)
"""The entry data keys that describe a bus, as opposed to one meter on it."""


def bus_data(data: Mapping[str, Any]) -> dict[str, Any]:
    """Return only the bus settings of entry data, in a canonical form."""
    return {key: data[key] for key in BUS_KEYS if key in data}


def create_modbus_params(
    data: Mapping[str, Any],
) -> ModbusSerialParams | ModbusTcpParams:
    """Build the Modbus link parameters from config entry data."""
    if data[CONF_TYPE] == TYPE_SERIAL:
        return ModbusSerialParams(
            device=data[CONF_DEVICE],
            baudrate=int(data.get(CONF_BAUDRATE, DEFAULT_BAUDRATE)),
            parity=data.get(CONF_PARITY, DEFAULT_PARITY),
            stopbits=2 if int(data.get(CONF_STOPBITS, DEFAULT_STOPBITS)) == 2 else 1,  # noqa: PLR2004
        )
    if data[CONF_TYPE] == TYPE_RTU_OVER_TCP:
        host = data[CONF_HOST]
        host = f"[{host}]" if ":" in host else host
        return ModbusSerialParams(
            device=f"socket://{host}:{data[CONF_PORT]}",
            baudrate=_SOCKET_BAUDRATE,
        )
    return ModbusTcpParams(host=data[CONF_HOST], port=int(data[CONF_PORT]))


def bus_label(data: Mapping[str, Any]) -> str:
    """Describe a bus for a picker, e.g. ``/dev/ttyUSB0 (9600 8N1)``."""
    if data[CONF_TYPE] == TYPE_SERIAL:
        return (
            f"{data[CONF_DEVICE]} ({data.get(CONF_BAUDRATE, DEFAULT_BAUDRATE)} "
            f"8{data.get(CONF_PARITY, DEFAULT_PARITY)}"
            f"{data.get(CONF_STOPBITS, DEFAULT_STOPBITS)})"
        )
    kind = "RTU over TCP" if data[CONF_TYPE] == TYPE_RTU_OVER_TCP else "Modbus TCP"
    return f"{data[CONF_HOST]}:{data[CONF_PORT]} ({kind})"


def bus_id(data: Mapping[str, Any]) -> str:
    """Name the port or socket a bus is on; line settings are not part of it."""
    endpoint = create_modbus_params(data).endpoint
    return ":".join(str(part) for part in endpoint)


def meter_unique_id(data: Mapping[str, Any]) -> str:
    """Name a meter by the port it is on and its unit id."""
    return f"{bus_id(data)}_{data[CONF_UNIT_ID]}"


def yaml_hubs_on_bus(hass: HomeAssistant, data: Mapping[str, Any]) -> list[str]:
    """
    Name the YAML modbus hubs that drive the same line as a bus.

    A YAML hub opens its own link instead of sharing Home Assistant's, so on
    a serial port or a transparent RTU-over-TCP gateway its requests and ours
    would cross on the line. A Modbus TCP gateway queues its clients, so a hub
    on one is no clash.
    """
    if data[CONF_TYPE] == TYPE_SERIAL:
        endpoint: tuple[Any, ...] = ("serial", data[CONF_DEVICE])
    elif data[CONF_TYPE] == TYPE_RTU_OVER_TCP:
        endpoint = ("tcp", str(data[CONF_HOST]).lower(), int(data[CONF_PORT]))
    else:
        return []
    return sorted(
        name
        for name, hub in hass.data.get(DATA_MODBUS_HUBS, {}).items()
        if tuple(hub.endpoint) == endpoint
    )
