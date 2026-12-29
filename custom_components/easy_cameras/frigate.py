"""Give a camera to Frigate, at the address the camera gave for its video."""

import asyncio
from collections.abc import AsyncGenerator, Callable, Mapping
from contextlib import asynccontextmanager, suppress
from dataclasses import dataclass, field
from datetime import datetime
from http import HTTPStatus
import logging
import math
import re
from typing import Any, NamedTuple

from aiohttp import (
    ClientConnectorCertificateError,
    ClientError,
    ClientResponse,
    ClientSession,
    ClientTimeout,
    DummyCookieJar,
)
from aiohttp.hdrs import WWW_AUTHENTICATE
from homeassistant.config_entries import (
    SIGNAL_CONFIG_ENTRY_CHANGED,
    ConfigEntry,
    ConfigEntryChange,
    ConfigEntryState,
)
from homeassistant.const import (
    CONF_PASSWORD,
    CONF_USERNAME,
    CONF_VERIFY_SSL,
    EVENT_HOMEASSISTANT_CLOSE,
)
from homeassistant.core import CALLBACK_TYPE, Event, HomeAssistant, callback
from homeassistant.core import DOMAIN as HOMEASSISTANT_DOMAIN
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers import device_registry as dr
from homeassistant.helpers import entity_registry as er
from homeassistant.helpers.aiohttp_client import async_create_clientsession
from homeassistant.helpers.dispatcher import async_dispatcher_connect
from homeassistant.util import slugify
from homeassistant.util.dt import utc_from_timestamp
from homeassistant.util.hass_dict import HassKey
from yarl import URL

from .const import CONF_FRIGATE_ACCOUNT, DOMAIN, LOGGER, CannotAdd

FRIGATE = "frigate"

# Frigate looks at the camera before it accepts it.
ANSWER_SECONDS = 60

# Frigate answers from a copy that can be 5 seconds old, unless asked this way.
FRESH = {"X-Cache-Bypass": "1"}
COPY_SECONDS = 5

# How long Frigate has to begin or stop to read a camera.
READ_SECONDS = 15

# It takes in once a second what came and went. When a camera does both at once, it
# never starts or stops another until it restarts.
SETTLE_SECONDS = 3
JSON = "application/json"

NO_ACCOUNT = {CONF_USERNAME: "", CONF_PASSWORD: "", CONF_VERIFY_SSL: True}

# Why Frigate keeps us out, until the user signs in to it in our own form.
KEPT_OUT = ("frigate_account", "frigate_certificate", "frigate_refused")

# Why it does whatever the user types: a proxy asks for an account of its own.
BEHIND_ANOTHER = "frigate_behind_another"

# Why it does not restart, though it knows the account.
NOT_ALLOWED = "frigate_not_allowed"

NOT_ADMINISTRATOR = "not_administrator"
NOTHING_CHOSEN = "nothing_chosen"
UNKNOWN_KIND = "unknown_kind"

# What most people want seen, the first in our lists and in our own words: Frigate's
# names, for those its model knows.
EVERYDAY = ("person", "car", "cat", "dog", "bird", "bicycle", "motorcycle")


def told(reason: str, otherwise: str) -> str:
    """Return what tells the user why Frigate did not do what a press asked."""
    if reason in KEPT_OUT:
        return "frigate_kept_out"
    ours = (
        BEHIND_ANOTHER,
        NOT_ALLOWED,
        NOT_ADMINISTRATOR,
        NOTHING_CHOSEN,
        UNKNOWN_KIND,
    )
    return reason if reason in ours else otherwise


class Watch(NamedTuple):
    """What Frigate does with a camera."""

    looks: bool
    records: bool
    looks_for: list[str]


@dataclass
class _Line:
    """Our own connection to Frigate, which shares nothing with its integration."""

    session: ClientSession
    signing_in: asyncio.Lock = field(default_factory=asyncio.Lock)
    changing: asyncio.Lock = field(default_factory=asyncio.Lock)
    # The reload of its integration that waits, until when, and whether Frigate's
    # figures were up to date when last seen.
    reload: asyncio.Task[None] | None = None
    deadline: float = 0
    settled: bool = True
    showing: asyncio.Lock = field(default_factory=asyncio.Lock)
    account: Mapping[str, Any] | None = None
    token: str | None = None
    refused: Mapping[str, Any] | None = None
    clips_under: str | None = None
    # When each camera last came or went.
    moved: dict[str, float] = field(default_factory=dict)
    # How many commands each camera was given, and the one that is under way.
    commands: dict[str, int] = field(default_factory=dict)
    commanding: dict[str, asyncio.Lock] = field(default_factory=dict)


LINE: HassKey[_Line] = HassKey(DOMAIN)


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


@asynccontextmanager
async def async_command(
    hass: HomeAssistant, camera: str
) -> AsyncGenerator[Callable[[], bool]]:
    """Command a camera alone, and end what the commands before still wait for.

    What is given says whether no other command came since.
    """
    line = _line(hass)
    number = line.commands[camera] = line.commands.get(camera, 0) + 1
    async with line.commanding.setdefault(camera, asyncio.Lock()):
        yield lambda: line.commands[camera] == number


async def async_kinds(
    hass: HomeAssistant, entry: ConfigEntry, stream: str | None = None
) -> list[str] | None:
    """Return what Frigate can look for, or nothing if it already has the camera."""
    config = await _async_config(hass, entry)
    if stream and _known_as(config, URL(stream).host or ""):
        return None
    return _kinds(config)


def _kinds(config: dict[str, Any]) -> list[str]:
    """List the names the running model knows, the everyday ones first."""
    known = {
        kind
        for detector in config["detectors"].values()
        for kind in detector["model"]["labelmap"].values()
    }
    everyday = [kind for kind in EVERYDAY if kind in known]
    # What it only knows as a detail of something else cannot be looked for.
    details = config["model"]["all_attributes"]
    return everyday + sorted(known.difference(everyday, details))


def _make_sure_it_knows(config: dict[str, Any], kinds: list[str]) -> None:
    """Refuse a name that Frigate would take, and never look for."""
    if not set(kinds) <= set(_kinds(config)):
        raise CannotAdd(UNKNOWN_KIND)


async def async_add(
    hass: HomeAssistant,
    entry: ConfigEntry,
    name: str,
    streams: list[str],
    looks_for: list[str],
) -> tuple[str, bool]:
    """Add a camera, and return its name in Frigate with whether it is new there."""
    config = await _async_config(hass, entry)
    if known := _known_as(config, URL(streams[0]).host or ""):
        return known, False
    _make_sure_it_knows(config, looks_for)

    camera = _free_name(config, name)
    relays = dict(zip((camera, f"{camera}_light"), streams, strict=False))
    roles = [["record"], ["detect"]] if len(relays) == 2 else [["record", "detect"]]
    settings = {
        "friendly_name": name,
        # Said even so: Frigate would start it as it last left a camera of that name.
        "enabled": True,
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
        "objects": {"track": looks_for},
        "detect": {"enabled": True},
        # Only what Frigate sees, for as long as it keeps by itself.
        "record": {"enabled": True},
        "snapshots": {"enabled": True},
    }
    changes = {
        "go2rtc": {"streams": {name: [src] for name, src in relays.items()}},
        "cameras": {camera: settings},
    }
    is_asked = False
    try:
        # Frigate reads the camera once, and shares its video with everyone else.
        for relay, stream in relays.items():
            await _async_ask(hass, entry, "put", f"go2rtc/streams/{relay}", src=stream)
        is_asked = True
        if not looks_for:
            # Then Frigate does not even read the camera. Written and switched off
            # before Frigate starts it: just after, it might not hear, and one added
            # as not enabled could never be told to begin.
            await _async_write(hass, entry, None, changes)
            await _async_set(hass, entry, camera, "enabled", on=False)
            changes = {"cameras": {camera: {"friendly_name": name}}}
        config = await _async_move(hass, entry, camera, "add", changes)
        if config["cameras"][camera]["enabled"] is not bool(looks_for):
            raise CannotAdd("frigate")
    except CannotAdd as err:
        try:
            await async_remove(hass, entry, camera)
        except CannotAdd:
            if is_asked:
                raise CannotAdd(err.reason, left=camera) from err
        await _async_forget_relays(hass, entry, relays)
        raise
    # Frigate's own switches show as off what was never switched.
    told = ("recordings", "snapshots")
    for kept in ("enabled", *told) if looks_for else told:
        with suppress(CannotAdd):
            await _async_set(hass, entry, camera, kept, on=True)
    return camera, True


async def async_take_back(
    hass: HomeAssistant, entry: ConfigEntry, camera: str, host: str
) -> None:
    """Remove a camera that was not added, unless its name is another's now."""
    config = await _async_config(hass, entry, quietly=True)
    if _known_as(config, host) == camera:
        await async_remove(hass, entry, camera)


async def async_remove(hass: HomeAssistant, entry: ConfigEntry, camera: str) -> None:
    """Remove a camera. Frigate keeps its recordings as long as it is set to."""
    async with async_command(hass, camera):
        await _async_remove(hass, entry, camera)


async def _async_remove(hass: HomeAssistant, entry: ConfigEntry, camera: str) -> None:
    config = await _async_config(hass, entry)
    if camera not in config["cameras"]:
        return
    relays = [
        relay
        for relay in (camera, f"{camera}_light")
        if relay in (config.get("go2rtc", {}).get("streams") or {})
    ]
    # An empty value is how Frigate's API removes something.
    await _async_move(
        hass,
        entry,
        camera,
        "remove",
        {
            "cameras": {camera: ""},
            "go2rtc": {"streams": dict.fromkeys(relays, "")},
        },
    )
    _line(hass).settled = False
    await _async_forget_relays(hass, entry, relays)
    # Nobody waits for it: the camera is gone.
    show_change(hass)


async def async_show_change(hass: HomeAssistant) -> None:
    """Return once Frigate's integration lists its cameras as they are now."""
    await asyncio.shield(show_change(hass))


@callback
def show_change(hass: HomeAssistant) -> asyncio.Task[None]:
    """Have Frigate's integration list its cameras again: it only does as it starts.

    Only once Frigate took or lost a camera of ours, or looks for something else on
    it, because the user said so. All that changes while the reload waits is shown by
    that one.
    """
    line = _line(hass)
    line.deadline = hass.loop.time() + ANSWER_SECONDS
    if line.reload is None:
        line.reload = hass.async_create_background_task(
            _async_show_changes(hass),
            f"{DOMAIN} shows the cameras of Frigate",
            eager_start=False,
        )
    return line.reload


async def _async_show_changes(hass: HomeAssistant) -> None:
    """Reload Frigate's integration, once its figures have no camera Frigate lost.

    Before, it would start without the sensors of every camera.
    """
    line = _line(hass)
    while entry := connected(hass):
        async with line.changing:
            forgotten = await _async_forgot_the_lost(hass, entry, line.deadline)
            is_late = hass.loop.time() >= line.deadline
            if is_late or (forgotten and line.settled):
                line.reload, line.settled = None, True
                if not forgotten:
                    LOGGER.warning(
                        "Frigate did not say in time that it forgot a camera: if "
                        "sensors are missing, reload its integration"
                    )
                await _async_reload(hass, entry)
                return
            line.settled = forgotten
        # Its integration may be given a copy of the figures from before.
        await asyncio.sleep(COPY_SECONDS if forgotten else 1)
    line.reload, line.settled = None, True


async def _async_forgot_the_lost(
    hass: HomeAssistant, entry: ConfigEntry, deadline: float
) -> bool:
    """Whether Frigate says that its figures, made every 15 seconds, are up to date."""
    try:
        async with asyncio.timeout_at(deadline):
            stats = await _async_ask(hass, entry, "get", "stats", quietly=True)
            config = await _async_config(hass, entry, quietly=True)
            return stats["cameras"].keys() <= config["cameras"].keys()
    except CannotAdd, KeyError, TimeoutError:
        return False


async def _async_reload(hass: HomeAssistant, entry: ConfigEntry) -> None:
    async with _line(hass).showing:
        try:
            await hass.services.async_call(
                HOMEASSISTANT_DOMAIN,
                "reload_config_entry",
                {"entry_id": entry.entry_id},
                blocking=True,
            )
        except (HomeAssistantError, ValueError) as err:
            LOGGER.warning(
                "Home Assistant did not reload Frigate's integration (%s): reload it "
                "to see the cameras Frigate has now",
                type(err).__name__,
            )


async def async_choose(
    hass: HomeAssistant, entry: ConfigEntry, camera: str, kinds: list[str]
) -> bool:
    """Write what Frigate looks for on a camera, and leave its other settings.

    One the user paused stays so: return whether it is to be recorded.
    """
    config = await _async_config(hass, entry)
    if (found := config["cameras"].get(camera)) is None:
        raise CannotAdd("frigate")
    before = found["objects"]["track"]
    # What it already looks for, Frigate can take from something else than its model.
    _make_sure_it_knows(config, [kind for kind in kinds if kind not in before])
    begins = bool(kinds) and (found["enabled"] or not before)
    if begins:
        # First: if what follows fails, it must not look like one the user paused.
        await _async_set(hass, entry, camera, "enabled", on=True)
    try:
        async with _line(hass).changing:
            await _async_write(
                hass,
                entry,
                f"config/cameras/{camera}/objects",
                {"cameras": {camera: {"objects": {"track": kinds}}}},
            )
    except CannotAdd:
        if not before:
            with suppress(CannotAdd):
                await _async_set(hass, entry, camera, "enabled", on=False)
        raise
    return begins


async def async_look_for(
    hass: HomeAssistant,
    entry: ConfigEntry,
    camera: str,
    kinds: list[str],
    begins: bool,
    is_newest: Callable[[], bool],
) -> None:
    """Have Frigate do what was written, or leave the camera alone, whatever it did."""
    if begins or not kinds:
        await _async_read(hass, entry, camera, is_newest, on=begins)
    if not is_newest():
        return
    # Frigate answers that all went well even when it refused.
    now = await async_watches(hass, entry, camera)
    if now.looks_for != kinds or now.looks is not begins:
        raise CannotAdd("frigate")


async def _async_read(
    hass: HomeAssistant,
    entry: ConfigEntry,
    camera: str,
    is_newest: Callable[[], bool],
    *,
    on: bool,
) -> None:
    """Have Frigate begin or stop to read a camera, asked again until it does.

    One it just took may not hear yet, and it takes up to 10 seconds to stop. Not
    once another command came: it may ask for the opposite.
    """
    for second in range(READ_SECONDS):
        # Told to stop at least once: what came since may not be done, nor say so.
        if not is_newest() and (on or second):
            return
        if second % 5 == 0:
            await _async_set(hass, entry, camera, "enabled", on=on)
        relays = await _async_ask(hass, entry, "get", "go2rtc/streams")
        readers = [
            reader.get("user_agent") or ""
            for relay in (camera, f"{camera}_light")
            for reader in relays.get(relay, {}).get("consumers") or []
        ]
        if any("Frigate" in reader for reader in readers) is on:
            return
        await asyncio.sleep(1)
    # One that does not answer has nothing to read.
    if not on:
        raise CannotAdd("frigate")


async def async_watches(hass: HomeAssistant, entry: ConfigEntry, camera: str) -> Watch:
    """Return what Frigate does with a camera."""
    config = await _async_config(hass, entry, quietly=True)
    if (found := config["cameras"].get(camera)) is None:
        raise CannotAdd("frigate")
    looks, record = found["enabled"], found["record"]["enabled"]
    records = looks and record and _has_what_to_keep(found)
    return Watch(looks, records, found["objects"]["track"])


def _has_what_to_keep(camera: dict[str, Any]) -> bool:
    """Whether Frigate looks for something, or was set to record all day long."""
    record = camera["record"]
    return bool(
        camera["objects"]["track"]
        or record["continuous"]["days"]
        or record["motion"]["days"]
    )


async def async_keep(
    hass: HomeAssistant, entry: ConfigEntry, camera: str, is_admin: bool
) -> int | None:
    """Write that Frigate keeps what a camera sees: our first version did not.

    Return when Frigate started, if it must start again to keep photos and clips.
    """
    config = await _async_config(hass, entry)
    if (found := config["cameras"].get(camera)) is None:
        raise CannotAdd("frigate")
    if not _has_what_to_keep(found):
        raise CannotAdd(NOTHING_CHOSEN)
    # Frigate refuses to record without.
    if found["record"]["enabled_in_config"]:
        return None
    if not is_admin:
        raise CannotAdd(NOT_ADMINISTRATOR)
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
    # With its recording alone off, Frigate goes on keeping photos of what it sees.
    for asked in ("recordings", "enabled") if on else ("enabled",):
        await _async_set(hass, entry, camera, asked, on=on)
    # Frigate answers that all went well even when it refused.
    now = await async_watches(hass, entry, camera)
    if (now.records if on else now.looks) is not on:
        raise CannotAdd("frigate")


async def async_restart(hass: HomeAssistant, entry: ConfigEntry) -> None:
    """Have Frigate stop: what runs its container is to start it again."""
    await _async_ask(hass, entry, "post", "restart", forbidden=NOT_ALLOWED)


async def async_started(hass: HomeAssistant, entry: ConfigEntry) -> int:
    """Return when Frigate started, by its own clock."""
    service = (await _async_ask(hass, entry, "get", "stats", quietly=True))["service"]
    return service["last_updated"] - service["uptime"]


async def async_last_seen(
    hass: HomeAssistant, entry: ConfigEntry, camera: str
) -> datetime | None:
    """Return when Frigate last saw something come in front of a camera."""
    seen = await _async_ask(
        hass,
        entry,
        "get",
        "events",
        quietly=True,
        cameras=camera,
        limit="1",
    )
    return utc_from_timestamp(seen[0]["start_time"]) if seen else None


def camera_entity(hass: HomeAssistant, entry: ConfigEntry, camera: str) -> str | None:
    """Return Frigate's picture of a camera."""
    return _entity(hass, "camera", f"{entry.entry_id}:camera:{camera}")


def photo_entities(hass: HomeAssistant, entry: ConfigEntry, camera: str) -> list[str]:
    """Return Frigate's photos of what a camera saw, one for each kind of thing."""
    device = device_id(hass, entry, camera)
    return [
        photo.entity_id
        for photo in er.async_entries_for_device(er.async_get(hass), device or "")
        if (photo.platform, photo.domain) == (FRIGATE, "image")
    ]


def occupancy_sensor(
    hass: HomeAssistant, entry: ConfigEntry, camera: str
) -> str | None:
    """Return what says that a camera sees something, whatever it is."""
    return _entity(
        hass, "binary_sensor", f"{entry.entry_id}:occupancy_sensor:{camera}_all"
    )


def counter(hass: HomeAssistant, picture: str, kind: str) -> str | None:
    """Return what counts the things of a kind a camera sees, from Frigate's picture.

    Fail for a picture of Frigate's with nothing that counts them.
    """
    seen = er.async_get(hass).async_get(picture)
    if seen is None or (seen.platform, seen.domain) != (FRIGATE, "camera"):
        return None
    camera = seen.unique_id.rpartition(":")[2]
    counts = f"{seen.config_entry_id}:sensor_object_count:{camera}_{kind}"
    if (found := _entity(hass, "sensor", counts)) is None:
        raise LookupError(picture)
    return found


def _entity(hass: HomeAssistant, kind: str, name: str) -> str | None:
    """Find what Frigate's integration made, by the name it gives it for good."""
    found = er.async_get(hass).async_get_entity_id(kind, FRIGATE, name)
    if found is None:
        # Not made yet, not for this camera, or named another way from now on.
        LOGGER.debug("Frigate's integration has no %s called %s", kind, name)
    return found


def clips(hass: HomeAssistant, entry: ConfigEntry, camera: str) -> str | None:
    """Return where Home Assistant's media lists the clips Frigate keeps of a camera."""
    server = _line(hass).clips_under
    if entry.state is not ConfigEntryState.LOADED or server is None:
        return None
    # Frigate's integration reads there a name, two dates, then the camera.
    return (
        f"media-source://{FRIGATE}/{server}/event-search/clips/.{camera}///{camera}//"
    )


def device_id(hass: HomeAssistant, entry: ConfigEntry, camera: str) -> str | None:
    """Return Frigate's device for a camera."""
    device = _device(hass, entry, f"{entry.entry_id}:{camera}")
    return device.id if device else None


def _device(
    hass: HomeAssistant, entry: ConfigEntry, name: str
) -> dr.DeviceEntry | None:
    """Find a device of Frigate's integration, by the name it gives it for good."""
    return next(
        (
            device
            for device in dr.async_entries_for_config_entry(
                dr.async_get(hass), entry.entry_id
            )
            if (FRIGATE, name) in device.identifiers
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


async def _async_move(
    hass: HomeAssistant,
    entry: ConfigEntry,
    camera: str,
    way: str,
    changes: dict[str, Any],
) -> dict[str, Any]:
    """Add or remove a camera, once Frigate took in what came or went before."""
    line = _line(hass)
    since = hass.loop.time() - line.moved.get(camera, -math.inf)
    await asyncio.sleep(SETTLE_SECONDS - since)
    try:
        return await _async_change(
            hass, entry, f"config/cameras/{camera}/{way}", changes
        )
    finally:
        line.moved[camera] = hass.loop.time()


async def _async_change(
    hass: HomeAssistant, entry: ConfigEntry, topic: str, changes: dict[str, Any]
) -> dict[str, Any]:
    """Change Frigate's configuration, before its integration reads it again."""
    # Not between a look at Frigate's figures and the reload that follows.
    async with _line(hass).changing:
        await _async_write(hass, entry, topic, changes)
        # Renew that copy.
        return await _async_config(hass, entry)


async def _async_write(
    hass: HomeAssistant,
    entry: ConfigEntry,
    topic: str | None,
    changes: dict[str, Any],
) -> None:
    """Change Frigate's configuration, without a restart, and tell what runs of it."""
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


async def async_check(
    hass: HomeAssistant, entry: ConfigEntry, account: Mapping[str, Any]
) -> None:
    """Make sure Frigate lets an account change its cameras, before we keep it."""
    who = await _async_ask(hass, entry, "get", "profile", typed=account)
    if who.get("role") != "admin":
        raise CannotAdd("frigate_refused")


async def _async_config(
    hass: HomeAssistant, entry: ConfigEntry, quietly: bool = False
) -> dict[str, Any]:
    """Read Frigate's settings, and the name its integration lists its clips under."""
    config = await _async_ask(hass, entry, "get", "config", quietly=quietly)
    _line(hass).clips_under = config["mqtt"]["client_id"]
    return config


@callback
def _line(hass: HomeAssistant) -> _Line:
    if LINE not in hass.data:
        # Home Assistant's shared one would send along the pass Frigate gave to its
        # integration: it keeps what a site hands out, for whoever asks that site.
        session = async_create_clientsession(
            hass, auto_cleanup=False, cookie_jar=DummyCookieJar()
        )

        @callback
        def close(_: Event) -> None:
            session.detach()

        hass.bus.async_listen_once(EVENT_HOMEASSISTANT_CLOSE, close)
        hass.data[LINE] = _Line(session)
    return hass.data[LINE]


async def _async_token(
    line: _Line,
    server: URL,
    account: Mapping[str, Any],
    ended: str | None,
    typed: bool,
) -> str | None:
    """Return the pass Frigate gives to who signs in, a new one if the last ended."""
    if not account[CONF_USERNAME]:
        return None
    async with line.signing_in:
        if line.account != account or line.token == ended:
            # Frigate may lock who insists: only the user tries the same again.
            if account == line.refused and not typed:
                raise CannotAdd("frigate_refused")
            async with line.session.post(
                server / "api" / "login",
                json={
                    "user": account[CONF_USERNAME],
                    "password": account[CONF_PASSWORD],
                },
                ssl=account[CONF_VERIFY_SSL],
                timeout=ClientTimeout(total=ANSWER_SECONDS),
            ) as answer:
                if answer.status == HTTPStatus.UNAUTHORIZED:
                    # Frigate says why in its own way, a proxy in another.
                    if _asks_for_another(answer) or answer.content_type != JSON:
                        raise CannotAdd(BEHIND_ANOTHER)
                    line.token, line.refused = None, dict(account)
                    raise CannotAdd("frigate_refused")
                answer.raise_for_status()
                line.token = answer.cookies["frigate_token"].value
                line.account, line.refused = dict(account), None
        return line.token


def _asks_for_another(answer: ClientResponse) -> bool:
    """Whether the account asked for is a proxy's: Frigate never asks this way."""
    return WWW_AUTHENTICATE in answer.headers


def _address(hass: HomeAssistant, entry: ConfigEntry) -> URL:
    """Return where Frigate is, as its integration shows it on its device."""
    device = _device(hass, entry, entry.entry_id)
    if device is None or device.configuration_url is None:
        raise CannotAdd("frigate")
    return URL(device.configuration_url)


async def _async_ask(
    hass: HomeAssistant,
    entry: ConfigEntry,
    method: str,
    path: str,
    body: dict[str, Any] | None = None,
    quietly: bool = False,
    typed: Mapping[str, Any] | None = None,
    forbidden: str = "frigate_refused",
    **query: str,
) -> Any:
    """Ask Frigate, signed in with the account the user gave us, or just typed.

    A stream's address holds the camera's password, and signing in Frigate's:
    nothing of the request or of its failure is logged, but what was asked: quietly
    when it is asked often.
    """
    async with _line(hass).showing:
        # Not while its integration starts again because of us.
        pass
    if entry.state is not ConfigEntryState.LOADED:
        raise CannotAdd("frigate")
    ours = hass.config_entries.async_entries(DOMAIN)
    account = typed or next(
        (kept for our in ours if (kept := our.data.get(CONF_FRIGATE_ACCOUNT))),
        NO_ACCOUNT,
    )
    line, token = _line(hass), None
    try:
        server = _address(hass, entry)
        # Frigate's pass lasts a day: when it has ended, once more with a new one.
        for _ in range(2):
            reason = "frigate"
            token = await _async_token(line, server, account, token, bool(typed))
            async with line.session.request(
                method,
                server / "api" / path,
                params=query,
                json=body,
                headers=FRESH | ({"Authorization": f"Bearer {token}"} if token else {}),
                ssl=account[CONF_VERIFY_SSL],
                timeout=ClientTimeout(total=ANSWER_SECONDS),
            ) as answer:
                if answer.ok:
                    return await answer.json()
                failure = f"answered {answer.status}"
                if answer.status == HTTPStatus.FORBIDDEN:
                    reason = forbidden
                if answer.status != HTTPStatus.UNAUTHORIZED:
                    break
                if _asks_for_another(answer):
                    reason = BEHIND_ANOTHER
                    break
                reason = "frigate_refused" if token else "frigate_account"
                if not token:
                    break
    except CannotAdd as err:
        reason = failure = err.reason
    except ClientConnectorCertificateError:
        reason, failure = "frigate_certificate", "certificate not trusted"
    except (ClientError, TimeoutError, KeyError, ValueError) as err:
        reason, failure = "frigate", type(err).__name__
    LOGGER.log(
        logging.DEBUG if quietly else logging.WARNING,
        "Frigate did not take %s %s: %s",
        method,
        path,
        failure,
    )
    if reason in KEPT_OUT and typed is None:
        for our in ours:
            our.async_start_reauth(hass, data={"reason": reason})
    raise CannotAdd(reason)
