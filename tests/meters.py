"""Register images of the two meter models, for the mock Modbus backend."""

from __future__ import annotations

from typing import TYPE_CHECKING

from modbus_connection.encode import encode_float32

if TYPE_CHECKING:
    from collections.abc import Mapping

    from modbus_connection import WordOrder
    from modbus_connection.mock import MockModbusUnit

EM4M_UNIT = 10
EM2M_UNIT = 11

EM4M_LIVE: dict[int, float] = {
    0x00: 231.2,
    0x02: 229.8,
    0x04: 232.5,
    0x06: 231.17,
    0x08: 399.9,
    0x0A: 400.6,
    0x0C: 401.8,
    0x0E: 400.77,
    0x10: 12.345,
    0x12: 8.21,
    0x14: 10.5,
    0x16: 10.352,
    0x18: 2.731,
    0x1A: 1.802,
    0x1C: 2.344,
    0x2A: 6.877,
    0x2C: 1.215,
    0x2E: 7.182,
    0x36: 0.957,
    0x38: 50.02,
}

EM4M_ENERGY: dict[int, float] = {
    0x3A: 1234.12,
    0x3C: 210.5,
    0x3E: 1290.33,
    0x40: 56.78,
    0x42: 9.1,
    0x44: 60.02,
    0x46: 9.876,
    0x48: 2.1,
    0x4A: 10.2,
    0x58: 1290.9,
}

EM2M_LIVE: dict[int, float] = {
    0x0E: 1.234,
    0x10: 0.21,
    0x12: 1.252,
    0x14: 229.7,
    0x16: 5.45,
    0x18: 0.986,
    0x1A: 49.98,
}

EM2M_ENERGY: dict[int, float] = {
    0x00: 3456.78,
    0x02: 3456.78,
    0x06: 400.1,
    0x0C: 3501.2,
    0x1C: 2.345,
}


def floats(values: Mapping[int, float], word_order: WordOrder) -> dict[int, list[int]]:
    """Encode each float into its two registers in ``word_order``."""
    return {
        address: encode_float32(value, word_order=word_order)
        for address, value in values.items()
    }


def seed_em4m(
    unit: MockModbusUnit, *, dg_running: bool = False, dual_source: bool = True
) -> None:
    """Load a big-endian EM4M's registers onto ``unit``."""
    unit.input.update(floats(EM4M_LIVE, "big"))
    unit.input.update(floats(EM4M_ENERGY, "big"))
    unit.input[0x2AC] = [0x00A1, 0xB2C3]
    unit.input[0x2C6] = int(dg_running)
    unit.holding[4] = 0
    unit.holding[11] = int(dual_source)
    unit.holding[15] = 60
    unit.holding[46] = 0
    unit.holding[70] = 1


def seed_em2m(unit: MockModbusUnit) -> None:
    """Load an EM2M's registers onto ``unit``; its floats are word-swapped."""
    unit.input.update(floats(EM2M_LIVE, "little"))
    unit.input.update(floats(EM2M_ENERGY, "little"))
    unit.holding[13] = 30
