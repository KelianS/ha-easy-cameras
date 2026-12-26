"""Fill in Home Assistant's own ONVIF integration for the user."""

import asyncio
from contextlib import suppress
from typing import Any

from homeassistant.components.camera import async_get_image
from homeassistant.config_entries import SOURCE_USER, ConfigEntry, ConfigEntryState
from homeassistant.core import HomeAssistant
from homeassistant.data_entry_flow import FlowResultType, InvalidData, UnknownFlow
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers import entity_registry as er
from yarl import URL

from .const import LOGGER, CannotAdd
from .discovery import FoundCamera

ONVIF = "onvif"
START_SECONDS = 30
PICTURE_SECONDS = 20

# Under this width, Frigate has too little to recognise someone.
SMALLEST_USEFUL_WIDTH = 640


async def async_add(
    hass: HomeAssistant, camera: FoundCamera, name: str, username: str, password: str
) -> tuple[ConfigEntry, bool]:
    """Add a camera, and return it with whether it is new to Home Assistant."""
    for entry in hass.config_entries.async_entries(ONVIF):
        if (entry.data.get("host"), entry.data.get("port")) == (
            camera.host,
            camera.port,
        ):
            # The ONVIF form would write what was typed over the user's own settings.
            return entry, False
    known = {
        "auto": False,
        "name": name,
        "host": camera.host,
        "port": camera.port,
        "username": username,
        "password": password,
    }
    flows = hass.config_entries.flow
    screen = await flows.async_init(ONVIF, context={"source": SOURCE_USER})
    try:
        for step in ("user", "configure"):
            if (screen["type"], screen.get("step_id")) != (FlowResultType.FORM, step):
                raise CannotAdd("unexpected")
            # The form changes from one Home Assistant to the next: answer what it
            # asks, and stop if it asks something we do not know.
            asked = {_name(field) for field in screen["data_schema"].schema}
            if not asked <= known.keys():
                LOGGER.warning(
                    "The ONVIF integration asks for %s", asked - known.keys()
                )
                raise CannotAdd("unexpected")
            screen = await flows.async_configure(
                screen["flow_id"], {field: known[field] for field in asked}
            )
    except InvalidData as err:
        LOGGER.warning("The ONVIF integration refused our answers: %s", err)
        raise CannotAdd("unexpected") from err
    finally:
        with suppress(UnknownFlow):  # It went to its end.
            flows.async_abort(screen["flow_id"])

    if screen["type"] is FlowResultType.CREATE_ENTRY:
        return screen["result"], True
    if screen["type"] is FlowResultType.ABORT:
        if screen["reason"] == "already_configured":
            for entry in hass.config_entries.async_entries(ONVIF):
                if entry.data["host"] == camera.host:
                    return entry, False
        raise CannotAdd("no_h264" if screen["reason"] == "no_h264" else "unexpected")
    errors = set((screen["errors"] or {}).values())
    for reason in ("auth_failed", "onvif_error"):
        if reason in errors:
            raise CannotAdd(reason)
    raise CannotAdd("cannot_connect")


def _name(field: Any) -> str:
    """Return the name of a form's field, under its markers."""
    while not isinstance(field, str):
        field = field.schema
    return field


async def async_check_picture(hass: HomeAssistant, entry: ConfigEntry) -> None:
    """Make sure the camera gives a picture: some accept any password until then."""
    try:
        async with asyncio.timeout(START_SECONDS):
            while entry.state is not ConfigEntryState.LOADED:
                await asyncio.sleep(0.5)
    except TimeoutError as err:
        raise CannotAdd("cannot_connect") from err
    if not (camera := camera_entity(hass, entry.entry_id)):
        raise CannotAdd("unexpected")
    try:
        await async_get_image(hass, camera, timeout=PICTURE_SECONDS)
    except HomeAssistantError as err:
        raise CannotAdd("no_picture") from err


def camera_entity(hass: HomeAssistant, entry_id: str) -> str | None:
    """Return the camera's largest picture: the only one the integration turns on."""
    return next(
        (
            entity.entity_id
            for entity in er.async_entries_for_config_entry(
                er.async_get(hass), entry_id
            )
            if entity.domain == "camera" and not entity.disabled
        ),
        None,
    )


def can_turn(hass: HomeAssistant, entry_id: str) -> bool:
    """Whether the camera said that its largest picture can be turned."""
    entry = hass.config_entries.async_get_entry(entry_id)
    camera = camera_entity(hass, entry_id)
    if not entry or entry.state is not ConfigEntryState.LOADED or not camera:
        return False
    token = er.async_get(hass).async_get(camera).unique_id.rpartition("#")[2]
    # The ONVIF integration's own memory, which may change: then, no arrows.
    try:
        return any(
            profile.token == token and bool(profile.ptz and profile.ptz.continuous)
            for profile in entry.runtime_data.profiles
        )
    except AttributeError, TypeError:
        LOGGER.warning("The ONVIF integration no longer says which cameras can turn")
        return False


async def async_streams(entry: ConfigEntry) -> list[str]:
    """Return where the camera sends its largest picture, then a light one."""
    if entry.state is not ConfigEntryState.LOADED or not entry.runtime_data.profiles:
        raise CannotAdd("cannot_connect")
    device = entry.runtime_data
    by_width = sorted(
        device.profiles, key=lambda profile: profile.video.resolution.width
    )
    largest = by_width[-1]
    light = next(
        profile
        for profile in by_width
        if profile is largest or profile.video.resolution.width >= SMALLEST_USEFUL_WIDTH
    )
    streams = []
    for profile in (largest, light):
        try:
            stream = URL(await device.async_get_stream_uri(profile))
        except Exception as err:  # noqa: BLE001 Another integration's code.
            raise CannotAdd("cannot_connect") from err
        if device.username:
            stream = stream.with_user(device.username).with_password(device.password)
        if str(stream) not in streams:
            streams.append(str(stream))
    return streams
