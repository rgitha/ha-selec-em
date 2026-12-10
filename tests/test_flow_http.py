"""The flow as the frontend sees it: every form must serialize."""

from __future__ import annotations

from http import HTTPStatus
from typing import TYPE_CHECKING

import pytest
from homeassistant.setup import async_setup_component

from custom_components.selec_em.const import (
    DOMAIN,
    TYPE_RTU_OVER_TCP,
    TYPE_SERIAL,
    TYPE_TCP,
)

if TYPE_CHECKING:
    from homeassistant.core import HomeAssistant
    from pytest_homeassistant.typing import ClientSessionGenerator

pytestmark = pytest.mark.usefixtures("mock_get_unit")


@pytest.mark.parametrize("connection_type", [TYPE_SERIAL, TYPE_RTU_OVER_TCP, TYPE_TCP])
async def test_forms_serialize(
    hass: HomeAssistant, hass_client: ClientSessionGenerator, connection_type: str
) -> None:
    assert await async_setup_component(hass, "config", {})
    client = await hass_client()
    resp = await client.post(
        "/api/config/config_entries/flow", json={"handler": DOMAIN}
    )
    assert resp.status == HTTPStatus.OK, await resp.text()
    flow = await resp.json()
    assert flow["step_id"] == "connection"
    resp = await client.post(
        f"/api/config/config_entries/flow/{flow['flow_id']}",
        json={"next_step_id": connection_type},
    )
    assert resp.status == HTTPStatus.OK, await resp.text()
    flow = await resp.json()
    assert flow["step_id"] == connection_type
