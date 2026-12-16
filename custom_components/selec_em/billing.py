"""Billing cycles: energy used since the meter reading day, from recorder history."""

from __future__ import annotations

import calendar
import logging
from datetime import date, datetime, timedelta
from typing import TYPE_CHECKING

from homeassistant.components.recorder import get_instance
from homeassistant.components.recorder.statistics import statistics_during_period
from homeassistant.const import UnitOfEnergy
from homeassistant.core import CALLBACK_TYPE, HomeAssistant, callback
from homeassistant.helpers.event import async_track_point_in_time
from homeassistant.util import dt as dt_util

from .counters import energy_step

if TYPE_CHECKING:
    from collections.abc import Callable

    from homeassistant.components.recorder.statistics import StatisticsRow

    from .coordinator import SelecCoordinator

_LOGGER = logging.getLogger(__name__)

# How far back to look for the last reading before a cycle boundary.
_LOOKBACK = timedelta(days=62)


_DECEMBER = 12


def _month_before(year: int, month: int) -> tuple[int, int]:
    return (year - 1, _DECEMBER) if month == 1 else (year, month - 1)


def _month_after(year: int, month: int) -> tuple[int, int]:
    return (year + 1, 1) if month == _DECEMBER else (year, month + 1)


def _start_in(year: int, month: int, day: int) -> datetime:
    """Midnight on the reading day of a month; a short month uses its last day."""
    last = calendar.monthrange(year, month)[1]
    return dt_util.start_of_local_day(date(year, month, min(day, last)))


def cycle_starts(now: datetime, day: int) -> tuple[datetime, datetime, datetime]:
    """Return the starts of the previous, current and next cycle around ``now``."""
    local = dt_util.as_local(now)
    year, month = local.year, local.month
    start = _start_in(year, month, day)
    if start > local:
        year, month = _month_before(year, month)
        start = _start_in(year, month, day)
    return (
        _start_in(*_month_before(year, month), day),
        start,
        _start_in(*_month_after(year, month), day),
    )


_UNITS: dict[str, str] = {"energy": UnitOfEnergy.KILO_WATT_HOUR}


def _rows(
    hass: HomeAssistant, statistic_id: str, start: datetime, end: datetime | None
) -> list[StatisticsRow]:
    return statistics_during_period(
        hass, start, end, {statistic_id}, "hour", _UNITS, {"state", "sum"}
    ).get(statistic_id, [])


def _sum_at(
    hass: HomeAssistant, statistic_id: str, at: datetime
) -> tuple[float | None, datetime | None]:
    """
    Return the statistics sum at ``at``, and when it was taken if later.

    The sum carries on across resets and wraps, unlike the meter's reading.
    The last hourly row before ``at`` ends at ``at``, so its sum is the one at
    that moment. Without one, history starts later: the first row after ``at``
    stands in, and its end time is returned with it.
    """
    for row in reversed(_rows(hass, statistic_id, at - _LOOKBACK, at)):
        if row.get("sum") is not None:
            return row["sum"], None
    for row in _rows(hass, statistic_id, at, None):
        if row.get("sum") is not None:
            return row["sum"], dt_util.utc_from_timestamp(row["end"])
    return None, None


def _latest(
    hass: HomeAssistant, statistic_id: str, since: datetime
) -> tuple[float, float, datetime] | None:
    """Return the sum, reading and end of the newest hourly row since ``since``."""
    for row in reversed(_rows(hass, statistic_id, since, None)):
        total, reading = row.get("sum"), row.get("state")
        if total is not None and reading is not None:
            return total, reading, dt_util.utc_from_timestamp(row["end"])
    return None


class BillingCycle:
    """
    Track the energy used in the current and the previous billing cycle.

    History comes from the recorder's hourly statistics of the energy sensor,
    whose sum carries on across meter resets and wraps; so the cycles survive
    restarts and reach back as far as that history does. Between statistics,
    each energy poll adds the step from the reading before it.
    """

    def __init__(
        self,
        hass: HomeAssistant,
        day: int,
        statistic_id: Callable[[], str | None],
        reading: Callable[[], float | None],
        max_power: float,
    ) -> None:
        """Initialize the tracker; ``reading`` returns the meter's live reading."""
        self.hass = hass
        self.day = day
        self._statistic_id = statistic_id
        self._reading = reading
        self._max_power = max_power
        self.previous_start, self.start, self.next_start = cycle_starts(
            dt_util.now(), day
        )
        self.current: float | None = None
        self.last: float | None = None
        self.start_partial = False
        self.previous_partial = False
        # The reading the last step was taken from, and when.
        self._seen: tuple[float, datetime] | None = None
        self._ready = False
        self._listeners: list[Callable[[], None]] = []
        self._unsubs: list[CALLBACK_TYPE] = []
        self._unsub_boundary: CALLBACK_TYPE | None = None

    @callback
    def async_add_listener(self, update: Callable[[], None]) -> CALLBACK_TYPE:
        """Call ``update`` whenever the cycles change."""
        self._listeners.append(update)

        @callback
        def remove() -> None:
            self._listeners.remove(update)

        return remove

    @callback
    def _notify(self) -> None:
        for update in list(self._listeners):
            update()

    async def async_start(self, coordinator: SelecCoordinator) -> None:
        """Read the cycles from history, then follow each energy poll."""
        self._unsubs.append(coordinator.async_add_listener(self._async_on_poll))
        self._schedule(self.next_start)
        await self.async_refresh()

    @callback
    def async_stop(self) -> None:
        """Stop following polls and cycle boundaries."""
        for unsub in self._unsubs:
            unsub()
        self._unsubs.clear()
        if self._unsub_boundary is not None:
            self._unsub_boundary()
            self._unsub_boundary = None

    @callback
    def _schedule(self, at: datetime) -> None:
        if self._unsub_boundary is not None:
            self._unsub_boundary()
        self._unsub_boundary = async_track_point_in_time(
            self.hass, self._async_boundary, at
        )

    async def async_refresh(self) -> None:
        """Work out both cycles from the recorder's statistics."""
        statistic_id = self._statistic_id()
        if statistic_id is not None and "recorder" in self.hass.config.components:
            await self._async_from_history(statistic_id)
        self._ready = True
        self._async_on_poll()

    async def _async_from_history(self, statistic_id: str) -> None:
        instance = get_instance(self.hass)
        start, start_later = await instance.async_add_executor_job(
            _sum_at, self.hass, statistic_id, self.start
        )
        previous, previous_later = await instance.async_add_executor_job(
            _sum_at, self.hass, statistic_id, self.previous_start
        )
        latest = await instance.async_add_executor_job(
            _latest, self.hass, statistic_id, self.start - _LOOKBACK
        )
        # A previous cycle whose history starts after it ended is no cycle yet.
        if (
            start is not None
            and previous is not None
            and (previous_later is None or previous_later <= self.start)
        ):
            self.last = round(start - previous, 2)
            self.previous_partial = previous_later is not None
        if start is not None and latest is not None:
            latest_sum, latest_reading, latest_end = latest
            self.current = latest_sum - start
            self.start_partial = start_later is not None
            # Polls from here on step from the reading that row ended on.
            self._seen = (latest_reading, latest_end)
        _LOGGER.debug(
            "%s: cycle from %s at %s, last cycle %s",
            statistic_id,
            self.start,
            self.current,
            self.last,
        )

    @callback
    def _async_on_poll(self) -> None:
        """Add the energy since the last reading to the current cycle."""
        if not self._ready:
            return
        reading = self._reading()
        if reading is None:
            return
        now = dt_util.utcnow()
        if self.current is None:
            # No history: count from the first reading seen.
            self.current, self.start_partial = 0.0, True
        elif self._seen is not None:
            seen, at = self._seen
            hours = (now - at).total_seconds() / 3600
            self.current += energy_step(seen, reading, hours, self._max_power)
        self._seen = (reading, now)
        self._notify()

    async def _async_boundary(self, now: datetime) -> None:
        """Close the current cycle and open the next."""
        self._unsub_boundary = None
        self.previous_start, self.start, self.next_start = cycle_starts(
            now + timedelta(seconds=1), self.day
        )
        if self.current is not None:
            self.last = round(self.current, 2)
            self.previous_partial = self.start_partial
            self.current, self.start_partial = 0.0, False
        else:
            self.last = None
        self._schedule(self.next_start)
        self._notify()

    def current_cycle(self) -> float | None:
        """Energy used since the current cycle started."""
        return None if self.current is None else round(self.current, 2)

    def last_cycle(self) -> float | None:
        """Energy used in the previous cycle."""
        return self.last
