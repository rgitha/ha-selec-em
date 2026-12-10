# SPDX-FileCopyrightText: 2026 rgitha
# SPDX-License-Identifier: LGPL-3.0-or-later
"""Field helpers shared by the Selec meter models."""

from __future__ import annotations

import copy
from typing import Any

from modbus_connection import WordOrder
from modbus_connection.model import Component, FloatField

__all__ = ["RoundedFloatField", "measurement", "with_word_order"]


class RoundedFloatField(FloatField):
    """An IEEE-754 float over two registers, rounded to the meter's resolution.

    The meters keep values as float32, so a raw decode carries digits the
    meter never measured, such as ``230.10000610351562``. Rounding keeps a
    reading to the precision the meter displays.
    """

    def __init__(
        self,
        address: int,
        *,
        decimals: int,
        word_order: WordOrder = "big",
        unit: str | None = None,
    ) -> None:
        super().__init__(address, count=2, word_order=word_order, unit=unit)
        self.decimals = decimals

    def decode(self, words: list[int], scale_exponent: int | None = None) -> Any:
        """Decode the float and round it; ``None`` for a NaN reading."""
        value = super().decode(words, scale_exponent)
        if value is None:
            return None
        return round(float(value), self.decimals)


def measurement(address: int, decimals: int, unit: str | None) -> RoundedFloatField:
    """Declare a read-only float32 measurement in big-endian (ABCD) word order."""
    return RoundedFloatField(address, decimals=decimals, unit=unit)


def with_word_order[C: Component](component: type[C], word_order: WordOrder) -> type[C]:
    """Return ``component`` with every float field read in ``word_order``.

    The meters store floats either most-significant word first (ABCD) or least
    significant word first (CDAB). The order is a meter setting, so it is only
    known once the meter has been read. A component is declared once in ABCD,
    and this builds the CDAB variant from it.
    """
    namespace: dict[str, Any] = {"__module__": component.__module__}
    changed = False
    for name, field in component.declared_fields.items():
        if isinstance(field, FloatField) and field.word_order != word_order:
            clone = copy.copy(field)
            clone.word_order = word_order
            namespace[name] = clone
            changed = True
    if not changed:
        return component
    suffix = "Cdab" if word_order == "little" else "Abcd"
    return type(f"{component.__name__}{suffix}", (component,), namespace)
