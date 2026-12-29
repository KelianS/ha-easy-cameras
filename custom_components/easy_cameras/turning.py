"""Have a camera that ONVIF does not turn well turned by the integration that does."""

import asyncio
from typing import Any

from homeassistant.config_entries import (
    ConfigEntry,
    ConfigEntryState,
    ConfigSubentry,
    UnknownEntry,
    UnknownSubEntry,
)
from homeassistant.const import CONF_HOST, CONF_PASSWORD, CONF_USERNAME
from homeassistant.core import HomeAssistant, callback
from homeassistant.data_entry_flow import FlowResultType
from homeassistant.helpers import device_registry as dr
from homeassistant.helpers import entity_registry as er
from homeassistant.helpers import issue_registry as ir
from homeassistant.loader import IntegrationNotFound, async_get_integration
from homeassistant.util.hass_dict import HassKey

from . import cameras, onvif
from .const import (
    CONF_CAN_TURN,
    CONF_ONVIF,
    CONF_PROTOCOL,
    CONF_TURNED_BY,
    CONF_TURNED_BY_IS_OURS,
    DOMAIN,
    CannotAdd,
)
from .dialogs import async_fill_in, errors
from .protocols import PROTOCOLS, Protocol, async_recognise

# Held while cameras are given: two at once would add one twice.
GIVING: HassKey[asyncio.Lock] = HassKey(f"{DOMAIN}_giving")

# Once one of these is loaded, a camera may have what it waited for.
FOLLOWED = {onvif.ONVIF, *(protocol.integration for protocol in PROTOCOLS.values())}

MISSING, SILENT = "no_arrows_missing", "no_arrows_cannot_connect"


def arrows(hass: HomeAssistant, camera: ConfigSubentry) -> str | dict[str, str] | None:
    """Return what turns a camera: its picture for ONVIF, or a button for each arrow."""
    if not (speaks := camera.data.get(CONF_PROTOCOL)):
        can_turn = onvif.can_turn(hass, camera.data)
        return onvif.camera_entity(hass, camera.data[CONF_ONVIF]) if can_turn else None
    entry = _entry(hass, camera)
    if not entry or entry.state is not ConfigEntryState.LOADED:
        return None
    entities = er.async_get(hass)
    buttons = {
        way: button
        for way, key in PROTOCOLS[speaks].arrows.items()
        if (
            button := entities.async_get_entity_id(
                "button", entry.domain, f"{entry.unique_id}_{key}"
            )
        )
        and not entities.async_get(button).disabled
    }
    return buttons or None


async def async_complete(hass: HomeAssistant, entry: ConfigEntry) -> None:
    """Recognise the cameras that never were, and have each turned by what does it."""
    async with hass.data.setdefault(GIVING, asyncio.Lock()):
        for camera in list(entry.subentries.values()):
            own = hass.config_entries.async_get_entry(camera.data[CONF_ONVIF])
            # Off, or Home Assistant is starting: we are called again once it is there.
            if own is None or own.state is not ConfigEntryState.LOADED:
                continue
            host = own.data[CONF_HOST]
            if CONF_PROTOCOL not in camera.data:
                speaks = await async_recognise(host)
                _keep(hass, entry, camera, {CONF_PROTOCOL: speaks})
            speaks = camera.data.get(CONF_PROTOCOL)
            if speaks and camera.data.get(CONF_CAN_TURN) is not False:
                reason = await _async_give(hass, entry, camera, PROTOCOLS[speaks], host)
                if reason and camera.subentry_id in entry.subentries:
                    _tell(hass, camera, PROTOCOLS[speaks], reason)


async def _async_give(
    hass: HomeAssistant,
    entry: ConfigEntry,
    camera: ConfigSubentry,
    protocol: Protocol,
    host: str,
) -> str | None:
    """Give a camera to the integration that turns it. Return what to tell, if any."""
    try:
        await async_get_integration(hass, protocol.integration)
    except IntegrationNotFound:
        return MISSING
    given = _entry(hass, camera)
    has_it = _at(hass, protocol, host)
    if not has_it:
        if given and not camera.data[CONF_TURNED_BY_IS_OURS]:
            return None  # Under another address: the user's own.
        if not given and CONF_TURNED_BY in camera.data:
            return None  # The user took it out.
        told = ir.async_get(hass).async_get_issue(DOMAIN, _notice(camera))
        if told and told.active and told.translation_key != MISSING:
            return None  # Some cameras lock after a few refusals: tried once.
        try:
            made = await _async_add(hass, protocol, camera, host)
        except CannotAdd as err:
            return f"no_arrows_{err.reason}"
        if made:
            devices = dr.async_get(hass)
            for device in dr.async_entries_for_config_entry(devices, made.entry_id):
                devices.async_update_device(device.id, name_by_user=camera.title)
            kept = {CONF_TURNED_BY: made.entry_id, CONF_TURNED_BY_IS_OURS: True}
            if not _keep(hass, entry, camera, kept):
                await cameras.async_remove_entry(hass, made.entry_id)
            has_it = given = made
        else:
            # It knew the camera under another address, and now has this one.
            has_it = _at(hass, protocol, host)
    if has_it and has_it is not given:
        kept = {CONF_TURNED_BY: has_it.entry_id, CONF_TURNED_BY_IS_OURS: False}
        _keep(hass, entry, camera, kept)
    ir.async_delete_issue(hass, DOMAIN, _notice(camera))
    return None


async def _async_add(
    hass: HomeAssistant, protocol: Protocol, camera: ConfigSubentry, host: str
) -> ConfigEntry | None:
    """Fill in the integration's dialog. Return nothing if it had the camera."""
    username, password = await onvif.async_account(hass, camera.data[CONF_ONVIF])
    screen = await async_fill_in(
        hass,
        protocol.integration,
        ("user",),
        {
            CONF_HOST: host,
            CONF_USERNAME: username or "",
            CONF_PASSWORD: password or "",
        },
    )
    if screen["type"] is FlowResultType.CREATE_ENTRY:
        return screen["result"]
    if screen.get("reason") == "already_configured":
        return None
    for reason in ("invalid_auth", "cannot_connect"):
        if reason in errors(screen):
            raise CannotAdd(reason)
    raise CannotAdd("unexpected")


def _entry(hass: HomeAssistant, camera: ConfigSubentry) -> ConfigEntry | None:
    """Return what turns a camera, as kept with it."""
    return hass.config_entries.async_get_entry(camera.data.get(CONF_TURNED_BY, ""))


def _at(hass: HomeAssistant, protocol: Protocol, host: str) -> ConfigEntry | None:
    """Return what turns the camera at an address, whoever added it."""
    for entry in hass.config_entries.async_entries(protocol.integration):
        if entry.data.get(CONF_HOST) == host:
            return entry
    return None


def _keep(
    hass: HomeAssistant,
    entry: ConfigEntry,
    camera: ConfigSubentry,
    more: dict[str, Any],
) -> bool:
    """Keep more of a camera, unless it left meanwhile."""
    try:
        return hass.config_entries.async_update_subentry(
            entry, camera, data=camera.data | more
        )
    except UnknownEntry, UnknownSubEntry:
        return False


def _notice(camera: ConfigSubentry) -> str:
    """Return the name of the notice that is there while a camera has no arrows."""
    return f"no_arrows_{camera.subentry_id}"


@callback
def _tell(
    hass: HomeAssistant, camera: ConfigSubentry, protocol: Protocol, why: str
) -> None:
    """Say why a camera has no arrows, and how to have them."""
    owner, repository = protocol.repository.split("/")
    ir.async_create_issue(
        hass,
        DOMAIN,
        _notice(camera),
        is_fixable=False,
        # What the next start tries again is told again then.
        is_persistent=why not in (MISSING, SILENT),
        severity=ir.IssueSeverity.WARNING,
        translation_key=why,
        translation_placeholders={
            "name": camera.title,
            "brand": protocol.brand,
            "integration": protocol.integration_name,
            "marketplace": "https://my.home-assistant.io/redirect/hacs_repository/"
            f"?owner={owner}&repository={repository}&category=integration",
            "by_hand": f"https://github.com/{protocol.repository}#install",
            "add": f"/config/integrations/dashboard/add?domain={protocol.integration}",
        },
    )
