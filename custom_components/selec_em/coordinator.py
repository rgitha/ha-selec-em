"""Data update coordinators for Selec meters."""

from __future__ import annotations

import asyncio
import logging
from dataclasses import dataclass
from datetime import timedelta
from typing import TYPE_CHECKING, override

from homeassistant.helpers.update_coordinator import (
    DataUpdateCoordinator,
    UpdateFailed,
)
from modbus_connection import ModbusConnectionError, ModbusError, ModbusTimeoutError
from modbus_connection.model import UpdateReport

from .bus_log import BUS_LOG
from .const import DOMAIN

if TYPE_CHECKING:
    from collections.abc import Awaitable, Callable

    from homeassistant.config_entries import ConfigEntry
    from homeassistant.core import HomeAssistant

    from .billing import BillingCycle
    from .selec_em_modbus import SelecMeter

_LOGGER = logging.getLogger(__name__)


class SelecCoordinator(DataUpdateCoordinator[UpdateReport]):
    """Poll one group of a meter (live or energy) on its own interval."""

    config_entry: SelecConfigEntry

    def __init__(  # noqa: PLR0913
        self,
        hass: HomeAssistant,
        entry: SelecConfigEntry,
        meter: SelecMeter,
        group: str,
        poll: Callable[[], Awaitable[UpdateReport]],
        interval: int,
    ) -> None:
        """Initialize the coordinator."""
        super().__init__(
            hass,
            _LOGGER,
            config_entry=entry,
            name=f"{entry.title} {group}",
            update_interval=timedelta(seconds=interval),
        )
        self.meter = meter
        self.group = group
        self._poll = poll
        self._failing: set[str] = set()
        # For the read sequence action: polling can be paused, and idle is
        # clear while a poll is under way.
        self._paused_interval: timedelta | None = None
        self.idle = asyncio.Event()
        self.idle.set()

    def pause(self) -> None:
        """Stop polling until resume()."""
        if self.update_interval is not None:
            self._paused_interval = self.update_interval
            self.update_interval = None
            self._unschedule_refresh()

    def resume(self) -> None:
        """Poll again on the interval paused."""
        if self._paused_interval is not None:
            self.update_interval = self._paused_interval
            self._paused_interval = None
            self._schedule_refresh()

    @override
    async def _async_update_data(self) -> UpdateReport:
        if self._paused_interval is not None:
            raise UpdateFailed(
                translation_domain=DOMAIN,
                translation_key="modbus_error",
                translation_placeholders={"error": "paused for a read sequence"},
            )
        self.idle.clear()
        try:
            return await self._async_poll_once()
        finally:
            self.idle.set()

    async def _async_poll_once(self) -> UpdateReport:
        BUS_LOG.sync()
        try:
            report = await self._poll()
        except (ModbusConnectionError, ModbusTimeoutError) as err:
            # Log the request that went unanswered before the failure itself.
            BUS_LOG.flush_older(1.0)
            raise UpdateFailed(
                translation_domain=DOMAIN,
                translation_key="meter_unreachable",
                translation_placeholders={"error": str(err)},
            ) from err
        except ModbusError as err:
            BUS_LOG.flush_older(1.0)
            raise UpdateFailed(
                translation_domain=DOMAIN,
                translation_key="modbus_error",
                translation_placeholders={"error": str(err)},
            ) from err
        if report.failed:
            BUS_LOG.flush_older(1.0)
        if not report.updated:
            raise UpdateFailed(
                translation_domain=DOMAIN,
                translation_key="nothing_answered",
                translation_placeholders={
                    "error": "; ".join(str(err) for err in report.failed.values())
                },
            )
        self._log_component_changes(report)
        return report

    def _log_component_changes(self, report: UpdateReport) -> None:
        """Log a component's first failure and its recovery, once each."""
        for name, cause in report.failed.items():
            if name not in self._failing:
                self._failing.add(name)
                _LOGGER.warning(
                    "%s: %s failed to refresh, its entities are unavailable: %s",
                    self.name,
                    name,
                    cause,
                )
        for name in report.updated & self._failing:
            self._failing.discard(name)
            _LOGGER.info("%s: %s is available again", self.name, name)


@dataclass
class SelecRuntimeData:
    """What a loaded entry holds."""

    meter: SelecMeter
    live: SelecCoordinator
    energy: SelecCoordinator
    # Set when a meter reading day is: tracks the current and last cycle.
    billing: BillingCycle | None = None


type SelecConfigEntry = ConfigEntry[SelecRuntimeData]
