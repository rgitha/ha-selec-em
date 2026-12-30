"""Tests for the read sequence action."""

from __future__ import annotations

import asyncio
import re
from typing import TYPE_CHECKING
from unittest.mock import patch

import pytest
from homeassistant.core import Context
from homeassistant.exceptions import ServiceValidationError, Unauthorized
from homeassistant.helpers import device_registry as dr
from modbus_connection import ModbusTimeoutError

from custom_components.selec_em import read_sequence
from custom_components.selec_em.bus_log import BUS_LOG, BUS_LOGGER
from custom_components.selec_em.const import DOMAIN, MODEL_EM2M, MODEL_EM4M
from custom_components.selec_em.read_sequence import SequenceError, parse

from .test_bus_log import _protocol, _read, bus_log  # noqa: F401

if TYPE_CHECKING:
    from homeassistant.core import HomeAssistant
    from modbus_connection.mock import MockModbusConnection, MockModbusUnit
    from pytest_homeassistant.common import MockConfigEntry, MockUser

MODELS = {10: MODEL_EM4M, 11: MODEL_EM2M}


def test_parse_example() -> None:
    """The example from the request parses into its requests and waits."""
    steps = parse(
        "11h-10-10l-1000-11h-100-10l-1000-11h-1000-10l-1000-11h-(10-10l){50}",
        MODELS,
    )
    assert len(steps) == 113
    assert [s.item.token for s in steps[:6]] == [
        "11h",
        "10",
        "10l",
        "1000",
        "11h",
        "100",
    ]
    assert steps[0].item == read_sequence.Read(11, "holding", 13, 1, "11h")
    assert steps[1].item == read_sequence.Wait(0.01, "10")
    assert steps[2].item == read_sequence.Read(10, "input", 0, 58, "10l")
    assert steps[2].where == (
        "11h-10-[10l]-1000-11h-100-10l-1000-11h-1000-10l-1000-11h-(10-10l){50}"
    )
    assert steps[15].where == (
        "11h-10-10l-1000-11h-100-10l-1000-11h-1000-10l-1000-11h-([10]-10l){2/50}"
    )
    assert steps[16].where == (
        "11h-10-10l-1000-11h-100-10l-1000-11h-1000-10l-1000-11h-(10-[10l]){2/50}"
    )


def test_parse_details() -> None:
    """Exact reads, nesting, and waits at the start and end."""
    steps = parse("500-10i710+1-((11e){2}-5){2}-10h-20000", MODELS)
    assert [s.item.token for s in steps] == [
        "500",
        "10i710+1",
        "11e",
        "11e",
        "5",
        "11e",
        "11e",
        "5",
        "10h",
        "20000",
    ]
    assert steps[1].item == read_sequence.Read(10, "input", 710, 1, "10i710+1")
    assert steps[8].item == read_sequence.Read(10, "holding", 4, 12, "10h")
    assert steps[0].where == "[500]-10i710+1-((11e){2}-5){2}-10h-20000"
    assert steps[3].where == "500-10i710+1-(([11e]){2/2}-5){1/2}-10h-20000"
    assert steps[7].where == "500-10i710+1-((11e){2}-[5]){2/2}-10h-20000"


def test_limits_allow_ordinary_sequences() -> None:
    """Sequences of the size used in practice stay within the limits."""
    assert len(parse("(3000-11h-10l){20}", MODELS)) == 60
    assert len(parse("(10l){299}", MODELS)) == 299
    # Waits up to the run time are fine: 9 min of waits and one read.
    assert len(parse("(60000){9}-10l", MODELS)) == 10
    # Toward the limit, each pass of a group counts too: 60 steps and 20 passes.
    tree = read_sequence._tree("(3000-11h-10l){20}", MODELS)  # noqa: SLF001
    assert read_sequence._size(tree).steps == 80  # noqa: SLF001


@pytest.mark.parametrize(
    ("text", "error"),
    [
        ("", "no request"),
        ("100", "no request"),
        ("12h", "unit 12 is not a Selec meter"),
        ("10x", "cannot read"),
        ("(10l", "a ( with no )"),
        ("10l)", "a ) with no ("),
        ("10i0+200", "200 registers"),
        ("(10l){20000}", "more than 1000 repeats"),
        # The review's example: an empty-looking group repeated a billion times.
        ("(1){999999999}-10l", "more than 1000 repeats"),
        ("()-10l", "an empty group"),
        ("(){5}-10l", "an empty group"),
        ("60001-10l", "more than 60000 ms"),
        ("1234567-10l", "more than 60000 ms"),
        # Waits and group passes count as steps, not only reads.
        ("((1-1){1000}){1000}-10l", "more than 1000 steps"),
        ("(60000){11}-10l", "up to 662 s to run"),
        ("((10l){1000}){1}", "more than 1000 steps"),
        ("(10l){301}", "up to 602 s to run"),
    ],
)
def test_parse_errors(text: str, error: str) -> None:
    """A sequence that does not parse says why."""
    with pytest.raises(SequenceError, match=re.escape(error)):
        parse(text, MODELS)


@pytest.mark.usefixtures("bus_log")
async def test_bus_line_names_the_step(caplog: pytest.LogCaptureFixture) -> None:
    """A request sent with a tag is logged under it, in place of the port."""
    BUS_LOG.tag = (bytes.fromhex("0A 04 02 C6 00 01"), "SEQUENCE cycle 1: [10l]-100")
    protocol = _protocol(timeout=0.05)
    with pytest.raises(TimeoutError):
        await _read(protocol)
    BUS_LOG.flush_older(0.0)
    (line,) = [
        r.getMessage()
        for r in caplog.records
        if r.name == BUS_LOGGER and "unit" in r.getMessage()
    ]
    assert line.startswith("SEQUENCE cycle 1: [10l]-100 | unit 10 input 710+1 | ")
    assert BUS_LOG.tag is None
    # The action takes the line back for its report.
    # A late line says when its request went out; the report is timed already.
    assert " at " in line
    tagged = BUS_LOG.tagged.pop("SEQUENCE cycle 1: [10l]-100")
    assert tagged == re.sub(r" at \d\d:\d\d:\d\d\.\d{3}", "", line)


@pytest.mark.usefixtures("bus_log")
async def test_bus_tag_only_on_its_request(caplog: pytest.LogCaptureFixture) -> None:
    """A tag waits for the request it names; another request keeps the port."""
    BUS_LOG.tag = (bytes.fromhex("0B 03 00 0D 00 01"), "SEQUENCE run 1: [11h]")
    protocol = _protocol(timeout=0.05)
    with pytest.raises(TimeoutError):
        await _read(protocol)
    BUS_LOG.flush_older(0.0)
    (line,) = [
        r.getMessage()
        for r in caplog.records
        if r.name == BUS_LOGGER and "unit" in r.getMessage()
    ]
    assert line.startswith("/dev/ttyUSB0: unit 10 input 710+1")
    assert BUS_LOG.tag is not None
    BUS_LOG.tag = None


def test_frame_start() -> None:
    """A read knows how its request starts on the line."""
    (step,) = parse("11h", MODELS)
    assert step.item.frame_start == bytes.fromhex("0B 03 00 0D 00 01")


@pytest.fixture(autouse=True)
def fresh_runs() -> None:
    """Start each test's run numbers from 1."""
    read_sequence._RUNS.clear()  # noqa: SLF001


def _patched(mock_connection: MockModbusConnection):  # noqa: ANN202
    return patch.object(
        read_sequence,
        "async_get_unit",
        side_effect=lambda hass, entry, params, unit: mock_connection.for_unit(unit),
    )


async def _run(
    hass: HomeAssistant, entry: MockConfigEntry | None, sequence: str
) -> dict:
    data = {"sequence": sequence}
    if entry is not None:
        device = dr.async_get(hass).async_get_device_by_identifier(
            (DOMAIN, entry.entry_id), entry.entry_id
        )
        assert device is not None
        data["meter"] = device.id
    return await hass.services.async_call(
        DOMAIN, "read_sequence", data, blocking=True, return_response=True
    )


@pytest.mark.usefixtures("mock_get_unit")
async def test_action_runs_a_sequence(
    hass: HomeAssistant,
    em4m_entry: MockConfigEntry,
    mock_connection: MockModbusConnection,
    caplog: pytest.LogCaptureFixture,
) -> None:
    """The action runs the sequence once, pauses polling and reports each request."""
    em4m_entry.add_to_hass(hass)
    assert await hass.config_entries.async_setup(em4m_entry.entry_id)
    await hass.async_block_till_done(wait_background_tasks=True)
    energy = em4m_entry.runtime_data.energy
    interval = energy.update_interval
    paused: list[object] = []

    original = read_sequence._async_request  # noqa: SLF001

    async def step(*args: object, **kwargs: object) -> tuple[str, bool]:
        paused.append(energy.update_interval)
        return await original(*args, **kwargs)

    with _patched(mock_connection), patch.object(read_sequence, "_async_request", step):
        response = await _run(hass, em4m_entry, "10l-10-(10h){2}")

    assert response["requests"] == 3
    assert response["ok"] == 3
    assert response["failed"] == 0
    results = response["results"]
    assert all(re.fullmatch(r"\d\d:\d\d:\d\d\.\d{3}", r["time"]) for r in results)
    assert [r["line"].split(" ", 1)[1] for r in results] == [
        "SEQUENCE run 1: [10l]-10-(10h){2} | ok",
        "SEQUENCE run 1: 10l-[10]-(10h){2} | wait: 10 ms",
        "SEQUENCE run 1: 10l-10-([10h]){1/2} | ok",
        "SEQUENCE run 1: 10l-10-([10h]){2/2} | ok",
    ]
    live, wait, settings = results[0], results[1], results[2]
    assert live["step"] == "[10l]-10-(10h){2}"
    assert (live["unit"], live["table"], live["address"], live["count"]) == (
        10,
        "input",
        0,
        58,
    )
    assert live["ok"] is True
    assert len(live["values"]) == 58
    assert wait == {
        "time": wait["time"],
        "step": "10l-[10]-(10h){2}",
        "wait_ms": 10,
        "line": wait["line"],
    }
    # Settings block 4+12: wiring (40004) first, as the meter holds it.
    assert settings["values"][0] == mock_connection.for_unit(10).holding[4]
    assert paused == [None, None, None]  # no polling while it ran
    assert energy.update_interval == interval  # and back after
    assert mock_connection.for_unit(10).message_spacing == 0.1
    assert 'SEQUENCE run 1 START "10l-10-(10h){2}" (3 requests)' in caplog.text
    assert "SEQUENCE run 1 END: 3 ok, 0 failed" in caplog.text
    assert not read_sequence.RUNNING


@pytest.mark.usefixtures("mock_get_unit")
async def test_action_is_for_admins_only(
    hass: HomeAssistant,
    em4m_entry: MockConfigEntry,
    hass_read_only_user: MockUser,
) -> None:
    """A user who is not an admin cannot run a sequence."""
    em4m_entry.add_to_hass(hass)
    assert await hass.config_entries.async_setup(em4m_entry.entry_id)
    await hass.async_block_till_done(wait_background_tasks=True)

    with pytest.raises(Unauthorized):
        await hass.services.async_call(
            DOMAIN,
            "read_sequence",
            {"sequence": "10l"},
            blocking=True,
            return_response=True,
            context=Context(user_id=hass_read_only_user.id),
        )


@pytest.mark.usefixtures("mock_get_unit")
async def test_action_refuses_a_bad_sequence(
    hass: HomeAssistant, em4m_entry: MockConfigEntry
) -> None:
    """A sequence that does not parse is refused with the reason."""
    em4m_entry.add_to_hass(hass)
    assert await hass.config_entries.async_setup(em4m_entry.entry_id)
    await hass.async_block_till_done(wait_background_tasks=True)

    with pytest.raises(ServiceValidationError, match="cannot read"):
        await _run(hass, em4m_entry, "10q")
    with pytest.raises(ServiceValidationError, match="not a loaded Selec meter"):
        await hass.services.async_call(
            DOMAIN,
            "read_sequence",
            {"meter": "nope", "sequence": "10l"},
            blocking=True,
            return_response=True,
        )


@pytest.mark.usefixtures("mock_get_unit")
async def test_action_without_a_meter_takes_the_only_port(
    hass: HomeAssistant,
    em4m_entry: MockConfigEntry,
    mock_connection: MockModbusConnection,
) -> None:
    """With every meter on one port, the meter can be left out."""
    em4m_entry.add_to_hass(hass)
    assert await hass.config_entries.async_setup(em4m_entry.entry_id)
    await hass.async_block_till_done(wait_background_tasks=True)

    with _patched(mock_connection):
        response = await _run(hass, None, "10l")

    assert response["ok"] == 1
    assert response["port"].endswith("usb-FTDI_FT232R_USB_UART-if00-port0")


@pytest.mark.usefixtures("mock_get_unit")
async def test_action_reports_a_failure(
    hass: HomeAssistant,
    em4m_entry: MockConfigEntry,
    em4m_unit: MockModbusUnit,
    mock_connection: MockModbusConnection,
) -> None:
    """A request that fails is counted and reported, and the run goes on."""
    em4m_entry.add_to_hass(hass)
    assert await hass.config_entries.async_setup(em4m_entry.entry_id)
    await hass.async_block_till_done(wait_background_tasks=True)
    em4m_unit.fail_requests(ModbusTimeoutError("Response timeout after 2.0 seconds"))

    with _patched(mock_connection):
        response = await _run(hass, em4m_entry, "10l")

    assert response["failed"] == 1
    (result,) = response["results"]
    assert result["ok"] is False
    assert result["values"] is None
    assert "timeout" in result["error"]
    assert result["line"].split(" ", 1)[1].startswith("SEQUENCE run 1: [10l] | ")


@pytest.mark.usefixtures("mock_get_unit")
async def test_action_waits_for_polls_under_way(
    hass: HomeAssistant,
    em4m_entry: MockConfigEntry,
    mock_connection: MockModbusConnection,
    caplog: pytest.LogCaptureFixture,
) -> None:
    """A poll already under way finishes before the sequence's first request."""
    em4m_entry.add_to_hass(hass)
    assert await hass.config_entries.async_setup(em4m_entry.entry_id)
    await hass.async_block_till_done(wait_background_tasks=True)
    live = em4m_entry.runtime_data.live
    live.idle.clear()  # as if a live poll were waiting for the line

    with _patched(mock_connection):
        task = hass.async_create_task(_run(hass, em4m_entry, "10l"))
        await asyncio.sleep(0.05)
        assert "SEQUENCE run 1 WAITING for 1 polls to finish" in caplog.text
        assert "SEQUENCE run 1 START" not in caplog.text
        with pytest.raises(ServiceValidationError, match="already running"):
            await _run(hass, em4m_entry, "10l")
        live.idle.set()
        response = await task

    assert response["ok"] == 1
