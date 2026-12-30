"""
The selec_em.read_sequence action: run a request sequence on a meter's port.

For debugging the line by hand. While a sequence runs, the Selec meters on the
port do not poll and the sequence has the line to itself, with no gaps but the
ones it names. Each request is logged, and the action returns the lot.

Syntax, steps separated by ``-``:

- ``11h``, ``10l``, ``10e``: a unit's settings, first live or first energy read.
- ``10i0+58``, ``11h13+1``: an exact input or holding register read.
- a plain number: the gap in ms, from the end of the reply before.
- ``( ... ){n}``: the group n times. Groups can nest.

Two requests with no number between them go out back to back. Each request is
shown as the sequence with that request in [brackets], and each repeat it is in
with its pass, as in ``(10-[10l]){17/50}``.
"""

from __future__ import annotations

import asyncio
import logging
import re
import time
from dataclasses import dataclass, field
from typing import TYPE_CHECKING, Any

from homeassistant.components.modbus import async_get_unit
from modbus_connection import ModbusError

from .bus_log import BUS_LOG, BUS_LOGGER, OWN_LOGGER
from .bus_log import clock as _clock
from .const import CONF_MODEL, CONF_UNIT_ID, DOMAIN, MODEL_EM2M, MODEL_EM4M
from .helpers import bus_id, create_modbus_params
from .selec_em_modbus import MODELS, REPLY_TIMEOUT

if TYPE_CHECKING:
    from collections.abc import Iterator, Mapping

    from homeassistant.config_entries import ConfigEntry
    from homeassistant.core import HomeAssistant

    from .coordinator import SelecCoordinator

# Limits that keep a sequence from tying up Home Assistant or the line. Every
# read, wait and pass of a group counts as a step, and the limits are checked
# on the parsed outline, before any step list is built.
MAX_STEPS = 1000
MAX_REPEAT = 1000
MAX_WAIT_MS = 60_000
# Selec polling on the port is paused for the whole run, so a run is capped at
# this long even if every read times out: its waits plus the reply timeout for
# each read.
MAX_RUN_TIME = 600.0
# Longer numbers are refused before they are converted.
_MAX_DIGITS = 6

# What h, l and e read on each model: table, address, count.
SHORTHAND: dict[str, dict[str, tuple[str, int, int]]] = {
    MODEL_EM4M: {
        "h": ("holding", 4, 12),
        "l": ("input", 0, 58),
        "e": ("input", 58, 56),
    },
    MODEL_EM2M: {
        "h": ("holding", 13, 1),
        "l": ("input", 14, 14),
        "e": ("input", 0, 34),
    },
}

_TOKEN = re.compile(
    r"\s*(?:"
    r"(?P<open>\()"
    r"|(?P<close>\))(?:\{(?P<times>\d+)\})?"
    r"|(?P<dash>-)"
    r"|(?P<exact>(?P<eu>\d+)(?P<et>[ih])(?P<ea>\d+)\+(?P<ec>\d+))"
    r"|(?P<short>(?P<su>\d+)(?P<sk>[hle]))"
    r"|(?P<gap>\d+)"
    r")\s*"
)

_LOGGER = logging.getLogger(__name__)
_BUS = logging.getLogger(BUS_LOGGER)

# Ports a sequence runs on: their meters do not poll.
RUNNING: set[str] = set()
_RUNS: dict[str, int] = {}


class SequenceError(ValueError):
    """A sequence that does not parse."""


@dataclass(frozen=True)
class Read:
    """One request, and where it is in the sequence's text."""

    unit: int
    table: str
    address: int
    count: int
    token: str
    span: tuple[int, int] = field(default=(0, 0), compare=False)

    @property
    def frame_start(self) -> bytes:
        """The request's first bytes on the line: unit, function and registers."""
        function = 3 if self.table == "holding" else 4
        return (
            bytes([self.unit, function])
            + self.address.to_bytes(2)
            + self.count.to_bytes(2)
        )


@dataclass(frozen=True)
class Wait:
    """A wait, and where it is in the sequence's text."""

    seconds: float
    token: str
    span: tuple[int, int] = field(default=(0, 0), compare=False)


@dataclass
class _Group:
    """A ( ... ){n} group, or the whole sequence."""

    times: int = 1
    # Where n is in the text, to show the pass in its place.
    times_span: tuple[int, int] | None = None
    items: list[Wait | Read | _Group] = field(default_factory=list)


@dataclass(frozen=True)
class Step:
    """A request or a wait, and the sequence with it in brackets."""

    item: Read | Wait
    where: str


def _read(match: re.Match[str], models: Mapping[int, str]) -> Read:
    if match["exact"]:
        unit, count = int(match["eu"]), int(match["ec"])
        table = "input" if match["et"] == "i" else "holding"
        address = int(match["ea"])
        token, span = match["exact"], match.span("exact")
    else:
        unit, kind = int(match["su"]), match["sk"]
        token, span = match["short"], match.span("short")
        if unit not in models:
            msg = f"{token}: unit {unit} is not a Selec meter on this port"
            raise SequenceError(msg)
        table, address, count = SHORTHAND[models[unit]][kind]
    if not 1 <= unit <= 247:  # noqa: PLR2004
        msg = f"{token}: unit {unit} is not 1 to 247"
        raise SequenceError(msg)
    if not 1 <= count <= 125:  # noqa: PLR2004
        msg = f"{token}: {count} registers is not 1 to 125"
        raise SequenceError(msg)
    return Read(unit, table, address, count, token, span)


def _number(text: str, most: int, what: str) -> int:
    """Read a count or a wait, refusing one over its limit."""
    if len(text) > _MAX_DIGITS or int(text) > most:
        msg = f"{text}: more than {most} {what}"
        raise SequenceError(msg)
    return int(text)


def _tree(text: str, models: Mapping[int, str]) -> _Group:
    """Read the sequence into nested groups."""
    stack = [_Group()]
    position = 0
    while position < len(text):
        match = _TOKEN.match(text, position)
        if match is None or match.end() == position:
            msg = f"cannot read {text[position : position + 12]!r}"
            raise SequenceError(msg)
        position = match.end()
        if match["open"]:
            group = _Group()
            stack[-1].items.append(group)
            stack.append(group)
        elif match["close"]:
            if len(stack) == 1:
                msg = "a ) with no ( before it"
                raise SequenceError(msg)
            group = stack.pop()
            if not group.items:
                msg = "an empty group"
                raise SequenceError(msg)
            if match["times"]:
                group.times = _number(match["times"], MAX_REPEAT, "repeats")
                group.times_span = match.span("times")
        elif match["gap"]:
            ms = _number(match["gap"], MAX_WAIT_MS, "ms of waiting in one step")
            stack[-1].items.append(Wait(ms / 1000, match["gap"], match.span("gap")))
        elif not match["dash"]:
            stack[-1].items.append(_read(match, models))
    if len(stack) != 1:
        msg = "a ( with no ) after it"
        raise SequenceError(msg)
    return stack[0]


@dataclass(frozen=True)
class _Size:
    """What a group comes to once expanded, worked out without expanding it."""

    steps: int
    reads: int
    wait: float


def _size(group: _Group) -> _Size:
    steps = reads = 0
    wait = 0.0
    for item in group.items:
        if isinstance(item, _Group):
            inner = _size(item)
            steps, reads, wait = (
                steps + inner.steps,
                reads + inner.reads,
                wait + inner.wait,
            )
        elif isinstance(item, Read):
            steps, reads = steps + 1, reads + 1
        else:
            steps, wait = steps + 1, wait + item.seconds
    # Each pass of a repeated group is a step of its own.
    passes = group.times if group.times_span else 0
    return _Size(steps * group.times + passes, reads * group.times, wait * group.times)


def _check(size: _Size) -> None:
    """Refuse a sequence too big or too long to run."""
    if size.steps > MAX_STEPS:
        msg = f"more than {MAX_STEPS} steps (every read, wait and group repeat counts)"
        raise SequenceError(msg)
    worst = size.wait + size.reads * REPLY_TIMEOUT
    if worst > MAX_RUN_TIME:
        msg = (
            f"up to {worst:g} s to run with every read timing out, "
            f"more than {MAX_RUN_TIME:g} s"
        )
        raise SequenceError(msg)


def _walk(
    group: _Group, passes: tuple[tuple[_Group, int], ...]
) -> Iterator[tuple[Wait | Read, tuple[tuple[_Group, int], ...]]]:
    """Yield waits and reads in order, each with the passes it is in."""
    for number in range(1, group.times + 1):
        inside = (*passes, (group, number)) if group.times_span else passes
        for item in group.items:
            if isinstance(item, _Group):
                yield from _walk(item, inside)
            else:
                yield item, inside


def _show(text: str, item: Read | Wait, passes: tuple[tuple[_Group, int], ...]) -> str:
    """Show the sequence with the step in brackets and each repeat's pass."""
    edits = [(item.span[0], item.span[1], f"[{item.token}]")]
    for group, number in passes:
        assert group.times_span is not None  # noqa: S101
        edits.append((*group.times_span, f"{number}/{group.times}"))
    for start, end, new in sorted(edits, reverse=True):
        text = text[:start] + new + text[end:]
    return text


def parse(text: str, models: Mapping[int, str]) -> list[Step]:
    """Turn a sequence into its requests and waits, in order."""
    tree = _tree(text, models)
    size = _size(tree)
    if not size.reads:
        msg = "no request in it"
        raise SequenceError(msg)
    _check(size)
    items = list(_walk(tree, ()))
    # Two requests with no number between them go out back to back.
    return [Step(item, _show(text, item, passes)) for item, passes in items]


def bus_models(hass: HomeAssistant, entry: ConfigEntry) -> dict[int, str]:
    """Map the unit ids of the Selec meters on an entry's port to their models."""
    port = bus_id(entry.data)
    return {
        other.data[CONF_UNIT_ID]: other.data[CONF_MODEL]
        for other in hass.config_entries.async_entries(DOMAIN)
        if bus_id(other.data) == port
    }


async def async_run(
    hass: HomeAssistant, entry: ConfigEntry, text: str
) -> dict[str, Any]:
    """
    Run a sequence once on the port of entry's meter and report each request.

    Raises ``SequenceError`` for a sequence that does not parse, or while
    another sequence runs on the same port.
    """
    port = bus_id(entry.data)
    models = bus_models(hass, entry)
    steps = parse(text, models)
    if port in RUNNING:
        msg = f"a read sequence is already running on {port}"
        raise SequenceError(msg)
    RUNNING.add(port)
    run = _RUNS[port] = _RUNS.get(port, 0) + 1
    paused = _pause_polling(hass, port)
    own = logging.getLogger(OWN_LOGGER)
    level = own.level
    spaced: set[int] = set()
    params = create_modbus_params(entry.data)
    results: list[dict[str, Any]] = []
    failed = 0
    requests = sum(isinstance(step.item, Read) for step in steps)
    try:
        # Polls already under way finish first, so none goes out in between.
        if busy := [c for c in paused if not c.idle.is_set()]:
            _LOGGER.warning(
                "SEQUENCE run %d WAITING for %d polls to finish: %s",
                run,
                len(busy),
                ", ".join(c.name for c in busy),
            )
            await asyncio.gather(*(c.idle.wait() for c in busy))
        own.setLevel(logging.DEBUG)
        BUS_LOG.start()
        _LOGGER.warning(
            'SEQUENCE run %d START "%s" (%d requests) on %s; Selec meters on the '
            "port do not poll until it ends",
            run,
            text,
            requests,
            port,
        )
        for step in steps:
            tag = f"SEQUENCE run {run}: {step.where}"
            stamp = _clock(time.time())
            item = step.item
            if isinstance(item, Wait):
                line = f"{tag} | wait: {item.token} ms"
                _BUS.debug("%s", line)
                results.append(
                    {
                        "time": stamp,
                        "step": step.where,
                        "wait_ms": int(item.token),
                        "line": f"{stamp} {line}",
                    }
                )
                await asyncio.sleep(item.seconds)
                continue
            fresh = item.unit not in spaced
            spaced.add(item.unit)
            result = await _async_request(hass, entry, step, tag, stamp, fresh=fresh)
            failed += not result["ok"]
            results.append(result)
        _LOGGER.warning(
            "SEQUENCE run %d END: %d ok, %d failed", run, requests - failed, failed
        )
    finally:
        BUS_LOG.tag = None
        for number in spaced:
            unit = async_get_unit(hass, entry, params, number)
            model = models.get(number)
            unit.set_message_spacing(MODELS[model].message_spacing if model else 0)
        for coordinator in paused:
            coordinator.resume()
        own.setLevel(level)
        BUS_LOG.sync()
        RUNNING.discard(port)
    return {
        "port": port,
        "sequence": text,
        "requests": requests,
        "ok": requests - failed,
        "failed": failed,
        "results": results,
    }


async def _async_request(  # noqa: PLR0913
    hass: HomeAssistant,
    entry: ConfigEntry,
    step: Step,
    tag: str,
    stamp: str,
    *,
    fresh: bool,
) -> dict[str, Any]:
    """Send one request; report the registers read, or the error, and its line."""
    read = step.item
    assert isinstance(read, Read)  # noqa: S101
    unit = async_get_unit(hass, entry, create_modbus_params(entry.data), read.unit)
    if fresh:
        # Only the sequence's own waits apply while it runs.
        unit.set_message_spacing(0)
    call = (
        unit.read_holding_registers
        if read.table == "holding"
        else unit.read_input_registers
    )
    result: dict[str, Any] = {
        "time": stamp,
        "step": step.where,
        "unit": read.unit,
        "table": read.table,
        "address": read.address,
        "count": read.count,
        "ok": True,
        "values": None,
    }
    BUS_LOG.tag = (read.frame_start, tag)
    try:
        result["values"] = list(await call(read.address, read.count))
    except ModbusError as err:
        BUS_LOG.tag = None
        BUS_LOG.flush_older(1.0)
        result["ok"] = False
        result["error"] = str(err)
        _LOGGER.warning("SEQUENCE FAIL %s: %s", tag[len("SEQUENCE ") :], err)
    finally:
        BUS_LOG.tag = None
    line = BUS_LOG.tagged.pop(tag, f"{tag} | {result.get('error', 'ok')}")
    result["line"] = f"{stamp} {line}"
    return result


def _pause_polling(hass: HomeAssistant, port: str) -> list[SelecCoordinator]:
    """Stop every Selec meter on the port from polling; return what was paused."""
    paused: list[SelecCoordinator] = []
    for other in hass.config_entries.async_loaded_entries(DOMAIN):
        if bus_id(other.data) == port:
            runtime = other.runtime_data
            for coordinator in (runtime.live, runtime.energy):
                coordinator.pause()
                paused.append(coordinator)
    return paused
