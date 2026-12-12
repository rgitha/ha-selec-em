# SPDX-FileCopyrightText: 2026 rgitha
# SPDX-License-Identifier: LGPL-3.0-or-later
"""The base class both Selec meter models share."""

from __future__ import annotations

from typing import Any, ClassVar

from modbus_connection import ModbusUnit
from modbus_connection.model import Component, Device, UpdateReport

__all__ = [
    "LIVE_COMPONENTS",
    "MESSAGE_SPACING",
    "REPLY_TIMEOUT",
    "SelecMeter",
    "SelecValidationError",
    "SelecWriteError",
    "backlight_seconds",
    "choice",
]

LIVE_COMPONENTS = ("live",)
"""The components one live poll reads."""

# The quiet time the EM4M needs on the line around each of its requests. It
# takes a request straight after its own reply; 100 ms is a margin.
MESSAGE_SPACING = 0.1

# How long to wait for a reply. The meters answer within about 0.3 s, and a
# request that goes unanswered holds the whole line until this runs out.
REPLY_TIMEOUT = 2.0

# Mains frequency bounds a plausible reading must fall inside.
_MIN_FREQUENCY = 40.0
_MAX_FREQUENCY = 70.0


# The longest backlight timeout the meters accept, in seconds; 0 keeps it on.
_MAX_BACKLIGHT_SECONDS = 7200


class SelecValidationError(Exception):
    """The unit answered, but not like the chosen meter model."""


class SelecWriteError(Exception):
    """The meter took a setting write but reads back another value."""


def choice(*allowed: int) -> Any:
    """Build a write validator that accepts only ``allowed`` values."""

    def validate(value: Any) -> int:
        number = int(value)
        if number not in allowed:
            raise ValueError(f"{value!r} is not one of {allowed}")
        return number

    return validate


def backlight_seconds(value: Any) -> int:
    """Vet a backlight timeout: 0 to 7200 seconds."""
    seconds = int(value)
    if not 0 <= seconds <= _MAX_BACKLIGHT_SECONDS:
        raise ValueError(f"{value!r} is outside 0-{_MAX_BACKLIGHT_SECONDS} s")
    return seconds


class SelecMeter(Device):
    """A Selec energy meter, polled in a live and an energy group.

    The live group holds what changes from second to second (voltage, current,
    power, power factor, frequency). The energy group holds the cumulative
    counters and maximum demand. The caller polls each on its own schedule.
    """

    model: ClassVar[str] = ""
    """The model name, as printed on the meter."""

    energy_components: ClassVar[tuple[str, ...]] = ("energy", "settings")
    """The components one energy poll reads: the counters and the settings.

    A settings component the meter refuses at setup is ``None`` and skipped.
    """

    max_power: ClassVar[float] = 0.0
    """The most power the meter can measure, in kW: rated voltage times Imax.

    An energy counter cannot move further than this allows between two reads,
    so a larger fall marks a reset or a wrap past 99999.99.
    """

    live: Component
    energy: Component
    settings: Component | None

    message_spacing: ClassVar[float] = MESSAGE_SPACING
    """The quiet time on the line before and after the meter's requests, in s."""

    def __init__(self, unit: ModbusUnit) -> None:
        """Initialize the meter: its line gap and its reply timeout."""
        super().__init__(unit)
        unit.set_message_spacing(self.message_spacing)
        unit.require_timeout(REPLY_TIMEOUT)

    @property
    def frequency(self) -> float | None:
        """Mains frequency in Hz, from the last live poll."""
        raise NotImplementedError

    async def async_update_live(self) -> UpdateReport:
        """Read the live group."""
        return await self.async_poll(LIVE_COMPONENTS)

    async def async_update_energy(self) -> UpdateReport:
        """Read the energy group: the energy counters and maximum demand."""
        return await self.async_poll(self.energy_components)

    async def async_write_setting(self, component: str, field: str, value: Any) -> None:
        """Write one setting, then read its component back to confirm it.

        Raises ``ValueError`` for a value the setting does not take,
        ``ModbusError`` if the meter refuses the write or the read, and
        ``SelecWriteError`` if the meter reads back another value.
        """
        target: Component | None = getattr(self, component)
        if target is None:
            raise AttributeError(f"{self.model} does not serve {component}")
        await target.write(field, value)
        await target.async_update()
        read_back = getattr(target, field)
        if read_back is None or int(read_back) != int(value):
            raise SelecWriteError(
                f"{self.model}: wrote {field} = {int(value)}, meter reads {read_back}"
            )

    async def async_validate(self) -> None:
        """Read the live group once and check it looks like this model.

        Raises ``SelecValidationError`` if the frequency is outside 40-70 Hz,
        which points at the wrong model or the wrong unit id. Raises
        ``ModbusError`` if the unit does not answer.
        """
        await self.async_ensure_setup()
        await self.live.async_update()
        frequency = self.frequency
        if frequency is None or not _MIN_FREQUENCY <= frequency <= _MAX_FREQUENCY:
            raise SelecValidationError(
                f"{self.model}: frequency reads {frequency}, expected"
                f" {_MIN_FREQUENCY:g}-{_MAX_FREQUENCY:g} Hz"
            )
