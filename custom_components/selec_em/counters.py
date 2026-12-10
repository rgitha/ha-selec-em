"""Energy counters that can fall: by export, by a reset, or by a wrap."""

from __future__ import annotations

# Below this a fall is jitter or rounding, never a reset.
_SLACK = 1.0
# The most a counter shows before it wraps to 0.
COUNTER_TOP = 99999.99


def _reach(hours: float, max_power: float) -> float:
    """Return the most a counter can move in ``hours``, plus slack for jitter."""
    return max_power * max(hours, 0.0) + _SLACK


def is_reset(previous: float, current: float, hours: float, max_power: float) -> bool:
    """
    Whether a counter fell further than the meter can measure in ``hours``.

    A net counter falls during export, but no faster than the meter's maximum
    power allows. A larger fall is a reset from the meter's menu or over Modbus,
    or a wrap past 99999.99; either way the counter starts again from 0.
    """
    return previous - current > _reach(hours, max_power)


def is_wrap(previous: float, current: float, hours: float, max_power: float) -> bool:
    """Whether a reset is more likely a wrap past COUNTER_TOP than a reset to 0."""
    reach = _reach(hours, max_power)
    return previous >= COUNTER_TOP - reach and current <= reach


def energy_step(
    previous: float, current: float, hours: float, max_power: float
) -> float:
    """Energy between two readings, counting from 0 after a reset or wrap."""
    if is_reset(previous, current, hours, max_power):
        return current
    return current - previous
