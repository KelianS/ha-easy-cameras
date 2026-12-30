"""Have a camera that ONVIF does not turn well turned by the integration that does."""

import asyncio
from contextlib import suppress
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
from .protocols import PROTOCOLS, NotKnownYet, Protocol, async_recognise

# Held while cameras are given: two at once would add one twice.
GIVING: HassKey[asyncio.Lock] = HassKey(f"{DOMAIN}_giving")
# The cameras asked what they speak since Home Assistant started: once each.
ASKED: HassKey[set[str]] = HassKey(f"{DOMAIN}_asked")
ANSWER_SECONDS = 5

# When one of these changes, a camera may have what it waited for.
FOLLOWED = {onvif.ONVIF, *(protocol.integration for protocol in PROTOCOLS.values())}

COULD_NOT_START = {
    ConfigEntryState.SETUP_ERROR,
    ConfigEntryState.SETUP_RETRY,
    ConfigEntryState.MIGRATION_ERROR,
}

# Why a camera has no arrows, in the names of the notices that say it. After the first
# ones, it is not given again: some cameras lock after a few refusals.
FOR_GOOD = {"no_arrows_invalid_auth", "no_arrows_unexpected"}
# After these, not before the next start.
FOR_NOW = {"no_arrows_cannot_connect", "no_arrows_no_account"}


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


@callback
def complete(hass: HomeAssistant, entry: ConfigEntry) -> None:
    """Recognise the cameras that never were, and have each turned by what does it."""
    asked = hass.data.setdefault(ASKED, set())
    for camera, host in _that_are_on(hass, entry):
        if CONF_PROTOCOL not in camera.data and camera.subentry_id not in asked:
            asked.add(camera.subentry_id)
            hass.async_create_background_task(
                _async_ask(hass, entry, camera, host), f"{DOMAIN} asks {camera.title}"
            )
    hass.async_create_task(_async_give_all(hass, entry))


def _that_are_on(
    hass: HomeAssistant, entry: ConfigEntry
) -> list[tuple[ConfigSubentry, str]]:
    """Return the cameras that Home Assistant reads now, and where they are."""
    # The others come later: `complete` is called again when they do.
    return [
        (camera, own.data[CONF_HOST])
        for camera in entry.subentries.values()
        if (own := hass.config_entries.async_get_entry(camera.data[CONF_ONVIF]))
        and own.state is ConfigEntryState.LOADED
    ]


async def _async_ask(
    hass: HomeAssistant, entry: ConfigEntry, camera: ConfigSubentry, host: str
) -> None:
    """Keep what a camera proves to speak. Easy Cameras then loads anew, and goes on."""
    with suppress(NotKnownYet):
        speaks = await async_recognise(host, ANSWER_SECONDS)
        _keep(hass, entry, camera, {CONF_PROTOCOL: speaks})


async def _async_give_all(hass: HomeAssistant, entry: ConfigEntry) -> None:
    async with hass.data.setdefault(GIVING, asyncio.Lock()):
        for camera, host in _that_are_on(hass, entry):
            speaks = camera.data.get(CONF_PROTOCOL)
            if not speaks or camera.data.get(CONF_CAN_TURN) is False:
                continue
            why = await _async_give(hass, entry, camera, PROTOCOLS[speaks], host)
            if why and camera.subentry_id in entry.subentries:
                _tell(hass, camera, PROTOCOLS[speaks], why)
            else:
                ir.async_delete_issue(hass, DOMAIN, _notice(camera))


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
        return "no_arrows_missing"
    has_it = await _async_at(hass, protocol, host)
    # Only now: the user may have taken it out meanwhile.
    given = _entry(hass, camera)
    if not has_it and given and not camera.data[CONF_TURNED_BY_IS_OURS]:
        has_it = given  # Where it says the camera is, is the user's own business.
    if not has_it:
        if not given and CONF_TURNED_BY in camera.data:
            return None  # The user took it out.
        told = ir.async_get(hass).async_get_issue(DOMAIN, _notice(camera))
        if told and told.active and told.translation_key in FOR_GOOD | FOR_NOW:
            return told.translation_key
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
            return None
        # It had the camera under another address, and now has this one.
        if (has_it := await _async_at(hass, protocol, host)) is None:
            return "no_arrows_unexpected"
    if has_it is not given:
        kept = {CONF_TURNED_BY: has_it.entry_id, CONF_TURNED_BY_IS_OURS: False}
        _keep(hass, entry, camera, kept)
    if has_it.disabled_by:
        return "no_arrows_switched_off"
    if has_it.state in COULD_NOT_START:
        return "no_arrows_not_started"
    return None


async def _async_add(
    hass: HomeAssistant, protocol: Protocol, camera: ConfigSubentry, host: str
) -> ConfigEntry | None:
    """Fill in the integration's dialog. Return nothing if it had the camera."""
    try:
        username, password = await onvif.async_account(hass, camera.data[CONF_ONVIF])
    except CannotAdd as err:
        raise CannotAdd("no_account") from err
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


async def _async_at(
    hass: HomeAssistant, protocol: Protocol, host: str
) -> ConfigEntry | None:
    """Return what turns the camera at an address, whoever added it."""
    entries = hass.config_entries.async_entries
    here = await _async_addresses(hass, host)
    same = {
        written
        for written in {
            entry.data.get(CONF_HOST, "") for entry in entries(protocol.integration)
        }
        if here & await _async_addresses(hass, written)
    }
    # One may have left while the addresses were looked for.
    return next(
        (
            entry
            for entry in entries(protocol.integration)
            if entry.data.get(CONF_HOST, "") in same
        ),
        None,
    )


async def _async_addresses(hass: HomeAssistant, host: str) -> set[str]:
    """Return the addresses of a camera, however the user wrote where it is."""
    try:
        found = await hass.loop.getaddrinfo(host, None)
    except OSError, UnicodeError:
        return {host}
    return {where[0] for *_, where in found}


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
        # The next start looks again at the others.
        is_persistent=why in FOR_GOOD,
        severity=ir.IssueSeverity.WARNING,
        translation_key=why,
        translation_placeholders={
            "name": camera.title,
            "brand": protocol.brand,
            "integration": protocol.integration_name,
            "marketplace": "https://my.home-assistant.io/redirect/hacs_repository/"
            f"?owner={owner}&repository={repository}&category=integration",
            "by_hand": f"https://github.com/{protocol.repository}#install",
            "open": f"/config/integrations/integration/{protocol.integration}",
            "add": f"/config/integrations/dashboard/add?domain={protocol.integration}",
        },
    )
