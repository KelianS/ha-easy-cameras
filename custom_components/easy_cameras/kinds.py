"""What Frigate looks for, asked from the Cameras page."""

from typing import Any

from homeassistant.components import websocket_api
from homeassistant.config_entries import ConfigEntry, ConfigSubentry
from homeassistant.core import HomeAssistant, callback
from homeassistant.exceptions import HomeAssistantError, ServiceValidationError
from homeassistant.helpers import config_validation as cv
from homeassistant.helpers import entity_registry as er
import probatio

from . import frigate
from .cameras import async_look_for, async_send_to_frigate
from .const import CONF_FRIGATE, CONF_FRIGATE_IS_OURS, DOMAIN, CannotAdd


@callback
def async_setup(hass: HomeAssistant) -> None:
    """Answer the dialog that asks it."""
    websocket_api.async_register_command(hass, _async_kinds)
    websocket_api.async_register_command(hass, _async_choose)


def _about(
    hass: HomeAssistant, switch: str | None
) -> tuple[ConfigEntry, ConfigSubentry | None]:
    """Return the camera of a recording switch, or none for those without one."""
    for entry in hass.config_entries.async_loaded_entries(DOMAIN):
        if switch is None:
            return entry, None
        known = er.async_get(hass).async_get(switch)
        if known and (camera := entry.subentries.get(known.config_subentry_id)):
            return entry, camera
    raise ServiceValidationError(
        translation_domain=DOMAIN, translation_key="not_running"
    )


@websocket_api.websocket_command(
    {
        probatio.Required("type"): f"{DOMAIN}/kinds",
        probatio.Optional("entity"): cv.entity_id,
    }
)
@websocket_api.require_admin
@websocket_api.async_response
async def _async_kinds(
    hass: HomeAssistant, connection: websocket_api.ActiveConnection, msg: dict[str, Any]
) -> None:
    """Return what Frigate can look for, and what it looks for on that camera."""
    _, camera = _about(hass, msg.get("entity"))
    chosen = []
    try:
        server = frigate.running(hass)
        kinds = await frigate.async_kinds(hass, server) or []
        if camera:
            name = camera.data[CONF_FRIGATE]
            chosen = (await frigate.async_watches(hass, server, name)).looks_for
    except CannotAdd as err:
        raise HomeAssistantError(
            translation_domain=DOMAIN,
            translation_key=frigate.told(err.reason, "kinds_not_read"),
        ) from err
    # And what it looks for already, which it may know from something else.
    kinds += [kind for kind in chosen if kind not in kinds]
    everyday = [kind for kind in kinds if kind in frigate.EVERYDAY]
    connection.send_result(
        msg["id"],
        {
            "everyday": everyday,
            "others": [kind for kind in kinds if kind not in everyday],
            "chosen": chosen,
        },
    )


@websocket_api.websocket_command(
    {
        probatio.Required("type"): f"{DOMAIN}/look_for",
        probatio.Optional("entity"): cv.entity_id,
        probatio.Required("kinds"): [str],
    }
)
@websocket_api.require_admin
@websocket_api.async_response
async def _async_choose(
    hass: HomeAssistant, connection: websocket_api.ActiveConnection, msg: dict[str, Any]
) -> None:
    """Have Frigate look for it, and return what there is to tell."""
    entry, camera = _about(hass, msg.get("entity"))
    told = []
    if camera is None:
        had, failed = await async_send_to_frigate(hass, entry, msg["kinds"])
        told = [
            {
                "translation_key": one.translation_key,
                "translation_placeholders": one.translation_placeholders,
            }
            for one in (*failed, *had)
        ]
    elif camera.data[CONF_FRIGATE_IS_OURS]:
        await async_look_for(hass, camera, msg["kinds"])
    else:
        raise ServiceValidationError(
            translation_domain=DOMAIN,
            translation_key="frigate_had_it",
            translation_placeholders={"name": camera.title},
        )
    connection.send_result(msg["id"], {"told": told})
