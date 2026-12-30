"""What Easy Cameras knows of a camera, and how it leaves."""

import asyncio
from collections.abc import Mapping
from contextlib import suppress
from dataclasses import replace
from typing import Any

from homeassistant.config_entries import (
    ConfigEntry,
    ConfigSubentry,
    UnknownEntry,
)
from homeassistant.core import HomeAssistant, callback
from homeassistant.exceptions import HomeAssistantError, ServiceValidationError
from homeassistant.helpers import device_registry as dr
from homeassistant.helpers import entity_registry as er
from homeassistant.helpers import issue_registry as ir
from homeassistant.helpers.issue_registry import (
    IssueEntry,
    IssueSeverity,
    async_create_issue,
    async_delete_issue,
)
from homeassistant.util.hass_dict import HassKey
from yarl import URL

from . import frigate, onvif
from .const import (
    CONF_FRIGATE,
    CONF_FRIGATE_IS_OURS,
    CONF_LEFT,
    CONF_ONVIF,
    CONF_ONVIF_IS_OURS,
    CONF_STREAMS,
    CONF_TURNED_BY,
    CONF_TURNED_BY_IS_OURS,
    DOMAIN,
    CannotAdd,
)
from .discovery import async_describe, async_is_open

# Held while cameras go to Frigate.
SENDING: HassKey[asyncio.Lock] = HassKey(f"{DOMAIN}_sending")
# And while Frigate gives back those it was not to keep.
TAKING_BACK: HassKey[asyncio.Lock] = HassKey(f"{DOMAIN}_taking_back")

# The notices that offer to restart Frigate, one for each camera that needs it.
RESTART_FRIGATE = "restart_frigate"

# Frigate's clock gives its start to the second, and a restart takes longer.
RESTART_SECONDS = 5

# How long Frigate has to come back before we tell to look at it: a slow computer takes
# a minute.
BACK_SECONDS = 120

# One asked as it stops may never answer: then it is asked again.
LOOK_SECONDS = 5

# The last restart of Frigate, the same for everyone who asks while it is under way.
RESTART: HassKey[asyncio.Task[str | None]] = HassKey(f"{DOMAIN}_restart")


def address(hass: HomeAssistant, data: Mapping[str, Any]) -> tuple[str, int] | None:
    """Return where the camera answers."""
    if entry := hass.config_entries.async_get_entry(data[CONF_ONVIF]):
        return entry.data["host"], entry.data["port"]
    return None


async def async_completed(
    hass: HomeAssistant, data: Mapping[str, Any]
) -> dict[str, Any]:
    """Return what is kept of a camera that answers.

    With what it says of itself, asked now if it did not say or was never asked.
    """
    where = address(hass, data)
    if where is None or not await async_is_open(*where):
        raise CannotAdd("cannot_connect")
    if CONF_STREAMS in data:
        return dict(data)
    account = await onvif.async_account(hass, data[CONF_ONVIF])
    return dict(data) | await async_describe(*where, *account)


async def async_describe_all(hass: HomeAssistant) -> list[str]:
    """Ask the cameras that did not say it what they show: return who still does not."""
    silent = []
    for entry in hass.config_entries.async_entries(DOMAIN):
        for camera in undescribed(entry):
            try:
                data = await async_completed(hass, camera.data)
            except CannotAdd:
                data = {}
            if CONF_STREAMS in data:
                hass.config_entries.async_update_subentry(entry, camera, data=data)
            else:
                silent.append(camera.title)
    return silent


def undescribed(entry: ConfigEntry) -> list[ConfigSubentry]:
    """Return the cameras that did not say where their video is, or were not asked."""
    return [
        camera
        for camera in entry.subentries.values()
        if CONF_STREAMS not in camera.data
    ]


def label(
    hass: HomeAssistant,
    data: Mapping[str, Any],
    name: str,
    looks_for: list[str],
    **room: str | None,
) -> None:
    """Give a camera we added the user's name and room."""
    if data[CONF_ONVIF_IS_OURS]:
        devices = dr.async_get(hass)
        for device in dr.async_entries_for_config_entry(devices, data[CONF_ONVIF]):
            devices.async_update_device(device.id, name_by_user=name, **room)
        if entity := onvif.camera_entity(hass, data[CONF_ONVIF]):
            # Home Assistant puts the device's name before it.
            er.async_get(hass).async_update_entity(entity, name="")
    share(hass, data, name, looks_for, **room)


def share(
    hass: HomeAssistant,
    data: Mapping[str, Any],
    name: str,
    looks_for: list[str],
    **room: str | None,
) -> None:
    """Name what Frigate made for a camera, and keep a single picture."""
    if not data[CONF_FRIGATE]:
        return
    _show_one(hass, data, bool(looks_for))
    server = frigate.connected(hass) if data[CONF_FRIGATE_IS_OURS] else None
    if server and (device := frigate.device_id(hass, server, data[CONF_FRIGATE])):
        dr.async_get(hass).async_update_device(device, name_by_user=name, **room)


def _show_one(hass: HomeAssistant, data: Mapping[str, Any], looks: bool) -> None:
    """Show the picture Frigate gives, unless it leaves the camera alone."""
    looks = looks or not data[CONF_FRIGATE_IS_OURS]
    own, frigates = _pictures(hass, data)
    _hide(hass, own, hidden=looks)
    _hide(hass, frigates, hidden=not looks)


def _show_both(hass: HomeAssistant, data: Mapping[str, Any]) -> None:
    """Show again what we hid."""
    for picture in _pictures(hass, data):
        _hide(hass, picture, hidden=False)


def _pictures(
    hass: HomeAssistant, data: Mapping[str, Any]
) -> tuple[str | None, str | None]:
    """Return the camera's own picture and Frigate's, where we made them."""
    own = onvif.camera_entity(hass, data[CONF_ONVIF])
    server = frigate.connected(hass) if data[CONF_FRIGATE_IS_OURS] else None
    return (
        own if data[CONF_ONVIF_IS_OURS] else None,
        frigate.camera_entity(hass, server, data[CONF_FRIGATE]) if server else None,
    )


def _hide(hass: HomeAssistant, picture: str | None, *, hidden: bool) -> None:
    """Hide a picture, or show it again, unless the user hid it."""
    entities, ours = er.async_get(hass), er.RegistryEntryHider.INTEGRATION
    if picture and entities.async_get(picture).hidden_by in (None, ours):
        entities.async_update_entity(picture, hidden_by=ours if hidden else None)


def show_again(hass: HomeAssistant, entry: ConfigEntry) -> None:
    """Show all we hid, as Home Assistant's `switch_as_x` does when it leaves."""
    for camera in entry.subentries.values():
        _show_both(hass, camera.data)


def name_once(hass: HomeAssistant, entry: ConfigEntry) -> None:
    """Take back the second name an earlier version gave to a camera."""
    entities = er.async_get(hass)
    for camera in entry.subentries.values():
        if not camera.data[CONF_ONVIF_IS_OURS]:
            continue
        entity = onvif.camera_entity(hass, camera.data[CONF_ONVIF])
        if entity and entities.async_get(entity).name == camera.title:
            entities.async_update_entity(entity, name="")


async def async_remove(hass: HomeAssistant, camera: ConfigSubentry) -> None:
    """Remove what we added for a camera, and nothing else."""
    async_delete_issue(hass, DOMAIN, f"{RESTART_FRIGATE}_{camera.subentry_id}")
    async_delete_issue(hass, DOMAIN, f"no_arrows_{camera.subentry_id}")
    # Home Assistant would hide them again, whoever adds them back.
    _show_both(hass, camera.data)
    if camera.data[CONF_FRIGATE_IS_OURS] and (entry := frigate.connected(hass)):
        try:
            await frigate.async_remove(hass, entry, camera.data[CONF_FRIGATE])
        except CannotAdd as err:
            name, key = camera.data[CONF_FRIGATE], camera.subentry_id
            _tell_still_there(hass, err, camera.title, name, key)
    if camera.data.get(CONF_TURNED_BY_IS_OURS):
        await async_remove_entry(hass, camera.data[CONF_TURNED_BY])
    if camera.data[CONF_ONVIF_IS_OURS]:
        await async_remove_entry(hass, camera.data[CONF_ONVIF])


@callback
def _tell_still_there(
    hass: HomeAssistant, err: CannotAdd, name: str, camera: str, key: str
) -> None:
    """Say that a camera that left Home Assistant is to be removed in Frigate."""
    async_create_issue(
        hass,
        DOMAIN,
        f"still_in_frigate_{key}",
        is_fixable=False,
        is_persistent=False,
        severity=IssueSeverity.WARNING,
        translation_key=frigate.told(err.reason, "still_in_frigate"),
        translation_placeholders={"name": name, "camera": camera},
    )


@callback
def remember_left(
    hass: HomeAssistant, entry: ConfigEntry, camera: str, name: str, stream: str
) -> None:
    """Keep that Frigate may have a camera it was not to keep, until it is out."""
    left = {"name": name, "host": URL(stream).host or ""}
    _keep_left(hass, entry, entry.data.get(CONF_LEFT, {}) | {camera: left})


@callback
def _keep_left(
    hass: HomeAssistant, entry: ConfigEntry, left: Mapping[str, Any]
) -> None:
    hass.config_entries.async_update_entry(entry, data=entry.data | {CONF_LEFT: left})


async def async_take_back(hass: HomeAssistant, entry: ConfigEntry) -> None:
    """Take out of Frigate what it was not to keep: added again, it would be its own."""
    async with hass.data.setdefault(TAKING_BACK, asyncio.Lock()):
        for camera, about in entry.data.get(CONF_LEFT, {}).items():
            server = frigate.running(hass)
            await frigate.async_take_back(hass, server, camera, about["host"])
            left = entry.data[CONF_LEFT]
            _keep_left(hass, entry, {key: left[key] for key in left if key != camera})
            async_delete_issue(hass, DOMAIN, f"left_in_frigate_{camera}")


async def async_leave(hass: HomeAssistant, entry: ConfigEntry) -> None:
    """Take it out a last time, or say that it is still there."""
    for camera, about in entry.data.get(CONF_LEFT, {}).items():
        try:
            server = frigate.running(hass)
            await frigate.async_take_back(hass, server, camera, about["host"])
        except CannotAdd as err:
            _tell_still_there(hass, err, about["name"], camera, camera)
        async_delete_issue(hass, DOMAIN, f"left_in_frigate_{camera}")


async def async_remove_entry(hass: HomeAssistant, entry_id: str) -> None:
    """Remove a camera from Home Assistant, unless the user already did."""
    with suppress(UnknownEntry):
        await hass.config_entries.async_remove(entry_id)


async def async_record(
    hass: HomeAssistant, camera: ConfigSubentry, *, is_admin: bool
) -> None:
    """Have Frigate record a camera, and say when it must restart for all of it."""
    server, name = frigate.running(hass), camera.data[CONF_FRIGATE]
    # Said before the rest: what was written stays, even if the rest fails.
    if started := await frigate.async_keep(hass, server, name, is_admin):
        key = f"{RESTART_FRIGATE}_{camera.subentry_id}"
        _offer_to_restart(hass, key, started, {"name": camera.title})
    await frigate.async_record(hass, server, name, on=True)


@callback
def _offer_to_restart(
    hass: HomeAssistant, key: str, started: int, about: dict[str, str] | None
) -> None:
    async_create_issue(
        hass,
        DOMAIN,
        key,
        data={"started": started},
        is_fixable=True,
        is_persistent=True,
        severity=IssueSeverity.WARNING,
        translation_key=RESTART_FRIGATE,
        translation_placeholders=about,
    )


async def async_see_restart(hass: HomeAssistant) -> None:
    """Take back every notice that offers to restart Frigate, once it did."""
    if not (offers := _restarts_offered(hass)):
        return
    for notice in offers:
        if not notice.is_fixable:
            # An earlier version told to restart it, and offered nothing.
            started, about = notice.data["started"], notice.translation_placeholders
            _offer_to_restart(hass, notice.issue_id, started, about)
    now = await frigate.async_started(hass, frigate.running(hass))
    for notice in _restarts_offered(hass):
        if now - notice.data["started"] > RESTART_SECONDS:
            async_delete_issue(hass, DOMAIN, notice.issue_id)


@callback
def is_restarting(hass: HomeAssistant) -> bool:
    """Whether Frigate is restarting because someone agreed to it."""
    return RESTART in hass.data and not hass.data[RESTART].done()


async def async_restart_frigate(hass: HomeAssistant) -> str | None:
    """Restart Frigate, once for all who ask: return why it is not back, if so."""
    if not is_restarting(hass):
        hass.data[RESTART] = hass.async_create_background_task(
            _async_restart(hass), f"{DOMAIN} restarts Frigate"
        )
    # Who no longer waits does not end it.
    return await asyncio.shield(hass.data[RESTART])


async def _async_restart(hass: HomeAssistant) -> str | None:
    try:
        # It may have restarted since it was offered.
        await async_see_restart(hass)
        if not _restarts_offered(hass):
            return None
        before = await frigate.async_started(hass, frigate.running(hass))
        await frigate.async_restart(hass, frigate.running(hass))
    except CannotAdd as err:
        return frigate.told(err.reason, "no_answer")
    with suppress(TimeoutError):
        async with asyncio.timeout(BACK_SECONDS):
            while True:
                await asyncio.sleep(1)
                with suppress(CannotAdd, TimeoutError):
                    async with asyncio.timeout(LOOK_SECONDS):
                        now = await frigate.async_started(hass, frigate.running(hass))
                        if now - before > RESTART_SECONDS:
                            await async_see_restart(hass)
                            return None
    return "not_back"


def _restarts_offered(hass: HomeAssistant) -> list[IssueEntry]:
    return [
        notice
        for entry in hass.config_entries.async_entries(DOMAIN)
        for camera in entry.subentries
        if (
            notice := ir.async_get(hass).async_get_issue(
                DOMAIN, f"{RESTART_FRIGATE}_{camera}"
            )
        )
    ]


async def async_look_for(
    hass: HomeAssistant, camera: ConfigSubentry, kinds: list[str]
) -> None:
    """Have Frigate look for something else on a camera, or leave it alone.

    Another command that comes meanwhile takes over: what Frigate did not do yet is
    then no failure.
    """
    name, has, failure = camera.data[CONF_FRIGATE], None, None
    async with frigate.async_command(hass, name) as is_newest:
        try:
            server = frigate.running(hass)
            begins = await frigate.async_choose(hass, server, name, kinds)
            has = kinds
            await frigate.async_look_for(hass, server, name, kinds, begins, is_newest)
            if begins and is_newest():
                await async_record(hass, camera, is_admin=True)
        except CannotAdd as err:
            failure = err
    if failure is None:
        # Our switch asks Frigate again then.
        await frigate.async_show_change(hass)
    is_written = has is not None
    # Frigate may have more of it than it said, or something newer.
    with suppress(CannotAdd):
        watch = await frigate.async_watches(hass, frigate.running(hass), name)
        has = watch.looks_for
    if has is not None:
        _show_one(hass, camera.data, bool(has))
    if failure is None:
        return
    is_kept = has == kinds or (is_written and not is_newest())
    if is_kept:
        frigate.show_change(hass)
    raise HomeAssistantError(
        translation_domain=DOMAIN,
        translation_key=frigate.told(
            failure.reason, "choice_not_followed" if is_kept else "choice_not_changed"
        ),
        translation_placeholders={"name": camera.title},
    ) from failure


async def async_send_to_frigate(
    hass: HomeAssistant, entry: ConfigEntry, looks_for: list[str]
) -> tuple[list[ServiceValidationError], list[HomeAssistantError]]:
    """Give Frigate the cameras it does not have yet, and what to look for there.

    Return what to tell of those it had, which it goes on using as it did, and of
    those it did not take.
    """
    if (server := frigate.connected(hass)) is None:
        raise ServiceValidationError(
            translation_domain=DOMAIN, translation_key="no_frigate"
        )
    sending = hass.data.setdefault(SENDING, asyncio.Lock())
    if sending.locked():
        raise ServiceValidationError(
            translation_domain=DOMAIN, translation_key="already_sending"
        )
    given, had, failed = [], [], []
    async with sending:
        for camera in list(entry.subentries.values()):
            if camera.data[CONF_FRIGATE]:
                continue
            # Home Assistant ends such a task before it stops: Frigate would keep a
            # camera that nothing says is ours.
            giving = hass.async_create_task(
                _async_give(hass, entry, server, camera, looks_for)
            )
            about = {"name": camera.title}
            try:
                data = await asyncio.shield(giving)
            except CannotAdd as err:
                # The other cameras still go.
                failed.append(
                    HomeAssistantError(
                        translation_domain=DOMAIN,
                        translation_key="not_sent_left"
                        if err.left
                        else frigate.told(err.reason, f"not_sent_{err.reason}"),
                        translation_placeholders=about,
                    )
                )
                continue
            if data is None:
                continue
            given.append((camera, data))
            if not data[CONF_FRIGATE_IS_OURS]:
                had.append(
                    ServiceValidationError(
                        translation_domain=DOMAIN,
                        translation_key="frigate_had_it",
                        translation_placeholders=about,
                    )
                )
        if len(given) > len(had):
            await frigate.async_show_change(hass)
        for camera, data in given:
            if camera.subentry_id in entry.subentries:
                share(hass, data, camera.title, looks_for)
    return had, failed


async def _async_give(
    hass: HomeAssistant,
    entry: ConfigEntry,
    server: ConfigEntry,
    camera: ConfigSubentry,
    looks_for: list[str],
) -> dict[str, Any] | None:
    """Give a camera to Frigate, and keep that it is ours. Not if it left meanwhile."""
    try:
        await async_take_back(hass, entry)
        data = await async_completed(hass, camera.data)
        streams = await onvif.async_streams(
            hass, data[CONF_ONVIF], data.get(CONF_STREAMS)
        )
        name, is_ours = await frigate.async_add(
            hass, server, camera.title, streams, looks_for
        )
    except CannotAdd as err:
        if err.left:
            remember_left(hass, entry, err.left, camera.title, streams[0])
        if camera.subentry_id not in entry.subentries:
            return None
        raise
    data |= {CONF_FRIGATE: name, CONF_FRIGATE_IS_OURS: is_ours}
    if camera.subentry_id not in entry.subentries:
        await async_remove(hass, replace(camera, data=data))
        return None
    hass.config_entries.async_update_subentry(entry, camera, data=data)
    return data
