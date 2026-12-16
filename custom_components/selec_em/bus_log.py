"""
One debug line per request on a serial Modbus line.

tmodbus logs the raw traffic as it arrives, and a USB adapter hands it over
about a byte at a time, so one reply becomes dozens of lines. While debug
logging is on for this integration, the raw traffic logger is taken over:
its records are gathered per request and logged as one line on
``custom_components.selec_em.bus``, saying what was sent, what came back and
when, and whether the reply was whole. When debug logging goes off, the
logger is handed back as it was.
"""

from __future__ import annotations

import logging
import sys
import time
from dataclasses import dataclass, field
from typing import TYPE_CHECKING, Any

if TYPE_CHECKING:
    from types import FrameType

RAW_LOGGER = "tmodbus.raw_traffic"
BUS_LOGGER = "custom_components.selec_em.bus"
OWN_LOGGER = "custom_components.selec_em"

# Transports whose traffic is RTU framed; the rest pass through unchanged.
_RTU_TRANSPORTS = {"RTU", "RTU/TCP"}

_FUNCTIONS = {
    1: "coils",
    2: "discrete",
    3: "holding",
    4: "input",
    5: "write coil",
    6: "write holding",
    15: "write coils",
    16: "write holdings",
}
_READS = {1, 2, 3, 4}
_WRITES = {5, 6, 15, 16}
_EXCEPTION = 0x80
# Replies up to this long are shown whole when they are fine.
_SHORT_REPLY = 16

_LOGGER = logging.getLogger(BUS_LOGGER)


def _crc16(data: bytes) -> bytes:
    crc = 0xFFFF
    for byte in data:
        crc ^= byte
        for _ in range(8):
            crc = (crc >> 1) ^ 0xA001 if crc & 1 else crc >> 1
    return crc.to_bytes(2, "little")


def _hex(data: bytes | bytearray) -> str:
    return data.hex(" ").upper()


def _ms(seconds: float) -> str:
    return f"{seconds * 1000:.0f} ms"


def clock(stamp: float) -> str:
    """Show a time of day to the millisecond."""
    millis = int(stamp % 1 * 1000)
    return f"{time.strftime('%H:%M:%S', time.localtime(stamp))}.{millis:03d}"


def describe_request(frame: bytes) -> str:
    """Say what a request asks for: unit, table and registers."""
    if len(frame) < 4:  # noqa: PLR2004
        return f"{len(frame)} B request"
    unit, function = frame[0], frame[1]
    name = _FUNCTIONS.get(function, f"function {function}")
    text = f"unit {unit} {name}"
    if len(frame) >= 8 and function in _READS | _WRITES:  # noqa: PLR2004
        address = int.from_bytes(frame[2:4])
        value = int.from_bytes(frame[4:6])
        if function in {5, 6}:
            text += f" {address} = {value}"
        else:
            text += f" {address}+{value}"
    return text


def expected_reply_length(request: bytes, reply: bytes | bytearray) -> int | None:
    """Return how long the reply to a request will be, once that is known."""
    if len(reply) < 2:  # noqa: PLR2004
        return None
    function = reply[1]
    if function & _EXCEPTION:
        return 5
    if len(request) >= 2 and function != request[1]:  # noqa: PLR2004
        return None
    if function in _READS:
        return 5 + reply[2] if len(reply) >= 3 else None  # noqa: PLR2004
    if function in _WRITES:
        return 8
    return None


@dataclass
class _Exchange:
    """A request and the bytes that came back for it."""

    request: bytes
    sent: float
    quiet: float | None
    reply: bytearray = field(default_factory=bytearray)
    first: float | None = None
    last: float | None = None
    tag: str | None = None

    def add(self, data: bytes, stamp: float) -> None:
        if self.first is None:
            self.first = stamp
        self.last = stamp
        self.reply.extend(data)

    def head(self) -> list[str]:
        quiet = "NA" if self.quiet is None else _ms(self.quiet)
        parts = [describe_request(self.request), f"quiet: {quiet}"]
        parts.append(f"sent: {_hex(self.request)}")
        return parts

    def timing(self) -> str:
        if self.first is None or self.last is None:
            return ""
        return (
            f"reply begin: {_ms(self.first - self.sent)}, "
            f"end: {_ms(self.last - self.sent)}"
        )

    def verdict(self) -> str | None:
        """Return how the reply ended, or None while it may still come."""
        reply = self.reply
        unit, function = self.request[0], self.request[1]
        for start in range(len(reply) - 1):
            if reply[start] != unit or reply[start + 1] & 0x7F != function:
                continue
            candidate = reply[start:]
            expected = expected_reply_length(self.request, candidate)
            if expected is None or len(candidate) < expected:
                return None
            frame = bytes(candidate[:expected])
            if _crc16(frame[:-2]) != frame[-2:]:
                if start == 0:
                    return "CRC failed"
                continue
            notes = []
            if start:
                notes.append(f"after {start} B of noise")
            if extra := len(candidate) - expected:
                notes.append(f"{extra} B more")
            tail = f", {', '.join(notes)}" if notes else ""
            if frame[1] & _EXCEPTION:
                return f"exception {frame[2]}{tail}"
            return f"ok{tail}"
        return None


class _Stream:
    """The traffic of one serial line."""

    def __init__(self, label: str) -> None:
        self.label = label
        self.exchange: _Exchange | None = None
        self.stray = bytearray()
        self.stray_at: float | None = None
        self.activity: float | None = None

    def sent(self, data: bytes, stamp: float) -> None:
        self.close()
        quiet = None if self.activity is None else stamp - self.activity
        tag = None
        if BUS_LOG.tag is not None and bytes(data).startswith(BUS_LOG.tag[0]):
            tag, BUS_LOG.tag = BUS_LOG.tag[1], None
        self.exchange = _Exchange(bytes(data), stamp, quiet, tag=tag)
        self.activity = stamp

    def received(self, data: bytes, stamp: float) -> None:
        self.activity = stamp
        exchange = self.exchange
        if exchange is None:
            if self.stray_at is None:
                self.stray_at = stamp
            self.stray.extend(data)
            return
        exchange.add(data, stamp)
        if (verdict := exchange.verdict()) is not None:
            self._log(exchange, verdict)
            self.exchange = None

    def close(self, now: float | None = None, age: float = 0.0) -> None:
        """
        Log what is pending: an unfinished reply and bytes nobody asked for.

        A request is left waiting if it went out less than age seconds ago.
        """
        now = time.time() if now is None else now
        exchange = self.exchange
        if exchange is not None and now - exchange.sent >= age:
            self.exchange = None
            reply = exchange.reply
            expected = expected_reply_length(exchange.request, reply)
            if not reply:
                verdict = f"timed out after {now - exchange.sent:.1f} s"
            elif expected is None or reply[0] != exchange.request[0]:
                verdict = "no reply frame in it"
            else:
                verdict = f"{len(reply)} of {expected} B, incomplete"
            self._log(exchange, verdict, late=True)
        if self.stray:
            stamp = self.stray_at or 0.0
            _LOGGER.debug(
                "%sreceived: %d B, %s | no request pending, from %s",
                self.prefix,
                len(self.stray),
                _hex(self.stray),
                clock(stamp),
            )
            self.stray.clear()
            self.stray_at = None

    @property
    def prefix(self) -> str:
        return f"{self.label}: " if self.label else ""

    def _log(self, exchange: _Exchange, verdict: str, *, late: bool = False) -> None:
        reply = exchange.reply
        if not reply:
            got = "received: nothing"
        elif verdict.startswith("ok") and len(reply) > _SHORT_REPLY:
            got = f"received: {len(reply)} B, {_hex(reply[:3])} … {_hex(reply[-2:])}"
        else:
            got = f"received: {len(reply)} B, {_hex(reply)}"
        parts = [*exchange.head(), got]
        if timing := exchange.timing():
            parts.append(timing)
        parts.append(verdict)
        # A line logged after its request (a timeout) says when that went out.
        logged = list(parts)
        if late:
            logged[len(exchange.head()) - 1] += f" at {clock(exchange.sent)}"
        if exchange.tag:
            # A read sequence names the request in place of the port, and takes
            # the line back for its own report, which is timed already.
            BUS_LOG.tagged[exchange.tag] = f"{exchange.tag} | {' | '.join(parts)}"
            _LOGGER.debug("%s | %s", exchange.tag, " | ".join(logged))
        else:
            _LOGGER.debug("%s%s", self.prefix, " | ".join(logged))


def _line_of(frame: FrameType | None) -> tuple[int, str]:
    """Find the tmodbus protocol that logged, and name its line."""
    while frame is not None:
        if frame.f_code.co_filename.replace("\\", "/").find("tmodbus/transport/") >= 0:
            owner: Any = frame.f_locals.get("self")
            if owner is not None:
                return id(owner), _label(owner)
        frame = frame.f_back
    return 0, ""


def _label(owner: Any) -> str:
    for candidate in (owner, getattr(owner.on_connection_lost, "__self__", None)):
        for name in ("port", "host"):
            if (value := getattr(candidate, name, None)) is not None:
                return str(value)
    return ""


class BusLogHandler(logging.Handler):
    """Gather tmodbus raw traffic records into one line per request."""

    def __init__(self) -> None:
        """Initialize the handler."""
        super().__init__(logging.DEBUG)
        self._streams: dict[int, _Stream] = {}

    def emit(self, record: logging.LogRecord) -> None:
        """Take one raw traffic record."""
        args = record.args
        if (
            not isinstance(args, tuple)
            or len(args) < 3  # noqa: PLR2004
            or str(args[0]).strip() not in _RTU_TRANSPORTS
            or args[1] not in {"sent", "recv"}
        ):
            logging.getLogger("tmodbus").handle(record)
            return
        try:
            data = bytes.fromhex(str(args[2]))
        except ValueError:
            logging.getLogger("tmodbus").handle(record)
            return
        key, label = _line_of(sys._getframe(1))  # noqa: SLF001
        stream = self._streams.get(key)
        if stream is None:
            stream = self._streams[key] = _Stream(label)
        if args[1] == "sent":
            stream.sent(data, record.created)
        else:
            stream.received(data, record.created)

    def flush_older(self, age: float) -> None:
        """Log requests left waiting age seconds or longer, and stray bytes."""
        now = time.time()
        for stream in self._streams.values():
            stream.close(now, age)

    def flush(self) -> None:
        """Log everything still pending."""
        for stream in self._streams.values():
            stream.close()


class _BusLog:
    """Take the raw traffic logger over while debug logging is on."""

    def __init__(self) -> None:
        self.handler: BusLogHandler | None = None
        # For the read sequence action: a request's first bytes and the name to
        # log it under, set just before it and taken by the request that
        # matches; and the lines logged under such names.
        self.tag: tuple[bytes, str] | None = None
        self.tagged: dict[str, str] = {}
        self._saved: tuple[int, bool] = (logging.NOTSET, True)

    def sync(self) -> None:
        """Follow the integration's debug logging setting."""
        if logging.getLogger(OWN_LOGGER).isEnabledFor(logging.DEBUG):
            self.start()
        else:
            self.stop()

    def start(self) -> None:
        if self.handler is not None:
            return
        raw = logging.getLogger(RAW_LOGGER)
        self._saved = (raw.level, raw.propagate)
        self.handler = BusLogHandler()
        raw.addHandler(self.handler)
        raw.setLevel(logging.DEBUG)
        raw.propagate = False
        _LOGGER.debug("Logging one line per request on the serial line")

    def stop(self) -> None:
        if (handler := self.handler) is None:
            return
        handler.flush()
        self.handler = None
        raw = logging.getLogger(RAW_LOGGER)
        raw.removeHandler(handler)
        raw.setLevel(self._saved[0])
        raw.propagate = self._saved[1]

    def flush_older(self, age: float) -> None:
        if self.handler is not None:
            self.handler.flush_older(age)


BUS_LOG = _BusLog()
