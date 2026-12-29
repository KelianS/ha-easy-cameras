"""The card of one camera, and what it asks: what goes with that camera."""

from typing import Any

from homeassistant.auth.permissions.const import POLICY_READ
from homeassistant.components import websocket_api
from homeassistant.config_entries import ConfigSubentry
from homeassistant.core import HomeAssistant, callback
from homeassistant.exceptions import Unauthorized
from homeassistant.helpers import entity_registry as er
import voluptuous as vol

from . import frigate, onvif
from .const import CONF_FRIGATE, CONF_FRIGATE_IS_OURS, CONF_ONVIF, DOMAIN


@callback
def async_setup(hass: HomeAssistant) -> None:
    """Answer the cards."""
    websocket_api.async_register_command(hass, _about)


@websocket_api.websocket_command(
    {vol.Required("type"): f"{DOMAIN}/camera", vol.Required("entity"): str}
)
@callback
def _about(
    hass: HomeAssistant, connection: websocket_api.ActiveConnection, msg: dict[str, Any]
) -> None:
    """Return what goes with a camera, whichever of its entities was picked."""
    if not connection.user.permissions.check_entity(msg["entity"], POLICY_READ):
        raise Unauthorized(entity_id=msg["entity"])
    about: dict[str, Any] = {}
    for entry in hass.config_entries.async_entries(DOMAIN):
        about["changes"] = er.async_get(hass).async_get_entity_id(
            "sensor", DOMAIN, entry.entry_id
        )
        for camera in entry.subentries.values():
            known = about_camera(hass, camera)
            if msg["entity"] in map(known.get, ("own", "picture", "answers")):
                about |= known
                if not known["kept"]:
                    about["offer"] = _offer(hass, connection.user.is_admin)
    connection.send_result(msg["id"], about)


def about_camera(hass: HomeAssistant, camera: ConfigSubentry) -> dict[str, Any]:
    """Return a camera's entities, and where the clips Frigate kept of it are."""
    ours = er.async_get(hass).async_get_entity_id
    own = onvif.camera_entity(hass, camera.data[CONF_ONVIF])
    about = {
        "own": own,
        "answers": ours("binary_sensor", DOMAIN, camera.subentry_id),
        "turn": own if onvif.can_turn(hass, camera.data) else None,
        "kept": False,
    }
    server = frigate.connected(hass)
    if not (server and (name := camera.data[CONF_FRIGATE])):
        return about
    news = (
        ours("sensor", DOMAIN, camera.subentry_id),
        frigate.occupancy_sensor(hass, server, name),
    )
    return about | {
        "kept": True,
        "picture": frigate.camera_entity(hass, server, name),
        "recording": ours("switch", DOMAIN, camera.subentry_id),
        "is_ours": camera.data[CONF_FRIGATE_IS_OURS],
        # They change when Frigate saw something: there may be a clip more.
        "news": [entity for entity in news if entity],
        "clips": frigate.clips(hass, server, name),
    }


def _offer(hass: HomeAssistant, is_admin: bool) -> str:
    """Return how to have a camera recorded, for who may do it."""
    if not is_admin:
        return "none"
    return "send" if frigate.connected(hass) else "connect"
