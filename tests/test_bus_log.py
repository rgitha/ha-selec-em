"""Tests for the one-line-per-request bus log."""

from __future__ import annotations

import asyncio
import logging
from typing import TYPE_CHECKING, Any

import pytest
from tmodbus.exceptions import CRCError
from tmodbus.pdu import ReadInputRegistersPDU
from tmodbus.transport.async_rtu import ModbusRtuProtocol
from tmodbus.utils.raw_traffic_logger import log_raw_traffic

from custom_components.selec_em.bus_log import (
    BUS_LOG,
    BUS_LOGGER,
    OWN_LOGGER,
    RAW_LOGGER,
    _crc16,
    describe_request,
)

if TYPE_CHECKING:
    from collections.abc import Generator

PORT = "/dev/ttyUSB0"
REQUEST = bytes.fromhex("0A 04 02 C6 00 01")
REQUEST += _crc16(REQUEST)
REPLY = bytes.fromhex("0A 04 02 00 2A")
REPLY += _crc16(REPLY)


class _Transport(asyncio.WriteTransport):
    def __init__(self) -> None:
        super().__init__()
        self.written: list[bytes] = []

    def write(self, data: Any) -> None:
        self.written.append(bytes(data))

    def is_closing(self) -> bool:
        return False


class _Owner:
    """Stands in for tmodbus's serial transport, which knows the port."""

    port = PORT

    def lost(self, exc: Exception | None) -> None:
        """Ignore a lost connection."""


@pytest.fixture
def bus_log(caplog: pytest.LogCaptureFixture) -> Generator[None]:
    """Turn the bus log on as Home Assistant's debug logging would."""
    own = logging.getLogger(OWN_LOGGER)
    own.setLevel(logging.DEBUG)
    caplog.set_level(logging.DEBUG, logger=BUS_LOGGER)
    BUS_LOG.sync()
    yield
    own.setLevel(logging.INFO)
    BUS_LOG.sync()
    own.setLevel(logging.NOTSET)


def _protocol(timeout: float = 1.0) -> ModbusRtuProtocol:
    protocol = ModbusRtuProtocol(
        on_connection_lost=_Owner().lost, timeout=timeout, interframe_delay=0
    )
    protocol.connection_made(_Transport())
    return protocol


def _bus_lines(caplog: pytest.LogCaptureFixture) -> list[str]:
    return [r.getMessage() for r in caplog.records if r.name == BUS_LOGGER]


def _read(protocol: ModbusRtuProtocol) -> asyncio.Task[Any]:
    return asyncio.ensure_future(
        protocol.send_and_receive(10, ReadInputRegistersPDU(710, 1))
    )


def test_describe_request() -> None:
    """A request is named by unit, table and registers."""
    assert describe_request(REQUEST) == "unit 10 input 710+1"
    write = bytes.fromhex("0B 06 00 1E 00 01 00 00")
    assert describe_request(write) == "unit 11 write holding 30 = 1"


@pytest.mark.usefixtures("bus_log")
async def test_reply_in_one_line(caplog: pytest.LogCaptureFixture) -> None:
    """A reply that arrives a byte at a time is logged once, with the port."""
    protocol = _protocol()
    task = _read(protocol)
    await asyncio.sleep(0)
    for byte in REPLY:
        protocol.data_received(bytes([byte]))
    assert await task == [42]

    lines = _bus_lines(caplog)
    assert len(lines) == 1
    assert lines[0].startswith(
        f"{PORT}: unit 10 input 710+1 | quiet: NA | sent: 0A 04 02 C6"
    )
    assert "received: 7 B, 0A 04 02 00 2A" in lines[0]
    assert lines[0].endswith("| ok")
    # The per-byte lines are not logged.
    # The per-byte lines stay off the parent loggers.
    assert logging.getLogger(RAW_LOGGER).propagate is False


@pytest.mark.usefixtures("bus_log")
async def test_timeout_logged_at_flush(caplog: pytest.LogCaptureFixture) -> None:
    """A request with no answer is logged when the failure is."""
    protocol = _protocol(timeout=0.05)
    with pytest.raises(TimeoutError):
        await _read(protocol)
    assert _bus_lines(caplog) == []
    BUS_LOG.flush_older(0.0)
    (line,) = _bus_lines(caplog)
    assert "| received: nothing |" in line
    assert "timed out after 0." in line


@pytest.mark.usefixtures("bus_log")
async def test_incomplete_reply(caplog: pytest.LogCaptureFixture) -> None:
    """Part of a reply is shown with how much was expected."""
    protocol = _protocol(timeout=0.05)
    task = _read(protocol)
    await asyncio.sleep(0)
    protocol.data_received(REPLY[:4])
    with pytest.raises(TimeoutError):
        await task
    BUS_LOG.flush_older(0.0)
    (line,) = _bus_lines(caplog)
    assert "received: 4 B, 0A 04 02 00" in line
    assert line.endswith("4 of 7 B, incomplete")


@pytest.mark.usefixtures("bus_log")
async def test_crc_failed(caplog: pytest.LogCaptureFixture) -> None:
    """A whole reply with a bad CRC says so, with its bytes."""
    protocol = _protocol(timeout=0.05)
    task = _read(protocol)
    await asyncio.sleep(0)
    protocol.data_received(REPLY[:-1] + bytes([REPLY[-1] ^ 0xFF]))
    with pytest.raises((TimeoutError, CRCError)):
        await task
    line = _bus_lines(caplog)[0]
    assert line.endswith("| CRC failed")
    assert "received: 7 B, 0A 04 02 00 2A" in line


@pytest.mark.usefixtures("bus_log")
async def test_reply_after_noise(caplog: pytest.LogCaptureFixture) -> None:
    """A good reply behind a stray byte is found and the noise noted."""
    protocol = _protocol()
    task = _read(protocol)
    await asyncio.sleep(0)
    protocol.data_received(b"\x00" + REPLY)
    await task
    (line,) = _bus_lines(caplog)
    assert line.endswith("| ok, after 1 B of noise")


@pytest.mark.usefixtures("bus_log")
async def test_stray_bytes(caplog: pytest.LogCaptureFixture) -> None:
    """Bytes with no request out are logged on their own."""
    protocol = _protocol()
    protocol.data_received(b"\x01\x02")
    BUS_LOG.flush_older(0.0)
    (line,) = _bus_lines(caplog)
    assert "received: 2 B, 01 02 | no request pending" in line
    assert "no request pending, from " in line


@pytest.mark.usefixtures("bus_log")
def test_other_transports_pass_through(caplog: pytest.LogCaptureFixture) -> None:
    """Traffic that is not RTU framed goes on to tmodbus's own logger."""
    tmodbus = logging.getLogger("tmodbus")
    seen: list[logging.LogRecord] = []
    handler = logging.Handler()
    handler.emit = seen.append  # type: ignore[method-assign]
    tmodbus.addHandler(handler)
    log_raw_traffic("TCP", "sent", b"\x00\x01")
    passed = [
        r.getMessage()
        for r in caplog.records
        if r.name == RAW_LOGGER and r.args and r.args[0] == "TCP"
    ]
    tmodbus.removeHandler(handler)
    assert set(passed) == {"   TCP sent: 00 01 "}
    assert [r.getMessage() for r in seen] == ["   TCP sent: 00 01 "]
    assert _bus_lines(caplog) == []


def test_logger_handed_back() -> None:
    """Turning debug logging off restores the raw traffic logger."""
    raw = logging.getLogger(RAW_LOGGER)
    own = logging.getLogger(OWN_LOGGER)
    before = (raw.level, raw.propagate, list(raw.handlers))
    own.setLevel(logging.DEBUG)
    BUS_LOG.sync()
    assert raw.level == logging.DEBUG
    assert raw.propagate is False
    own.setLevel(logging.INFO)
    BUS_LOG.sync()
    own.setLevel(logging.NOTSET)
    assert (raw.level, raw.propagate, list(raw.handlers)) == before
