# SPDX-FileCopyrightText: 2026 rgitha
# SPDX-License-Identifier: LGPL-3.0-or-later
"""Read Selec energy meters over Modbus, as typed Python objects."""

from .em2m import EM2M, Em2mEnergy, Em2mLive, Em2mSettings
from .em4m import (
    EM4M,
    Em4mEndianness,
    Em4mEnergy,
    Em4mIdentity,
    Em4mInputTerminals,
    Em4mLive,
    Em4mSettings,
    Em4mTerminals,
    Em4mWiring,
)
from .fields import RoundedFloatField, measurement, with_word_order
from .model import (
    LIVE_COMPONENTS,
    MESSAGE_SPACING,
    REPLY_TIMEOUT,
    SelecMeter,
    SelecValidationError,
    SelecWriteError,
)

MODELS: dict[str, type[SelecMeter]] = {"em4m": EM4M, "em2m": EM2M}
"""Each supported model, keyed by a short name."""

__all__ = [
    "EM2M",
    "EM4M",
    "LIVE_COMPONENTS",
    "MESSAGE_SPACING",
    "REPLY_TIMEOUT",
    "MODELS",
    "Em2mEnergy",
    "Em2mLive",
    "Em2mSettings",
    "Em4mEndianness",
    "Em4mEnergy",
    "Em4mIdentity",
    "Em4mInputTerminals",
    "Em4mLive",
    "Em4mSettings",
    "Em4mTerminals",
    "Em4mWiring",
    "RoundedFloatField",
    "SelecMeter",
    "SelecValidationError",
    "SelecWriteError",
    "measurement",
    "with_word_order",
]
