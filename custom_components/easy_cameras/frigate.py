"""Give a camera to Frigate, through the integration that already knows it."""

from collections.abc import Callable
from contextlib import suppress
from datetime import datetime
import logging
import re
from typing import Any
from urllib.parse import quote

from aiohttp import ClientTimeout
from homeassistant.config_entries import (
    SIGNAL_CONFIG_ENTRY_CHANGED,
    ConfigEntry,
    ConfigEntryChange,
    ConfigEntryState,
)
from homeassistant.core import CALLBACK_TYPE, HomeAssistant, callback
from homeassistant.helpers import device_registry as dr
from homeassistant.helpers import entity_registry as er
from homeassistant.helpers.aiohttp_client import async_get_clientsession
from homeassistant.helpers.dispatcher import async_dispatcher_connect
from homeassistant.util import slugify
from homeassistant.util.dt import utc_from_timestamp
from yarl import URL

from .const import LOGGER, CannotAdd

FRIGATE = "frigate"

# Frigate looks at the camera before it accepts it.
ANSWER_SECONDS = 60

# Frigate answers from a copy that can be 5 seconds old, unless asked this way.
FRESH = {"X-Cache-Bypass": "1"}


def connected(hass: HomeAssistant) -> ConfigEntry | None:
    """Return the Frigate that Home Assistant uses, if there is one."""
    return next(
        iter(
            hass.config_entries.async_entries(
                FRIGATE, include_ignore=False, include_disabled=False
            )
        ),
        None,
    )


def running(hass: HomeAssistant) -> ConfigEntry:
    """Return the Frigate that Home Assistant uses, which must be there."""
    if (entry := connected(hass)) is None:
        raise CannotAdd("frigate")
    return entry


@callback
def async_when_started(hass: HomeAssistant, tell: Callable[[], None]) -> CALLBACK_TYPE:
    """Tell each time Frigate's integration has started: it answers from then on."""

    @callback
    def changed(change: ConfigEntryChange, entry: ConfigEntry) -> None:
        if entry.domain == FRIGATE and entry.state is ConfigEntryState.LOADED:
            tell()

    return async_dispatcher_connect(hass, SIGNAL_CONFIG_ENTRY_CHANGED, changed)


async def async_add(
    hass: HomeAssistant, entry: ConfigEntry, name: str, streams: list[str]
) -> tuple[str, bool]:
    """Add a camera, and return its name in Frigate with whether it is new there."""
    config = await _async_ask(hass, entry, "get", "config")
    if known := _known_as(config, URL(streams[0]).host or ""):
        return known, False

    camera = _free_name(config, name)
    relays = dict(zip((camera, f"{camera}_light"), streams, strict=False))
    roles = [["record"], ["detect"]] if len(relays) == 2 else [["record", "detect"]]
    try:
        # Frigate reads the camera once, and shares its video with everyone else.
        for relay, stream in relays.items():
            await _async_ask(hass, entry, "put", f"go2rtc/streams/{relay}", src=stream)
        await _async_change(
            hass,
            entry,
            f"config/cameras/{camera}/add",
            {
                "go2rtc": {"streams": {name: [src] for name, src in relays.items()}},
                "cameras": {
                    camera: {
                        "friendly_name": name,
                        "ffmpeg": {
                            "inputs": [
                                {
                                    "path": f"rtsp://127.0.0.1:8554/{relay}",
                                    "input_args": "preset-rtsp-restream",
                                    "roles": roles,
                                }
                                for relay, roles in zip(relays, roles, strict=True)
                            ]
                        },
                        "detect": {"enabled": True},
                        # Only what Frigate sees, for as long as it keeps by itself.
                        "record": {"enabled": True},
                        "snapshots": {"enabled": True},
                    }
                },
            },
        )
    except CannotAdd:
        await _async_forget_relays(hass, entry, relays)
        raise
    # Said once more: Frigate remembers what a camera of that name was last asked,
    # and its own switches show a camera that records as off.
    with suppress(CannotAdd):
        for kept in ("enabled", "recordings", "snapshots"):
            await _async_set(hass, entry, camera, kept, on=True)
    await hass.config_entries.async_reload(entry.entry_id)
    return camera, True


async def async_remove(hass: HomeAssistant, entry: ConfigEntry, camera: str) -> None:
    """Remove a camera. Frigate keeps its recordings as long as it is set to."""
    config = await _async_ask(hass, entry, "get", "config")
    if camera not in config["cameras"]:
        return
    relays = [
        relay
        for relay in (camera, f"{camera}_light")
        if relay in (config.get("go2rtc", {}).get("streams") or {})
    ]
    # An empty value is how Frigate's API removes something.
    await _async_change(
        hass,
        entry,
        f"config/cameras/{camera}/remove",
        {
            "cameras": {camera: ""},
            "go2rtc": {"streams": dict.fromkeys(relays, "")},
        },
    )
    await _async_forget_relays(hass, entry, relays)
    await hass.config_entries.async_reload(entry.entry_id)


async def async_watches(
    hass: HomeAssistant, entry: ConfigEntry, camera: str
) -> tuple[bool, bool]:
    """Return whether Frigate looks at a camera, and whether it records it."""
    config = await _async_ask(hass, entry, "get", "config", quietly=True)
    if (found := config["cameras"].get(camera)) is None:
        raise CannotAdd("frigate")
    return found["enabled"], found["enabled"] and found["record"]["enabled"]


async def async_keep(
    hass: HomeAssistant, entry: ConfigEntry, camera: str
) -> int | None:
    """Write that Frigate keeps what a camera sees: our first version did not.

    Return when Frigate started, if it must start again to keep photos and clips.
    """
    config = await _async_ask(hass, entry, "get", "config")
    if (found := config["cameras"].get(camera)) is None:
        raise CannotAdd("frigate")
    # Frigate refuses to record without.
    if found["record"]["enabled_in_config"]:
        return None
    started = await async_started(hass, entry)
    # The recording last: if anything fails before, the next press starts again.
    for kept in ("snapshots", "record"):
        await _async_write(
            hass,
            entry,
            f"config/cameras/{camera}/{kept}",
            {"cameras": {camera: {kept: {"enabled": True}}}},
        )
        if kept == "snapshots":
            await _async_set(hass, entry, camera, kept, on=True)
    return started


async def async_record(
    hass: HomeAssistant, entry: ConfigEntry, camera: str, on: bool
) -> None:
    """Make Frigate look at a camera and record it, or leave it alone."""
    # With its recording alone off, Frigate goes on keeping photos of people.
    for asked in ("recordings", "enabled") if on else ("enabled",):
        await _async_set(hass, entry, camera, asked, on=on)
    # Frigate answers that all went well even when it refused.
    watched, recorded = await async_watches(hass, entry, camera)
    if (recorded if on else watched) is not on:
        raise CannotAdd("frigate")


async def async_started(hass: HomeAssistant, entry: ConfigEntry) -> int:
    """Return when Frigate started, by its own clock."""
    service = (await _async_ask(hass, entry, "get", "stats", quietly=True))["service"]
    return service["last_updated"] - service["uptime"]


async def async_last_person(
    hass: HomeAssistant, entry: ConfigEntry, camera: str
) -> datetime | None:
    """Return when Frigate last saw a person come in front of a camera."""
    seen = await _async_ask(
        hass,
        entry,
        "get",
        "events",
        quietly=True,
        cameras=camera,
        labels="person",
        limit="1",
    )
    return utc_from_timestamp(seen[0]["start_time"]) if seen else None


def camera_entity(hass: HomeAssistant, entry: ConfigEntry, camera: str) -> str | None:
    """Return Frigate's picture of a camera."""
    return _entity(hass, "camera", f"{entry.entry_id}:camera:{camera}")


def person_entity(hass: HomeAssistant, entry: ConfigEntry, camera: str) -> str | None:
    """Return Frigate's picture of the last person a camera saw."""
    return _entity(
        hass, "image", f"{entry.entry_id}:image_best_snapshot:{camera}_person"
    )


def person_sensor(hass: HomeAssistant, picture: str) -> str | None:
    """Return what says that a camera sees a person, from Frigate's picture of it.

    Fail for a picture of Frigate's with nothing that says so.
    """
    seen = er.async_get(hass).async_get(picture)
    if seen is None or (seen.platform, seen.domain) != (FRIGATE, "camera"):
        return None
    camera = seen.unique_id.rpartition(":")[2]
    sensor = _entity(
        hass,
        "binary_sensor",
        f"{seen.config_entry_id}:occupancy_sensor:{camera}_person",
    )
    if sensor is None:
        raise LookupError(picture)
    return sensor


def _entity(hass: HomeAssistant, kind: str, name: str) -> str | None:
    """Find what Frigate's integration made, by the name it gives it for good."""
    found = er.async_get(hass).async_get_entity_id(kind, FRIGATE, name)
    if found is None:
        # Not made yet, not for this camera, or named another way from now on.
        LOGGER.debug("Frigate's integration has no %s called %s", kind, name)
    return found


def clips(hass: HomeAssistant, entry: ConfigEntry, camera: str) -> str | None:
    """Return where Home Assistant lists the clips Frigate keeps of a camera."""
    if entry.state is not ConfigEntryState.LOADED:
        return None
    try:
        server = hass.data[FRIGATE][entry.entry_id]["config"]["mqtt"]["client_id"]
    except KeyError, TypeError:
        LOGGER.warning("Frigate's integration no longer says where its clips are")
        return None
    # Frigate's integration reads there a name, two dates, then the camera.
    media = (
        f"media-source://{FRIGATE}/{server}/event-search/clips/.{camera}///{camera}//"
    )
    return "/media-browser/browser/" + quote(f"video,{media}", safe="")


def device_id(hass: HomeAssistant, entry: ConfigEntry, camera: str) -> str | None:
    """Return Frigate's device for a camera."""
    return next(
        (
            device.id
            for device in dr.async_entries_for_config_entry(
                dr.async_get(hass), entry.entry_id
            )
            if (FRIGATE, f"{entry.entry_id}:{camera}") in device.identifiers
        ),
        None,
    )


def _known_as(config: dict[str, Any], host: str) -> str | None:
    """Return the camera that already reads from an address."""
    relays = config.get("go2rtc", {}).get("streams") or {}
    from_host = re.compile(rf"[/@]{re.escape(host)}(?![\w.-])")
    for name, camera in config["cameras"].items():
        for stream in camera["ffmpeg"]["inputs"]:
            sources = [stream["path"], relays.get(stream["path"].rpartition("/")[2])]
            if from_host.search(str(sources)):
                return name
    return None


def _free_name(config: dict[str, Any], name: str) -> str:
    """Return a name Frigate accepts, that no other camera has."""
    wanted = slugify(name)
    # Frigate takes a name made of digits for a position in a list.
    if not wanted[:1].isalpha():
        wanted = f"camera_{wanted}"
    taken = config["cameras"].keys() | (config.get("go2rtc", {}).get("streams") or {})
    free, number = wanted, 2
    while free in taken or f"{free}_light" in taken:
        free, number = f"{wanted}_{number}", number + 1
    return free


async def _async_change(
    hass: HomeAssistant, entry: ConfigEntry, topic: str, changes: dict[str, Any]
) -> None:
    """Change Frigate's configuration, before its integration reads it again."""
    await _async_write(hass, entry, topic, changes)
    # Renew that copy.
    await _async_ask(hass, entry, "get", "config")


async def _async_write(
    hass: HomeAssistant, entry: ConfigEntry, topic: str, changes: dict[str, Any]
) -> None:
    """Change Frigate's configuration, without a restart."""
    await _async_ask(
        hass,
        entry,
        "put",
        "config/set",
        body={"requires_restart": 0, "update_topic": topic, "config_data": changes},
    )


async def _async_set(
    hass: HomeAssistant, entry: ConfigEntry, camera: str, what: str, *, on: bool
) -> None:
    """Switch a part of a camera, in a way Frigate remembers and tells others."""
    await _async_ask(
        hass,
        entry,
        "put",
        f"camera/{camera}/set/{what}",
        body={"value": "ON" if on else "OFF"},
    )


async def _async_forget_relays(
    hass: HomeAssistant, entry: ConfigEntry, relays: Any
) -> None:
    for relay in relays:
        try:
            await _async_ask(hass, entry, "delete", f"go2rtc/streams/{relay}")
        except CannotAdd:
            LOGGER.debug("Frigate still relays %s until it restarts", relay)


async def _async_ask(
    hass: HomeAssistant,
    entry: ConfigEntry,
    method: str,
    path: str,
    body: dict[str, Any] | None = None,
    quietly: bool = False,
    **query: str,
) -> Any:
    """Ask Frigate, signed in the way its integration is.

    A stream's address holds the camera's password: nothing of the request or of
    its failure is logged, but what was asked: quietly when it is asked often.
    """
    if entry.state is not ConfigEntryState.LOADED:
        raise CannotAdd("frigate")
    try:
        client = hass.data[FRIGATE][entry.entry_id]["client"]
        async with async_get_clientsession(hass).request(
            method,
            URL(entry.data["url"]) / "api" / path,
            params=query,
            json=body,
            headers=await client.get_auth_headers() | FRESH,
            ssl=client.validate_ssl,
            timeout=ClientTimeout(total=ANSWER_SECONDS),
        ) as answer:
            if answer.ok:
                return await answer.json()
            failure = f"answered {answer.status}"
    except Exception as err:  # noqa: BLE001 Another integration's code is in there.
        failure = type(err).__name__
    LOGGER.log(
        logging.DEBUG if quietly else logging.WARNING,
        "Frigate did not take %s %s: %s",
        method,
        path,
        failure,
    )
    raise CannotAdd("frigate")
