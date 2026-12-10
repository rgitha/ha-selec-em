# SPDX-FileCopyrightText: 2026 rgitha
# SPDX-License-Identifier: LGPL-3.0-or-later
"""The Selec EM4M-3P-C-100A three-phase, dual-source energy meter."""

from __future__ import annotations

from enum import IntEnum
from typing import TYPE_CHECKING, ClassVar

from modbus_connection import WordOrder
from modbus_connection.model import (
    Component,
    bit,
    enum,
    integer,
    read_optional,
    uint32,
)

from .fields import measurement, with_word_order
from .model import SelecMeter, backlight_seconds, choice

if TYPE_CHECKING:
    from modbus_connection import ModbusUnit

__all__ = [
    "EM4M",
    "Em4mEndianness",
    "Em4mEnergy",
    "Em4mIdentity",
    "Em4mInputTerminals",
    "Em4mLive",
    "Em4mSettings",
    "Em4mTerminals",
    "Em4mWiring",
]


class Em4mWiring(IntEnum):
    """The network the meter is wired to (holding register 40004)."""

    THREE_PHASE_FOUR_WIRE = 0
    THREE_PHASE_THREE_WIRE = 1
    SINGLE_PHASE_L1 = 2
    SINGLE_PHASE_L2 = 3
    SINGLE_PHASE_L3 = 4


class Em4mInputTerminals(IntEnum):
    """Which terminals the supply comes in on (holding register 40046)."""

    BOTTOM = 0
    TOP = 1


class Em4mLive(Component):
    """Voltage, current, power, power factor, frequency and DG state."""

    register_space = "input"

    voltage_l1_n = measurement(0x00, 2, "V")
    voltage_l2_n = measurement(0x02, 2, "V")
    voltage_l3_n = measurement(0x04, 2, "V")
    voltage_ln_average = measurement(0x06, 2, "V")
    voltage_l1_l2 = measurement(0x08, 2, "V")
    voltage_l2_l3 = measurement(0x0A, 2, "V")
    voltage_l3_l1 = measurement(0x0C, 2, "V")
    voltage_ll_average = measurement(0x0E, 2, "V")
    current_l1 = measurement(0x10, 3, "A")
    current_l2 = measurement(0x12, 3, "A")
    current_l3 = measurement(0x14, 3, "A")
    current_average = measurement(0x16, 3, "A")
    active_power_l1 = measurement(0x18, 3, "kW")
    active_power_l2 = measurement(0x1A, 3, "kW")
    active_power_l3 = measurement(0x1C, 3, "kW")
    reactive_power_l1 = measurement(0x1E, 3, "kvar")
    reactive_power_l2 = measurement(0x20, 3, "kvar")
    reactive_power_l3 = measurement(0x22, 3, "kvar")
    apparent_power_l1 = measurement(0x24, 3, "kVA")
    apparent_power_l2 = measurement(0x26, 3, "kVA")
    apparent_power_l3 = measurement(0x28, 3, "kVA")
    active_power_total = measurement(0x2A, 3, "kW")
    reactive_power_total = measurement(0x2C, 3, "kvar")
    apparent_power_total = measurement(0x2E, 3, "kVA")
    power_factor_l1 = measurement(0x30, 3, None)
    power_factor_l2 = measurement(0x32, 3, None)
    power_factor_l3 = measurement(0x34, 3, None)
    power_factor_average = measurement(0x36, 3, None)
    frequency = measurement(0x38, 2, "Hz")

    dg_running = bit(0x2C6, 0)
    """Whether the DG sensing input is active (30710: 1 pass, 0 fail)."""


class Em4mEnergy(Component):
    """Mains and DG energy, per-phase energy and maximum demand.

    The sheet labels 30058, 30060 and 30062 all "Total Net kVAh (MAINS)". They
    are the mains kWh, kVArh and kVAh, in the order the DG set repeats below.
    """

    register_space = "input"

    mains_active_energy = measurement(0x3A, 2, "kWh")
    mains_reactive_energy = measurement(0x3C, 2, "kvarh")
    mains_apparent_energy = measurement(0x3E, 2, "kVAh")
    dg_active_energy = measurement(0x40, 2, "kWh")
    dg_reactive_energy = measurement(0x42, 2, "kvarh")
    dg_apparent_energy = measurement(0x44, 2, "kVAh")
    max_demand_active_power = measurement(0x46, 3, "kW")
    max_demand_reactive_power = measurement(0x48, 3, "kvar")
    max_demand_apparent_power = measurement(0x4A, 3, "kVA")
    import_active_energy_l1 = measurement(0x4C, 2, "kWh")
    import_active_energy_l2 = measurement(0x4E, 2, "kWh")
    import_active_energy_l3 = measurement(0x50, 2, "kWh")
    export_active_energy_l1 = measurement(0x52, 2, "kWh")
    export_active_energy_l2 = measurement(0x54, 2, "kWh")
    export_active_energy_l3 = measurement(0x56, 2, "kWh")
    import_active_energy_total = measurement(0x58, 2, "kWh")
    export_active_energy_total = measurement(0x5A, 2, "kWh")
    import_reactive_energy_l1 = measurement(0x5C, 2, "kvarh")
    import_reactive_energy_l2 = measurement(0x5E, 2, "kvarh")
    import_reactive_energy_l3 = measurement(0x60, 2, "kvarh")
    export_reactive_energy_l1 = measurement(0x62, 2, "kvarh")
    export_reactive_energy_l2 = measurement(0x64, 2, "kvarh")
    export_reactive_energy_l3 = measurement(0x66, 2, "kvarh")
    import_reactive_energy_total = measurement(0x68, 2, "kvarh")
    export_reactive_energy_total = measurement(0x6A, 2, "kvarh")
    apparent_energy_l1 = measurement(0x6C, 2, "kVAh")
    apparent_energy_l2 = measurement(0x6E, 2, "kVAh")
    apparent_energy_l3 = measurement(0x70, 2, "kVAh")


class Em4mIdentity(Component):
    """The serial number (30684), which the sheet gives as hex."""

    register_space = "input"

    serial_raw = uint32(0x2AC)


class Em4mSettings(Component):
    """The wiring (40004), dual source (40011) and backlight timeout (40015).

    The meter keeps its line settings (40012-40014) in between. They are not
    read here: they are set on the front panel, together with the bus.
    """

    register_space = "holding"

    wiring = enum(4, Em4mWiring, writable=Em4mWiring)
    dual_source = integer(11, signed=False, writable=choice(0, 1))
    """1 if the meter tells mains from DG by its DG sensing input."""
    backlight_off = integer(15, signed=False, unit="s", writable=backlight_seconds)
    """Seconds after a key press until the backlight goes off; 0 keeps it on."""


class Em4mTerminals(Component):
    """Which terminals the supply comes in on (40046).

    A component of its own, away from the other settings, so a firmware
    without it still reads them.
    """

    register_space = "holding"

    input_terminals = enum(46, Em4mInputTerminals, writable=Em4mInputTerminals)


class Em4mEndianness(Component):
    """The float word order the meter is set to (40070).

    A separate component, so a firmware without it still reads the settings.
    """

    register_space = "holding"

    word_order_code = integer(70, signed=False)
    """0 is mid-little-endian (CDAB), 1 is big-endian (ABCD)."""


_WORD_ORDERS: dict[int, WordOrder] = {0: "little", 1: "big"}


class EM4M(SelecMeter):
    """A Selec EM4M-3P-C-100A meter.

    Setup reads the meter's float word order (40070) and serial number, and
    finds out which settings blocks the meter serves. A meter that refuses the
    word order register is read big-endian, the factory order.
    """

    model: ClassVar[str] = "EM4M-3P-C-100A"
    energy_components: ClassVar[tuple[str, ...]] = ("energy", "settings", "terminals")
    # Three phases of 285 V (L-N) at Imax 100 A.
    max_power: ClassVar[float] = 85.5

    live: Em4mLive
    energy: Em4mEnergy
    settings: Em4mSettings | None
    terminals: Em4mTerminals | None

    def __init__(
        self, unit: ModbusUnit, *, word_order: WordOrder | None = None
    ) -> None:
        """Initialize the meter; pass ``word_order`` to skip reading it."""
        super().__init__(unit)
        self._forced_word_order = word_order
        self.word_order: WordOrder = word_order or "big"
        self.settings = Em4mSettings(unit)
        self.terminals = Em4mTerminals(unit)
        self.serial_number: str | None = None
        self._build(self.word_order)

    def _build(self, word_order: WordOrder) -> None:
        """Build the float components for the meter's word order."""
        self.live = with_word_order(Em4mLive, word_order)(self.modbus_unit)
        self.energy = with_word_order(Em4mEnergy, word_order)(self.modbus_unit)

    async def _async_setup(self) -> None:
        self.settings = await read_optional(Em4mSettings(self.modbus_unit))
        self.terminals = await read_optional(Em4mTerminals(self.modbus_unit))
        if self._forced_word_order is None:
            endianness = await read_optional(Em4mEndianness(self.modbus_unit))
            code = None if endianness is None else endianness.word_order_code
            self.word_order = (
                _WORD_ORDERS.get(code, "big") if code is not None else "big"
            )
            self._build(self.word_order)
        identity = await read_optional(Em4mIdentity(self.modbus_unit))
        if identity is not None and identity.serial_raw:
            self.serial_number = f"{identity.serial_raw:08X}"

    @property
    def frequency(self) -> float | None:
        """Mains frequency in Hz."""
        return self.live.frequency

    @property
    def wiring(self) -> Em4mWiring | None:
        """The wiring the meter is set to, from the last read of its settings."""
        return None if self.settings is None else self.settings.wiring

    @property
    def dual_source(self) -> bool | None:
        """Whether the meter tells mains from DG, from its last settings read."""
        if self.settings is None or self.settings.dual_source is None:
            return None
        return bool(self.settings.dual_source)

    @property
    def dg_running(self) -> bool | None:
        """Whether the DG sensing input reports the DG supplying the load."""
        return self.live.dg_running

    @property
    def grid_power(self) -> float | None:
        """Total active power while on mains, 0 while the DG runs, in kW."""
        return self._power_for(dg=False)

    @property
    def dg_power(self) -> float | None:
        """Total active power while the DG runs, 0 while on mains, in kW."""
        return self._power_for(dg=True)

    def _power_for(self, *, dg: bool) -> float | None:
        total = self.live.active_power_total
        running = self.live.dg_running
        if total is None or running is None:
            return None
        return total if running is dg else 0.0
