"""What Easy Cameras knows of a camera, and how it leaves."""

from collections.abc import Mapping
from contextlib import suppress
from typing import Any

from homeassistant.components.switch import DOMAIN as SWITCH
from homeassistant.config_entries import (
    ConfigEntry,
    ConfigSubentry,
    UnknownEntry,
)
from homeassistant.const import (
    ATTR_ENTITY_ID,
    SERVICE_TURN_OFF,
    SERVICE_TURN_ON,
    STATE_UNAVAILABLE,
)
from homeassistant.core import Context, HomeAssistant
from homeassistant.exceptions import HomeAssistantError, ServiceValidationError
from homeassistant.helpers import device_registry as dr
from homeassistant.helpers import entity_registry as er
from homeassistant.helpers.issue_registry import (
    IssueSeverity,
    async_create_issue,
    async_delete_issue,
)

from . import frigate, onvif
from .const import (
    CONF_FRIGATE,
    CONF_FRIGATE_IS_OURS,
    CONF_ONVIF,
    CONF_ONVIF_IS_OURS,
    CONF_STREAMS,
    DOMAIN,
    CannotAdd,
)
from .discovery import async_describe, async_is_open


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


def best_picture(
    hass: HomeAssistant, data: Mapping[str, Any], watched: bool
) -> str | None:
    """Return the entity to show: Frigate's while it looks, it spares the camera."""
    camera = data[CONF_FRIGATE]
    if watched and camera and (entry := frigate.connected(hass)):
        entity = frigate.camera_entity(hass, entry, camera)
        state = hass.states.get(entity) if entity else None
        if state and state.state != STATE_UNAVAILABLE:
            return entity
    return onvif.camera_entity(hass, data[CONF_ONVIF])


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
    async_delete_issue(hass, DOMAIN, f"restart_frigate_{camera.subentry_id}")
    # Home Assistant would hide them again, whoever adds them back.
    _show_both(hass, camera.data)
    if camera.data[CONF_FRIGATE_IS_OURS] and (entry := frigate.connected(hass)):
        try:
            await frigate.async_remove(hass, entry, camera.data[CONF_FRIGATE])
        except CannotAdd as err:
            async_create_issue(
                hass,
                DOMAIN,
                f"still_in_frigate_{camera.subentry_id}",
                is_fixable=False,
                is_persistent=False,
                severity=IssueSeverity.WARNING,
                translation_key=frigate.told(err.reason, "still_in_frigate"),
                translation_placeholders={
                    "name": camera.title,
                    "camera": camera.data[CONF_FRIGATE],
                },
            )
    if camera.data[CONF_ONVIF_IS_OURS]:
        await async_remove_entry(hass, camera.data[CONF_ONVIF])


async def async_remove_entry(hass: HomeAssistant, entry_id: str) -> None:
    """Remove a camera from Home Assistant, unless the user already did."""
    with suppress(UnknownEntry):
        await hass.config_entries.async_remove(entry_id)


async def async_look_for(
    hass: HomeAssistant, camera: ConfigSubentry, kinds: list[str], context: Context
) -> None:
    """Have Frigate look for something else on a camera, or leave it alone."""

    async def switch(service: str) -> None:
        # Ours: it knows all there is to do, and says it.
        entity = er.async_get(hass).async_get_entity_id(
            SWITCH, DOMAIN, camera.subentry_id
        )
        await hass.services.async_call(
            SWITCH, service, {ATTR_ENTITY_ID: entity}, blocking=True, context=context
        )

    if not kinds:
        await switch(SERVICE_TURN_OFF)
    try:
        server, name = frigate.running(hass), camera.data[CONF_FRIGATE]
        before = await frigate.async_watches(hass, server, name)
        await frigate.async_look_for(hass, server, name, kinds)
    except CannotAdd as err:
        raise HomeAssistantError(
            translation_domain=DOMAIN,
            translation_key=frigate.told(err.reason, "choice_not_changed"),
            translation_placeholders={"name": camera.title},
        ) from err
    # One the user paused stays so.
    if kinds and not before.looks_for:
        await switch(SERVICE_TURN_ON)
    _show_one(hass, camera.data, bool(kinds))


async def async_send_to_frigate(
    hass: HomeAssistant, entry: ConfigEntry, looks_for: list[str]
) -> None:
    """Give Frigate the cameras it does not have yet, and what to look for there."""
    if (server := frigate.connected(hass)) is None:
        raise ServiceValidationError(
            translation_domain=DOMAIN, translation_key="no_frigate"
        )
    failed = None
    for camera in list(entry.subentries.values()):
        if camera.data[CONF_FRIGATE]:
            continue
        try:
            data = await async_completed(hass, camera.data)
            streams = await onvif.async_streams(
                hass, data[CONF_ONVIF], data.get(CONF_STREAMS)
            )
            name, is_ours = await frigate.async_add(
                hass, server, camera.title, streams, looks_for
            )
        except CannotAdd as err:
            # The other cameras still go.
            failed = failed or (camera.title, err.reason)
            continue
        data |= {CONF_FRIGATE: name, CONF_FRIGATE_IS_OURS: is_ours}
        hass.config_entries.async_update_subentry(entry, camera, data=data)
        share(hass, data, camera.title, looks_for)
    if failed:
        name, reason = failed
        raise HomeAssistantError(
            translation_domain=DOMAIN,
            translation_key=frigate.told(reason, f"not_sent_{reason}"),
            translation_placeholders={"name": name},
        )
