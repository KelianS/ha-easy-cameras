"""Give a camera to Frigate, through the integration that already knows it."""

import re
from typing import Any

from aiohttp import ClientTimeout
from homeassistant.config_entries import ConfigEntry, ConfigEntryState
from homeassistant.core import HomeAssistant
from homeassistant.helpers import device_registry as dr
from homeassistant.helpers import entity_registry as er
from homeassistant.helpers.aiohttp_client import async_get_clientsession
from homeassistant.util import slugify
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


def camera_entity(hass: HomeAssistant, entry: ConfigEntry, camera: str) -> str | None:
    """Return Frigate's picture of a camera."""
    return er.async_get(hass).async_get_entity_id(
        "camera", FRIGATE, f"{entry.entry_id}:camera:{camera}"
    )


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
    """Change Frigate's configuration, without a restart."""
    await _async_ask(
        hass,
        entry,
        "put",
        "config/set",
        body={"requires_restart": 0, "update_topic": topic, "config_data": changes},
    )
    # Renew that copy: Frigate's integration is about to read it.
    await _async_ask(hass, entry, "get", "config")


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
    **query: str,
) -> Any:
    """Ask Frigate, signed in the way its integration is.

    A stream's address holds the camera's password: nothing of the request or of
    its failure is logged, but what was asked.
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
    LOGGER.warning("Frigate did not take %s %s: %s", method, path, failure)
    raise CannotAdd("frigate")
