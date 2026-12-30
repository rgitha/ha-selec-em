"""The integration's actions."""

from __future__ import annotations

from typing import TYPE_CHECKING

import probatio
from homeassistant.core import ServiceCall, ServiceResponse, SupportsResponse, callback
from homeassistant.exceptions import ServiceValidationError
from homeassistant.helpers import config_validation as cv
from homeassistant.helpers import device_registry as dr
from homeassistant.helpers.service import async_register_admin_service

from .const import DOMAIN
from .helpers import bus_id
from .read_sequence import SequenceError, async_run

if TYPE_CHECKING:
    from homeassistant.config_entries import ConfigEntry
    from homeassistant.core import HomeAssistant

SERVICE_READ_SEQUENCE = "read_sequence"
ATTR_METER = "meter"
ATTR_SEQUENCE = "sequence"

READ_SEQUENCE_SCHEMA = probatio.Schema(
    {
        probatio.Optional(ATTR_METER): cv.string,
        probatio.Required(ATTR_SEQUENCE): probatio.All(
            cv.string, probatio.Length(min=1, max=1000)
        ),
    }
)


def _meter_entry(hass: HomeAssistant, device_id: str | None) -> ConfigEntry:
    """Find the loaded meter entry for a device, or the only port's if none."""
    loaded = hass.config_entries.async_loaded_entries(DOMAIN)
    if device_id is None:
        ports = {bus_id(entry.data) for entry in loaded}
        if len(ports) != 1:
            raise ServiceValidationError(
                translation_domain=DOMAIN, translation_key="choose_meter"
            )
        return loaded[0]
    device = dr.async_get(hass).async_get(device_id)
    for entry in loaded:
        if device is not None and entry.entry_id in device.config_entries:
            return entry
    raise ServiceValidationError(
        translation_domain=DOMAIN, translation_key="no_such_meter"
    )


@callback
def async_setup_services(hass: HomeAssistant) -> None:
    """Register the integration's actions."""

    async def read_sequence(call: ServiceCall) -> ServiceResponse:
        entry = _meter_entry(hass, call.data.get(ATTR_METER))
        try:
            return await async_run(hass, entry, call.data[ATTR_SEQUENCE].strip())
        except SequenceError as err:
            raise ServiceValidationError(
                translation_domain=DOMAIN,
                translation_key="bad_sequence",
                translation_placeholders={"error": str(err)},
            ) from err

    # Admin only: it pauses polling on a port and reads any register there.
    async_register_admin_service(
        hass,
        DOMAIN,
        SERVICE_READ_SEQUENCE,
        read_sequence,
        schema=READ_SEQUENCE_SCHEMA,
        supports_response=SupportsResponse.OPTIONAL,
    )
