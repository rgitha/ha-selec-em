# SPDX-FileCopyrightText: 2026 rgitha
# SPDX-License-Identifier: LGPL-3.0-or-later
"""The Selec EM2M-1P-C-100A single-phase energy meter."""

from __future__ import annotations

from typing import TYPE_CHECKING, ClassVar

from modbus_connection.model import Component, integer, read_optional

from .fields import measurement, with_word_order
from .model import SelecMeter, backlight_seconds

if TYPE_CHECKING:
    from modbus_connection import ModbusUnit

__all__ = ["EM2M", "Em2mEnergy", "Em2mLive", "Em2mSettings"]


class Em2mLive(Component):
    """Power, voltage, current, power factor and frequency."""

    register_space = "input"

    active_power = measurement(0x0E, 3, "kW")
    reactive_power = measurement(0x10, 3, "kvar")
    apparent_power = measurement(0x12, 3, "kVA")
    voltage = measurement(0x14, 2, "V")
    current = measurement(0x16, 3, "A")
    power_factor = measurement(0x18, 3, None)
    frequency = measurement(0x1A, 2, "Hz")


class Em2mEnergy(Component):
    """Energy counters and maximum demand."""

    register_space = "input"

    active_energy_total = measurement(0x00, 2, "kWh")
    import_active_energy = measurement(0x02, 2, "kWh")
    export_active_energy = measurement(0x04, 2, "kWh")
    reactive_energy_total = measurement(0x06, 2, "kvarh")
    import_reactive_energy = measurement(0x08, 2, "kvarh")
    export_reactive_energy = measurement(0x0A, 2, "kvarh")
    apparent_energy = measurement(0x0C, 2, "kVAh")
    max_demand_active_power = measurement(0x1C, 3, "kW")
    max_demand_reactive_power = measurement(0x1E, 3, "kvar")
    max_demand_apparent_power = measurement(0x20, 3, "kVA")


class Em2mSettings(Component):
    """The backlight timeout (40013).

    The meter keeps its line settings (40010-40012) just before it. They are
    not read here: they are set on the front panel, together with the bus.
    """

    register_space = "holding"

    backlight_off = integer(13, signed=False, unit="s", writable=backlight_seconds)
    """Seconds after a key press until the backlight goes off; 0 keeps it on."""


# The sheet gives the EM2M floats as "Float (Swapped)": low word first (CDAB).
_Em2mLiveCdab = with_word_order(Em2mLive, "little")
_Em2mEnergyCdab = with_word_order(Em2mEnergy, "little")


class EM2M(SelecMeter):
    """A Selec EM2M-1P-C-100A meter. Its floats are always word-swapped (CDAB)."""

    model: ClassVar[str] = "EM2M-1P-C-100A"
    # 276 V at Imax 100 A.
    max_power: ClassVar[float] = 27.6
    # An EM2M misses a request that comes within about 30 ms of its own reply,
    # and the next request to any meter is less reliable until about 200 ms
    # after it: measured on a shared line with an EM4M and three EM2Ms.
    message_spacing: ClassVar[float] = 0.2

    live: Em2mLive
    energy: Em2mEnergy
    settings: Em2mSettings | None

    def __init__(self, unit: ModbusUnit) -> None:
        super().__init__(unit)
        self.live = _Em2mLiveCdab(unit)
        self.energy = _Em2mEnergyCdab(unit)
        self.settings = Em2mSettings(unit)

    async def _async_setup(self) -> None:
        """Find out whether the meter serves its settings block."""
        self.settings = await read_optional(Em2mSettings(self.modbus_unit))

    @property
    def frequency(self) -> float | None:
        """Mains frequency in Hz."""
        return self.live.frequency
