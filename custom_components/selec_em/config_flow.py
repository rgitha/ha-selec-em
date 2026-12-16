"""Config flow for Selec meters."""

from __future__ import annotations

import json
import logging
from collections.abc import Mapping
from typing import TYPE_CHECKING, Any, override

import probatio
from homeassistant.components.modbus import async_get_temporary_unit
from homeassistant.config_entries import (
    ConfigEntryState,
    ConfigFlow,
    ConfigFlowResult,
    OptionsFlow,
)
from homeassistant.const import CONF_DEVICE, CONF_HOST, CONF_PORT, CONF_TYPE
from homeassistant.core import callback
from homeassistant.data_entry_flow import section
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers.selector import (
    NumberSelector,
    NumberSelectorConfig,
    NumberSelectorMode,
    SelectOptionDict,
    SelectSelector,
    SelectSelectorConfig,
    SelectSelectorMode,
    SerialPortSelector,
    TextSelector,
)
from modbus_connection import ModbusError

from .const import (
    BAUDRATES,
    CONF_BAUDRATE,
    CONF_BILLING,
    CONF_BUS,
    CONF_ENERGY_INTERVAL,
    CONF_LIVE_INTERVAL,
    CONF_MODEL,
    CONF_PARITY,
    CONF_POLLING,
    CONF_READING_DAY,
    CONF_STOPBITS,
    CONF_UNIT_ID,
    DEFAULT_BAUDRATE,
    DEFAULT_ENERGY_INTERVAL,
    DEFAULT_GATEWAY_PORT,
    DEFAULT_LIVE_INTERVAL,
    DEFAULT_PARITY,
    DEFAULT_STOPBITS,
    DEFAULT_TCP_PORT,
    DEFAULT_UNIT_ID,
    DOMAIN,
    EM2M_BAUDRATES,
    ENERGY_INTERVALS,
    LIVE_INTERVALS,
    MODEL_EM2M,
    MODEL_EM4M,
    NEW_BUS,
    PARITIES,
    READING_DAY_OFF,
    READING_DAYS,
    STOPBITS,
    TYPE_RTU_OVER_TCP,
    TYPE_SERIAL,
    TYPE_TCP,
)
from .helpers import (
    BUS_KEYS,
    bus_data,
    bus_id,
    bus_label,
    create_modbus_params,
    meter_unique_id,
    yaml_hubs_on_bus,
)
from .selec_em_modbus import MODELS, SelecValidationError

if TYPE_CHECKING:
    from homeassistant.config_entries import ConfigEntry

_LOGGER = logging.getLogger(__name__)


def _select(
    values: tuple[Any, ...], translation_key: str | None = None
) -> SelectSelector:
    """Build a dropdown of fixed values, labelled by translation if one is given."""
    config = SelectSelectorConfig(
        options=[str(value) for value in values],
        mode=SelectSelectorMode.DROPDOWN,
    )
    if translation_key is not None:
        config["translation_key"] = translation_key
    return SelectSelector(config)


def _int_select(
    values: tuple[int, ...], translation_key: str | None = None
) -> probatio.All[int]:
    """Build a dropdown of integers, handed back as ``int``."""
    return probatio.All(_select(values, translation_key), probatio.Coerce(int))


UNIT_ID_SELECTOR = probatio.All(
    NumberSelector(NumberSelectorConfig(mode=NumberSelectorMode.BOX, min=1, max=247)),
    probatio.Coerce(int),
)


def _port_selector() -> probatio.All[int]:
    return probatio.All(
        NumberSelector(
            NumberSelectorConfig(mode=NumberSelectorMode.BOX, min=1, max=65535)
        ),
        probatio.Coerce(int),
    )


CONNECTION_SCHEMAS: dict[str, dict[Any, Any]] = {
    TYPE_SERIAL: {
        probatio.Required(CONF_DEVICE): SerialPortSelector(),
        probatio.Required(CONF_BAUDRATE, default=str(DEFAULT_BAUDRATE)): _int_select(
            BAUDRATES
        ),
        # Translation keys must be lower case; _bus_input turns it into N, E or O.
        probatio.Required(CONF_PARITY, default=DEFAULT_PARITY.lower()): _select(
            tuple(parity.lower() for parity in PARITIES), "parity"
        ),
        probatio.Required(CONF_STOPBITS, default=str(DEFAULT_STOPBITS)): _int_select(
            STOPBITS
        ),
    },
    TYPE_RTU_OVER_TCP: {
        probatio.Required(CONF_HOST): TextSelector(),
        probatio.Required(CONF_PORT, default=DEFAULT_GATEWAY_PORT): _port_selector(),
    },
    TYPE_TCP: {
        probatio.Required(CONF_HOST): TextSelector(),
        probatio.Required(CONF_PORT, default=DEFAULT_TCP_PORT): _port_selector(),
    },
}


def _polling_fields(
    live: int = DEFAULT_LIVE_INTERVAL, energy: int = DEFAULT_ENERGY_INTERVAL
) -> dict[Any, Any]:
    """Build the two poll interval dropdowns."""
    return {
        probatio.Required(CONF_LIVE_INTERVAL, default=str(live)): _int_select(
            LIVE_INTERVALS, "live_interval"
        ),
        probatio.Required(CONF_ENERGY_INTERVAL, default=str(energy)): _int_select(
            ENERGY_INTERVALS, "energy_interval"
        ),
    }


def _reading_day_field(day: int = READING_DAY_OFF) -> dict[Any, Any]:
    """Build the meter reading day dropdown: off or a day of the month."""
    return {
        probatio.Required(CONF_READING_DAY, default=str(day)): _int_select(
            (READING_DAY_OFF, *READING_DAYS), "reading_day"
        ),
    }


def _options(polling: Mapping[str, Any], billing: Mapping[str, Any]) -> dict[str, int]:
    """Collect the entry options from the polling and billing fields."""
    return {
        CONF_LIVE_INTERVAL: int(polling.get(CONF_LIVE_INTERVAL, DEFAULT_LIVE_INTERVAL)),
        CONF_ENERGY_INTERVAL: int(
            polling.get(CONF_ENERGY_INTERVAL, DEFAULT_ENERGY_INTERVAL)
        ),
        CONF_READING_DAY: int(billing.get(CONF_READING_DAY, READING_DAY_OFF)),
    }


METER_SCHEMA = probatio.Schema(
    {
        probatio.Required(CONF_MODEL): _select((MODEL_EM4M, MODEL_EM2M), "model"),
        probatio.Required(CONF_UNIT_ID, default=DEFAULT_UNIT_ID): UNIT_ID_SELECTOR,
        probatio.Required(CONF_POLLING): section(
            probatio.Schema(_polling_fields()), {"collapsed": True}
        ),
        probatio.Required(CONF_BILLING): section(
            probatio.Schema(_reading_day_field()), {"collapsed": True}
        ),
    }
)


def _bus_input(connection_type: str, user_input: Mapping[str, Any]) -> dict[str, Any]:
    """Turn a bus form's answers into bus settings."""
    data = {CONF_TYPE: connection_type, **user_input}
    if CONF_PARITY in data:
        data[CONF_PARITY] = data[CONF_PARITY].upper()
    return data


# The fields shown as dropdowns of numbers: a dropdown takes its value as text.
_SELECT_FIELDS = (
    CONF_BAUDRATE,
    CONF_STOPBITS,
    CONF_LIVE_INTERVAL,
    CONF_ENERGY_INTERVAL,
    CONF_READING_DAY,
)


def _form_values(data: Mapping[str, Any] | None) -> dict[str, Any] | None:
    """
    Turn stored settings or validated answers back into a form's answers.

    Validation turns the dropdowns' text into numbers, which a form shown again
    must not suggest: the frontend would send them back as numbers, which a
    dropdown refuses. Sections are handled the same way.
    """
    if data is None:
        return None
    values: dict[str, Any] = {}
    for key, value in data.items():
        if isinstance(value, Mapping):
            values[key] = _form_values(value)
        elif key in _SELECT_FIELDS:
            values[key] = str(value)
        elif key == CONF_PARITY:
            values[key] = str(value).lower()
        else:
            values[key] = value
    return values


def _bus_key(data: Mapping[str, Any]) -> str:
    """Return a stable key for one set of bus settings."""
    return json.dumps(bus_data(data), sort_keys=True)


class SelecConfigFlow(ConfigFlow, domain=DOMAIN):
    """Add a Selec meter: pick or describe its bus, then name the meter on it."""

    VERSION = 1

    def __init__(self) -> None:
        """Initialize the flow."""
        self._bus: dict[str, Any] = {}
        # The meters already on the port whose line settings change with it.
        self._retune: list[ConfigEntry] = []
        # A reconfigure waiting for the line settings change to be confirmed.
        self._pending: dict[str, Any] = {}

    @staticmethod
    @callback
    def async_get_options_flow(config_entry: ConfigEntry) -> SelecOptionsFlow:
        """Return the options flow, which holds the poll intervals."""
        return SelecOptionsFlow()

    def _known_buses(self, exclude: str | None = None) -> dict[str, dict[str, Any]]:
        """Every bus an existing meter is on, keyed by its settings."""
        return {
            _bus_key(entry.data): bus_data(entry.data)
            for entry in self._async_current_entries(include_ignore=False)
            if entry.entry_id != exclude
        }

    def _on_port(
        self, data: Mapping[str, Any], exclude: str | None = None
    ) -> list[ConfigEntry]:
        """Return the other meters on the same port as ``data``."""
        port = bus_id(data)
        return [
            entry
            for entry in self._async_current_entries(include_ignore=False)
            if entry.entry_id != exclude and bus_id(entry.data) == port
        ]

    def _to_retune(
        self, data: Mapping[str, Any], exclude: str | None = None
    ) -> list[ConfigEntry]:
        """
        Return the other meters on the port with line settings other than ``data``.

        A port carries one set of line settings, so these follow ``data``.
        """
        wanted = bus_data(data)
        return [
            entry
            for entry in self._on_port(data, exclude)
            if bus_data(entry.data) != wanted
        ]

    def _em2m_refusals(
        self, data: Mapping[str, Any], entries: list[ConfigEntry], *, own: bool
    ) -> str:
        """
        Name the EM2M meters that cannot take the baud rate of ``data``.

        ``own`` counts the meter being added or reconfigured. Returns an empty
        string if every meter can.
        """
        if data[CONF_TYPE] != TYPE_SERIAL or int(data[CONF_BAUDRATE]) in EM2M_BAUDRATES:
            return ""
        names = [
            entry.title for entry in entries if entry.data[CONF_MODEL] == MODEL_EM2M
        ]
        if own:
            names.insert(0, "this meter")
        return ", ".join(names)

    async def _async_probe_retuning(
        self, data: Mapping[str, Any], unload: list[ConfigEntry]
    ) -> tuple[dict[str, str], str]:
        """
        Probe the meter over ``data`` with ``unload`` off the port meanwhile.

        A loaded meter holds the port at its line settings, which refuses a
        probe at others, so the meters whose settings change let go of it
        first. If the probe fails they are set up again as they were.
        """
        unloaded = [
            entry
            for entry in unload
            if entry.state in (ConfigEntryState.LOADED, ConfigEntryState.SETUP_RETRY)
            and await self.hass.config_entries.async_unload(entry.entry_id)
        ]
        errors, cause = await self._async_probe(data)
        if errors:
            for entry in unloaded:
                await self.hass.config_entries.async_setup(entry.entry_id)
        return errors, cause

    @callback
    def _async_retune(
        self, data: Mapping[str, Any], entries: list[ConfigEntry]
    ) -> None:
        """Give ``entries`` the bus settings of ``data`` and set them up again."""
        bus = bus_data(data)
        for entry in entries:
            kept = {
                key: value for key, value in entry.data.items() if key not in BUS_KEYS
            }
            self.hass.config_entries.async_update_entry(entry, data={**kept, **bus})
            if entry.disabled_by is None:
                self.hass.config_entries.async_schedule_reload(entry.entry_id)

    def _retune_placeholders(self, entries: list[ConfigEntry]) -> dict[str, str]:
        """Describe a line settings change for its confirmation form."""
        return {
            "bus": bus_label(self._bus),
            "count": str(len(entries)),
            "meters": ", ".join(entry.title for entry in entries),
        }

    @override
    async def async_step_user(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Pick a bus another meter is already on, or a new one."""
        buses = self._known_buses()
        if not buses:
            return await self.async_step_connection()
        if user_input is not None:
            if user_input[CONF_BUS] == NEW_BUS:
                return await self.async_step_connection()
            self._bus = buses[user_input[CONF_BUS]]
            return await self.async_step_meter()

        options = [
            SelectOptionDict(value=key, label=bus_label(data))
            for key, data in buses.items()
        ]
        options.append(SelectOptionDict(value=NEW_BUS, label="New bus"))
        return self.async_show_form(
            step_id="user",
            data_schema=probatio.Schema(
                {
                    probatio.Required(CONF_BUS): SelectSelector(
                        SelectSelectorConfig(
                            options=options,
                            mode=SelectSelectorMode.LIST,
                            translation_key="bus",
                        )
                    )
                }
            ),
        )

    async def async_step_connection(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Pick how the new bus is reached."""
        return self.async_show_menu(
            step_id="connection",
            menu_options=[TYPE_SERIAL, TYPE_RTU_OVER_TCP, TYPE_TCP],
        )

    async def async_step_serial(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Describe a bus on a serial (RS485) adapter."""
        return await self._async_step_bus(TYPE_SERIAL, user_input)

    async def async_step_rtu_over_tcp(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Describe a bus behind a gateway forwarding RTU frames over TCP."""
        return await self._async_step_bus(TYPE_RTU_OVER_TCP, user_input)

    async def async_step_tcp(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Describe a bus behind a Modbus TCP converter."""
        return await self._async_step_bus(TYPE_TCP, user_input)

    async def _async_step_bus(
        self, connection_type: str, user_input: dict[str, Any] | None
    ) -> ConfigFlowResult:
        """Ask for the bus settings of one connection type."""
        errors: dict[str, str] = {}
        placeholders = {"hubs": ""}
        if user_input is not None:
            data = _bus_input(connection_type, user_input)
            retune = self._to_retune(data)
            if hubs := yaml_hubs_on_bus(self.hass, data):
                errors["base"] = "yaml_hub_on_bus"
                placeholders["hubs"] = ", ".join(hubs)
            elif refusals := self._em2m_refusals(data, retune, own=False):
                errors["base"] = "em2m_baudrate"
                placeholders["meters"] = refusals
            else:
                self._bus = bus_data(data)
                self._retune = retune
                if retune:
                    return await self.async_step_line_settings()
                return await self.async_step_meter()
        placeholders.setdefault("meters", "")
        return self.async_show_form(
            step_id=connection_type,
            data_schema=self.add_suggested_values_to_schema(
                probatio.Schema(CONNECTION_SCHEMAS[connection_type]),
                _form_values(user_input),
            ),
            errors=errors,
            description_placeholders=placeholders,
        )

    async def async_step_line_settings(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Confirm that the meters already on the port change line settings too."""
        if user_input is not None:
            return await self.async_step_meter()
        return self.async_show_form(
            step_id="line_settings",
            data_schema=probatio.Schema({}),
            description_placeholders=self._retune_placeholders(self._retune),
        )

    async def async_step_meter(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Name the meter on the bus, check it answers, and add it."""
        errors: dict[str, str] = {}
        placeholders = {
            "bus": bus_label(self._bus),
            "error": "",
            "hubs": "",
            "meters": "",
        }
        if user_input is not None:
            data = {
                **self._bus,
                CONF_MODEL: user_input[CONF_MODEL],
                CONF_UNIT_ID: user_input[CONF_UNIT_ID],
            }
            await self.async_set_unique_id(meter_unique_id(data))
            self._abort_if_unique_id_configured()
            if hubs := yaml_hubs_on_bus(self.hass, data):
                errors = {"base": "yaml_hub_on_bus"}
                placeholders["hubs"] = ", ".join(hubs)
            elif data[CONF_MODEL] == MODEL_EM2M and (
                refusals := self._em2m_refusals(data, [], own=True)
            ):
                errors = {"base": "em2m_baudrate"}
                placeholders["meters"] = refusals
            else:
                errors, placeholders["error"] = await self._async_probe_retuning(
                    data, self._retune
                )
            if not errors:
                self._async_retune(data, self._retune)
                model = MODELS[data[CONF_MODEL]].model.split("-")[0]
                return self.async_create_entry(
                    title=f"Selec {model} unit {data[CONF_UNIT_ID]}",
                    data=data,
                    options=_options(
                        user_input.get(CONF_POLLING, {}),
                        user_input.get(CONF_BILLING, {}),
                    ),
                )
        return self.async_show_form(
            step_id="meter",
            data_schema=self.add_suggested_values_to_schema(
                METER_SCHEMA, _form_values(user_input)
            ),
            errors=errors,
            description_placeholders=placeholders,
        )

    async def _async_probe(self, data: Mapping[str, Any]) -> tuple[dict[str, str], str]:
        """Read the meter once; return the errors to show and the cause."""
        try:
            async with async_get_temporary_unit(
                self.hass, create_modbus_params(data), data[CONF_UNIT_ID]
            ) as unit:
                await MODELS[data[CONF_MODEL]](unit).async_validate()
        except SelecValidationError as err:
            return {"base": "wrong_model"}, str(err)
        except ModbusError as err:
            return {"base": "cannot_connect"}, str(err)
        except HomeAssistantError as err:
            # Another integration holds the port with other line settings.
            return {"base": "port_in_use"}, str(err)
        return {}, ""

    async def async_step_reconfigure(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Pick how the meter is reached from now on."""
        return self.async_show_menu(
            step_id="reconfigure",
            menu_options=[
                f"reconfigure_{TYPE_SERIAL}",
                f"reconfigure_{TYPE_RTU_OVER_TCP}",
                f"reconfigure_{TYPE_TCP}",
            ],
        )

    async def async_step_reconfigure_serial(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Reach the meter over a serial adapter from now on."""
        return await self._async_step_reconfigure_bus(TYPE_SERIAL, user_input)

    async def async_step_reconfigure_rtu_over_tcp(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Reach the meter through an RTU-over-TCP gateway from now on."""
        return await self._async_step_reconfigure_bus(TYPE_RTU_OVER_TCP, user_input)

    async def async_step_reconfigure_tcp(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Reach the meter through a Modbus TCP converter from now on."""
        return await self._async_step_reconfigure_bus(TYPE_TCP, user_input)

    async def _async_step_reconfigure_bus(
        self, connection_type: str, user_input: dict[str, Any] | None
    ) -> ConfigFlowResult:
        """Ask for the bus settings and unit id, then check the meter answers."""
        entry = self._get_reconfigure_entry()
        errors: dict[str, str] = {}
        placeholders: dict[str, str] = {"error": "", "hubs": "", "meters": ""}
        if user_input is not None:
            data = {
                **_bus_input(connection_type, user_input),
                CONF_MODEL: entry.data[CONF_MODEL],
            }
            unique_id = meter_unique_id(data)
            taken = any(
                other.unique_id == unique_id and other.entry_id != entry.entry_id
                for other in self._async_current_entries(include_ignore=False)
            )
            retune = self._to_retune(data, exclude=entry.entry_id)
            if taken:
                errors["base"] = "already_configured"
            elif hubs := yaml_hubs_on_bus(self.hass, data):
                errors["base"] = "yaml_hub_on_bus"
                placeholders["hubs"] = ", ".join(hubs)
            elif refusals := self._em2m_refusals(
                data, retune, own=data[CONF_MODEL] == MODEL_EM2M
            ):
                errors["base"] = "em2m_baudrate"
                placeholders["meters"] = refusals
            elif retune:
                self._bus = bus_data(data)
                self._retune = retune
                self._pending = data
                return await self.async_step_reconfigure_line_settings()
            else:
                self._retune = []
                return await self._async_finish_reconfigure(data, user_input)

        return self._show_reconfigure_form(
            connection_type, user_input, errors, placeholders
        )

    async def async_step_reconfigure_line_settings(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Confirm that the other meters on the port change line settings too."""
        if user_input is not None:
            data = self._pending
            return await self._async_finish_reconfigure(data, None)
        return self.async_show_form(
            step_id="reconfigure_line_settings",
            data_schema=probatio.Schema({}),
            description_placeholders=self._retune_placeholders(self._retune),
        )

    async def _async_finish_reconfigure(
        self,
        data: dict[str, Any],
        user_input: dict[str, Any] | None,
    ) -> ConfigFlowResult:
        """
        Probe the meter over its new settings and save them on success.

        The meter lets go of its port for the probe if its line settings on it
        change, and so do the other meters whose settings follow.
        """
        entry = self._get_reconfigure_entry()
        unload = list(self._retune)
        current = create_modbus_params(entry.data)
        new = create_modbus_params(data)
        if new.endpoint == current.endpoint and new != current:
            unload.append(entry)
        errors, cause = await self._async_probe_retuning(data, unload)
        if not errors:
            self._async_retune(data, self._retune)
            return self.async_update_reload_and_abort(
                entry, unique_id=meter_unique_id(data), data=data
            )
        connection_type = data[CONF_TYPE]
        if user_input is None:
            user_input = _form_values(data)
        return self._show_reconfigure_form(
            connection_type,
            user_input,
            errors,
            {"error": cause, "hubs": "", "meters": ""},
        )

    def _show_reconfigure_form(
        self,
        connection_type: str,
        user_input: Mapping[str, Any] | None,
        errors: dict[str, str],
        placeholders: dict[str, str],
    ) -> ConfigFlowResult:
        """Show the bus and unit id form of one connection type."""
        entry = self._get_reconfigure_entry()
        schema = probatio.Schema(
            {
                **CONNECTION_SCHEMAS[connection_type],
                probatio.Required(CONF_UNIT_ID): UNIT_ID_SELECTOR,
            }
        )
        if user_input is None:
            if entry.data.get(CONF_TYPE) == connection_type:
                suggested: Mapping[str, Any] = _form_values(entry.data) or {}
            else:
                suggested = {CONF_UNIT_ID: entry.data[CONF_UNIT_ID]}
        else:
            suggested = _form_values(user_input) or {}
        return self.async_show_form(
            step_id=f"reconfigure_{connection_type}",
            data_schema=self.add_suggested_values_to_schema(schema, suggested),
            errors=errors,
            description_placeholders=placeholders,
        )


class SelecOptionsFlow(OptionsFlow):
    """Change a meter's poll intervals and meter reading day."""

    async def async_step_init(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Show the poll intervals and reading day as plain fields."""
        if user_input is not None:
            return self.async_create_entry(data=_options(user_input, user_input))
        options = self.config_entry.options
        return self.async_show_form(
            step_id="init",
            data_schema=probatio.Schema(
                {
                    **_polling_fields(
                        int(options.get(CONF_LIVE_INTERVAL, DEFAULT_LIVE_INTERVAL)),
                        int(options.get(CONF_ENERGY_INTERVAL, DEFAULT_ENERGY_INTERVAL)),
                    ),
                    **_reading_day_field(
                        int(options.get(CONF_READING_DAY, READING_DAY_OFF))
                    ),
                }
            ),
        )
