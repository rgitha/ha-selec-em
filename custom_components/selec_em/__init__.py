"""The Selec energy meter integration."""

from __future__ import annotations

from datetime import timedelta
from typing import TYPE_CHECKING

from homeassistant.components.modbus import async_get_unit
from homeassistant.const import Platform
from homeassistant.helpers import config_validation as cv
from homeassistant.helpers import device_registry as dr
from homeassistant.helpers import entity_registry as er
from homeassistant.helpers import issue_registry as ir

from .billing import BillingCycle
from .bus_log import BUS_LOG
from .const import (
    BILLING_KEYS,
    CONF_ENERGY_INTERVAL,
    CONF_LIVE_INTERVAL,
    CONF_MODEL,
    CONF_READING_DAY,
    CONF_UNIT_ID,
    DEFAULT_ENERGY_INTERVAL,
    DEFAULT_LIVE_INTERVAL,
    DOMAIN,
    GROUP_ENERGY,
    GROUP_LIVE,
    READING_DAY_OFF,
)
from .coordinator import SelecConfigEntry, SelecCoordinator, SelecRuntimeData
from .helpers import bus_label, create_modbus_params, yaml_hubs_on_bus
from .selec_em_modbus import MODELS, SelecMeter
from .services import async_setup_services

if TYPE_CHECKING:
    from homeassistant.core import HomeAssistant
    from homeassistant.helpers.typing import ConfigType

CONFIG_SCHEMA = cv.config_entry_only_config_schema(DOMAIN)

PLATFORMS: list[Platform] = [
    Platform.BINARY_SENSOR,
    Platform.NUMBER,
    Platform.SELECT,
    Platform.SENSOR,
    Platform.SWITCH,
]


def _intervals(entry: SelecConfigEntry) -> tuple[int, int]:
    """Return the live and energy poll intervals in seconds."""
    return (
        int(entry.options.get(CONF_LIVE_INTERVAL, DEFAULT_LIVE_INTERVAL)),
        int(entry.options.get(CONF_ENERGY_INTERVAL, DEFAULT_ENERGY_INTERVAL)),
    )


async def async_setup(hass: HomeAssistant, config: ConfigType) -> bool:
    """Register the integration's actions."""
    async_setup_services(hass)
    return True


async def async_setup_entry(hass: HomeAssistant, entry: SelecConfigEntry) -> bool:
    """Set up a Selec meter from a config entry."""
    _check_yaml_hubs(hass, entry)
    unit = async_get_unit(
        hass, entry, create_modbus_params(entry.data), entry.data[CONF_UNIT_ID]
    )
    meter = MODELS[entry.data[CONF_MODEL]](unit)
    live_interval, energy_interval = _intervals(entry)

    live = SelecCoordinator(
        hass, entry, meter, GROUP_LIVE, meter.async_update_live, live_interval
    )
    energy = SelecCoordinator(
        hass, entry, meter, GROUP_ENERGY, meter.async_update_energy, energy_interval
    )
    billing = _billing(hass, entry, meter)
    entry.runtime_data = SelecRuntimeData(meter, live, energy, billing)
    entry.async_on_unload(entry.add_update_listener(_async_options_updated))
    # Every entity is created now; the meter is read in the background, and
    # its entities are unavailable until their first poll lands.
    await hass.config_entries.async_forward_entry_setups(entry, PLATFORMS)
    # The serial number comes with the meter's first answer, whenever that is.
    entry.async_on_unload(live.async_add_listener(lambda: _fill_in_serial(hass, entry)))
    entry.async_create_background_task(
        hass, _async_first_polls(hass, entry), f"{DOMAIN} first polls {entry.entry_id}"
    )
    if billing is not None:
        # After the platforms: the lookup needs the energy sensor's entity id.
        entry.async_on_unload(billing.async_stop)
        entry.async_create_background_task(
            hass, billing.async_start(energy), f"{DOMAIN} billing {entry.entry_id}"
        )
    return True


async def _async_first_polls(hass: HomeAssistant, entry: SelecConfigEntry) -> None:
    """Poll live, then energy, straight away rather than at their intervals."""
    runtime = entry.runtime_data
    await runtime.live.async_refresh()
    await runtime.energy.async_refresh()


def _fill_in_serial(hass: HomeAssistant, entry: SelecConfigEntry) -> None:
    """Put the EM4M's serial number on its device once the meter has given it."""
    meter = entry.runtime_data.meter
    serial = getattr(meter, "serial_number", None)
    if not serial:
        return
    registry = dr.async_get(hass)
    device = registry.async_get_device_by_identifier(
        (DOMAIN, entry.entry_id), entry.entry_id
    )
    if device is not None and device.serial_number != serial:
        registry.async_update_device(device.id, serial_number=serial)


def _yaml_issue_id(entry: SelecConfigEntry) -> str:
    return f"yaml_hub_on_bus_{entry.entry_id}"


def _check_yaml_hubs(hass: HomeAssistant, entry: SelecConfigEntry) -> None:
    """Raise a repair issue while a YAML modbus hub drives the meter's line."""
    if hubs := yaml_hubs_on_bus(hass, entry.data):
        ir.async_create_issue(
            hass,
            DOMAIN,
            _yaml_issue_id(entry),
            is_fixable=False,
            severity=ir.IssueSeverity.WARNING,
            translation_key="yaml_hub_on_bus",
            translation_placeholders={
                "meter": entry.title,
                "bus": bus_label(entry.data),
                "hubs": ", ".join(hubs),
            },
        )
    else:
        ir.async_delete_issue(hass, DOMAIN, _yaml_issue_id(entry))


def _reading_day(entry: SelecConfigEntry) -> int:
    """Return the meter reading day, or 0 when billing cycles are off."""
    return int(entry.options.get(CONF_READING_DAY, READING_DAY_OFF))


def _billing(
    hass: HomeAssistant, entry: SelecConfigEntry, meter: SelecMeter
) -> BillingCycle | None:
    """Track billing cycles on the mains energy counter if a reading day is set."""
    day = _reading_day(entry)
    if day == READING_DAY_OFF:
        return None
    key = BILLING_KEYS[entry.data[CONF_MODEL]]

    def statistic_id() -> str | None:
        return er.async_get(hass).async_get_entity_id(
            "sensor", DOMAIN, f"{entry.entry_id}_{key}"
        )

    return BillingCycle(
        hass,
        day,
        statistic_id,
        lambda: getattr(meter.energy, key),
        meter.max_power,
    )


async def _async_options_updated(hass: HomeAssistant, entry: SelecConfigEntry) -> None:
    """Apply new poll intervals; reload if the reading day changed."""
    runtime = entry.runtime_data
    current_day = runtime.billing.day if runtime.billing else READING_DAY_OFF
    if _reading_day(entry) != current_day:
        # Cycle sensors come or go, so the entities are set up again.
        hass.config_entries.async_schedule_reload(entry.entry_id)
        return
    live_interval, energy_interval = _intervals(entry)
    for coordinator, seconds in (
        (runtime.live, live_interval),
        (runtime.energy, energy_interval),
    ):
        interval = timedelta(seconds=seconds)
        if coordinator.update_interval != interval:
            coordinator.update_interval = interval
            await coordinator.async_request_refresh()


async def async_unload_entry(hass: HomeAssistant, entry: SelecConfigEntry) -> bool:
    """Unload a config entry."""
    unloaded = await hass.config_entries.async_unload_platforms(entry, PLATFORMS)
    if unloaded and not any(
        other.entry_id != entry.entry_id
        for other in hass.config_entries.async_loaded_entries(DOMAIN)
    ):
        BUS_LOG.stop()
    return unloaded


async def async_remove_entry(hass: HomeAssistant, entry: SelecConfigEntry) -> None:
    """Drop the meter's repair issue along with it."""
    ir.async_delete_issue(hass, DOMAIN, _yaml_issue_id(entry))
