"""Diagnostics for Selec meters."""

from __future__ import annotations

from typing import TYPE_CHECKING, Any

from .selec_em_modbus import EM4M
from .selec_em_modbus._vendored import VERSION as LIBRARY_VERSION

if TYPE_CHECKING:
    from homeassistant.core import HomeAssistant

    from .coordinator import SelecConfigEntry


def _values(component: Any) -> dict[str, Any]:
    """Every decoded field of a component, by name."""
    if component is None:
        return {}
    return {name: getattr(component, name) for name in component.declared_fields}


async def async_get_config_entry_diagnostics(
    hass: HomeAssistant, entry: SelecConfigEntry
) -> dict[str, Any]:
    """Return the entry settings and the meter's last readings."""
    runtime = entry.runtime_data
    meter = runtime.meter
    diagnostics: dict[str, Any] = {
        "selec_em_modbus": LIBRARY_VERSION,
        "data": dict(entry.data),
        "options": dict(entry.options),
        "model": meter.model,
        "live": _values(meter.live),
        "energy": _values(meter.energy),
        "last_live_poll_failed": {
            name: str(err)
            for name, err in (
                runtime.live.data.failed if runtime.live.data else {}
            ).items()
        },
        "last_energy_poll_failed": {
            name: str(err)
            for name, err in (
                runtime.energy.data.failed if runtime.energy.data else {}
            ).items()
        },
    }
    if isinstance(meter, EM4M):
        diagnostics["em4m"] = {
            "serial_number": meter.serial_number,
            "word_order": meter.word_order,
            "wiring": None if meter.wiring is None else meter.wiring.name,
            "dual_source": meter.dual_source,
        }
    return diagnostics
