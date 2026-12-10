"""Constants for the Selec integration."""

from typing import Final

DOMAIN: Final = "selec_em"
MANUFACTURER: Final = "Selec"

CONF_MODEL: Final = "model"
CONF_UNIT_ID: Final = "unit_id"
CONF_BAUDRATE: Final = "baudrate"
CONF_PARITY: Final = "parity"
CONF_STOPBITS: Final = "stopbits"
CONF_BUS: Final = "bus"
CONF_POLLING: Final = "polling"
CONF_LIVE_INTERVAL: Final = "live_interval"
CONF_ENERGY_INTERVAL: Final = "energy_interval"
CONF_BILLING: Final = "billing"
CONF_READING_DAY: Final = "reading_day"

TYPE_SERIAL: Final = "serial"
TYPE_RTU_OVER_TCP: Final = "rtu_over_tcp"
TYPE_TCP: Final = "tcp"
CONNECTION_TYPES: Final = (TYPE_SERIAL, TYPE_RTU_OVER_TCP, TYPE_TCP)

NEW_BUS: Final = "new"

MODEL_EM4M: Final = "em4m"
MODEL_EM2M: Final = "em2m"

DEFAULT_UNIT_ID: Final = 1
DEFAULT_BAUDRATE: Final = 9600
DEFAULT_PARITY: Final = "N"
DEFAULT_STOPBITS: Final = 1
DEFAULT_TCP_PORT: Final = 502
DEFAULT_GATEWAY_PORT: Final = 8899

# The line settings the meters support.
BAUDRATES: Final = (2400, 4800, 9600, 19200, 38400)
# The EM2M takes only these two; a serial bus it is on is held to them.
EM2M_BAUDRATES: Final = (9600, 19200)
PARITIES: Final = ("N", "E", "O")
STOPBITS: Final = (1, 2)

# Poll intervals in seconds. These are user options on purpose, against Home
# Assistant's appropriate-polling rule: the right interval depends on how a
# bus is shared and how much history a user wants to keep. A core submission
# would fix them at the defaults and drop the options flow.
LIVE_INTERVALS: Final = (2, 5, 10, 15, 30, 60)
ENERGY_INTERVALS: Final = (60, 120, 300, 900, 3600)
DEFAULT_LIVE_INTERVAL: Final = 10
DEFAULT_ENERGY_INTERVAL: Final = 60

GROUP_LIVE: Final = "live"
GROUP_ENERGY: Final = "energy"

# Meter reading day: 0 is off, otherwise the day of the month a billing cycle
# starts. Days past the end of a short month fall on its last day.
READING_DAY_OFF: Final = 0
READING_DAYS: Final = tuple(range(1, 32))

# The energy counter billing cycles are measured on: mains only, never DG.
BILLING_KEYS: Final = {
    MODEL_EM4M: "mains_active_energy",
    MODEL_EM2M: "active_energy_total",
}
