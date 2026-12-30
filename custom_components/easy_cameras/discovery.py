"""Find the cameras of the network, recognise them and ask them what they show."""

import asyncio
from collections.abc import Callable, Mapping
from contextlib import suppress
from dataclasses import dataclass, field, replace
from ipaddress import IPv4Network, ip_address
from pathlib import Path
import re
import socket
from typing import Any
from urllib.parse import unquote, urlparse

import aiohttp
from homeassistant.components import network
from homeassistant.components.http import current_request
from homeassistant.core import HomeAssistant
from homeassistant.helpers.aiohttp_client import async_get_clientsession
import onvif
from onvif.exceptions import ONVIFError
from wsdiscovery.discovery import ThreadedWSDiscovery
from wsdiscovery.qname import QName
from wsdiscovery.scope import Scope
from yarl import URL
from zeep.exceptions import Error as UnreadableAnswer

from . import protocols
from .const import CONF_CAN_TURN, CONF_PROTOCOL, CONF_STREAMS, LOGGER

# ONVIF has no port of its own: these are the usual ones.
ONVIF_PORTS = (80, 2020, 8000, 8080, 8899)
RTSP_PORT = 554

CONNECT_SECONDS = 1
# As a network prefix: 254 addresses around each of ours, at most.
WIDEST_SWEEP = 24
ANSWER_SECONDS = 5
# Several questions in a row, to a camera that may be slow.
DESCRIBE_SECONDS = 30
ANNOUNCE_SECONDS = 3
CONNECTIONS_AT_ONCE = 200
# Not a home network: Docker's and virtual machines' own, tunnels, mobile links.
NOT_HOME = re.compile(
    r"docker\w+|br-[0-9a-f]{12}|hassio|virbr\d+|podman\d+"
    r"|tun\d+|tap\d+|wg\d+|ppp\d+|wwan\d+|zt\w+"
)

# Under this width, Frigate has too little to recognise someone.
SMALLEST_USEFUL_WIDTH = 640

# The one question every ONVIF camera answers without a password.
ASK_THE_TIME = (
    '<s:Envelope xmlns:s="http://www.w3.org/2003/05/soap-envelope"><s:Body>'
    '<GetSystemDateAndTime xmlns="http://www.onvif.org/ver10/device/wsdl"/>'
    "</s:Body></s:Envelope>"
)


@dataclass(frozen=True)
class FoundCamera:
    """A device that proved it is a camera."""

    host: str
    port: int | None = None
    """Where it speaks ONVIF. None when it only sends video: not supported yet."""
    name: str | None = None
    proven: Mapping[str, str | None] = field(default_factory=dict)
    """Its protocol besides ONVIF, as it is kept. Nothing when it did not say."""

    @property
    def label(self) -> str:
        """What the user reads."""
        speaks = self.proven.get(CONF_PROTOCOL)
        brand = protocols.PROTOCOLS[speaks].brand if speaks else None
        name = ", ".join(filter(None, (brand, self.name)))
        return f"{name} ({self.host})" if name else self.host


async def async_find_cameras(
    hass: HomeAssistant, on_progress: Callable[[float], None]
) -> list[FoundCamera]:
    """Listen to the cameras that announce themselves, and ask every address."""
    announced, answering = await asyncio.gather(
        _async_announced(hass), _async_sweep(hass, on_progress)
    )
    cameras = {camera.host: camera for camera in answering} | {
        camera.host: camera for camera in announced
    }
    recognised = await asyncio.gather(*map(_async_with_protocol, cameras.values()))
    return sorted(recognised, key=lambda camera: (camera.port is None, camera.label))


async def async_recognise(
    hass: HomeAssistant, host: str, ports: tuple[int, ...] = ONVIF_PORTS
) -> FoundCamera | None:
    """Return the camera at an address, or None if no camera answers there."""
    open_ports = await asyncio.gather(
        *(async_is_open(host, port) for port in (*ports, RTSP_PORT))
    )
    for port, is_open in zip(ports, open_ports, strict=False):
        if is_open and await _async_speaks_onvif(hass, host, port):
            return FoundCamera(host, port, await _async_network_name(hass, host))
    if open_ports[-1] and await _async_speaks_rtsp(host):
        return FoundCamera(host, name=await _async_network_name(hass, host))
    return None


async def async_recognise_typed(hass: HomeAssistant, typed: str) -> FoundCamera | None:
    """Return the camera at what the user typed: an address, or a whole link."""
    try:
        link = URL(typed if "://" in typed else f"//{typed}")
        host, port = link.host, link.explicit_port
    except ValueError:
        return None
    if not host:
        return None
    ports = (port, *ONVIF_PORTS) if port and port != RTSP_PORT else ONVIF_PORTS
    camera = await async_recognise(hass, host, ports)
    return await _async_with_protocol(camera) if camera else None


async def _async_with_protocol(camera: FoundCamera) -> FoundCamera:
    # A search does not wait for a slow one: it is asked again once added.
    with suppress(protocols.NotKnownYet):
        speaks = await protocols.async_recognise(camera.host, CONNECT_SECONDS)
        return replace(camera, proven={CONF_PROTOCOL: speaks})
    return camera


async def async_describe(
    host: str, port: int, username: str | None, password: str | None
) -> dict[str, Any]:
    """Ask a camera, with its account, where its video is and whether it can turn.

    With the library of Home Assistant's ONVIF integration, to read it the same way.
    Return nothing for a camera that does not say: Home Assistant shows it all the same.
    """
    camera = onvif.ONVIFCamera(
        host,
        port,
        username or "",
        password or "",
        str(Path(onvif.__file__).parent / "wsdl"),
        no_cache=True,
    )
    try:
        async with asyncio.timeout(DESCRIBE_SECONDS):
            await camera.update_xaddrs()
            media = await camera.create_media_service()
            # The only video Home Assistant shows.
            profiles = [
                profile
                for profile in await media.GetProfiles()
                if (video := profile.VideoEncoderConfiguration)
                and video.Encoding == "H264"
            ]
            if not profiles:
                return {}
            by_width = sorted(profiles, key=_width)
            largest = by_width[-1]
            light = next(
                profile
                for profile in by_width
                if profile is largest or _width(profile) >= SMALLEST_USEFUL_WIDTH
            )
            streams = []
            for profile in (largest, light):
                ask = media.create_type("GetStreamUri")
                ask.ProfileToken = profile.token
                ask.StreamSetup = {
                    "Stream": "RTP-Unicast",
                    "Transport": {"Protocol": "RTSP"},
                }
                # Never with an account, should the camera put one there.
                where = URL((await media.GetStreamUri(ask)).Uri).with_user(None)
                if (stream := {"address": str(where)}) not in streams:
                    streams.append(stream)
            # The first of the largest is the picture Home Assistant turns.
            turned = max(profiles, key=_width).PTZConfiguration
            can_turn = False
            # A camera with nothing to turn it has no such service.
            with suppress(ONVIFError):
                camera.get_definition("ptz")
                can_turn = (
                    turned is not None
                    and turned.DefaultContinuousPanTiltVelocitySpace is not None
                )
    except (
        ONVIFError,
        UnreadableAnswer,
        aiohttp.ClientError,
        TimeoutError,
        ValueError,
    ) as err:
        # Not the error itself: nothing of the account must reach the log.
        LOGGER.warning(
            "The camera at %s did not say what it shows: %s", host, type(err).__name__
        )
        return {}
    finally:
        await camera.close()
    return {CONF_STREAMS: streams, CONF_CAN_TURN: can_turn}


def _width(profile: Any) -> int:
    return int(profile.VideoEncoderConfiguration.Resolution.Width)


async def _async_announced(hass: HomeAssistant) -> list[FoundCamera]:
    """Return the cameras that announce themselves."""
    try:
        return await hass.async_add_executor_job(_listen)
    except Exception:  # noqa: BLE001 One odd answer must not hide the other cameras.
        LOGGER.warning("Could not listen to the cameras' announcements", exc_info=True)
        return []


def _listen() -> list[FoundCamera]:
    """Ask as the ONVIF integration does, without its 10 seconds of wait."""
    search = ThreadedWSDiscovery(ttl=4, relates_to=True)
    try:
        search.start()
        services = search.searchServices(
            types=[
                QName(
                    "http://www.onvif.org/ver10/network/wsdl",
                    "NetworkVideoTransmitter",
                    "dp0",
                )
            ],
            scopes=[Scope("onvif://www.onvif.org/Profile/Streaming")],
            timeout=ANNOUNCE_SECONDS,
        )
    finally:
        search.stop()
    cameras = []
    for service in services:
        if not (addresses := service.getXAddrs()):
            continue
        address = urlparse(addresses[0])
        names = [
            unquote(scope.getValue().rpartition("/")[2]).replace("_", " ")
            for scope in service.getScopes()
            if scope.getValue().lower().startswith("onvif://www.onvif.org/name/")
        ]
        if address.hostname:
            cameras.append(
                FoundCamera(
                    address.hostname, address.port or 80, names[0] if names else None
                )
            )
    return cameras


async def _async_sweep(
    hass: HomeAssistant, on_progress: Callable[[float], None]
) -> list[FoundCamera]:
    """Ask every address around Home Assistant."""
    ours = await _async_our_addresses(hass)
    hosts = {
        str(host)
        for address, prefix in ours.items()
        for host in IPv4Network(f"{address}/{prefix}", strict=False).hosts()
    } - ours.keys()
    turn = asyncio.Semaphore(CONNECTIONS_AT_ONCE // 2)
    done = 0

    async def ask(host: str) -> FoundCamera | None:
        nonlocal done
        async with turn:
            # A device that is on answers at once, even to say no.
            answers = await asyncio.gather(
                _async_knock(host, RTSP_PORT), _async_knock(host, 80)
            )
        done += 1
        on_progress(done / len(hosts))
        if answers == [None, None]:
            return None
        return await async_recognise(hass, host)

    return [camera for camera in await asyncio.gather(*map(ask, hosts)) if camera]


async def _async_our_addresses(hass: HomeAssistant) -> dict[str, int]:
    """Return Home Assistant's home addresses, each with the size of its network."""
    adapters = await network.async_get_adapters(hass)
    # Home Assistant only ticks the network of its way out: the cameras may be on
    # another one. A user who ticked the networks themselves is obeyed.
    chosen = any(adapter["enabled"] != adapter["auto"] for adapter in adapters)
    addresses = {
        ip["address"]: max(ip["network_prefix"], WIDEST_SWEEP)
        for adapter in adapters
        if adapter["enabled"] or not (chosen or NOT_HOME.fullmatch(adapter["name"]))
        for ip in adapter["ipv4"]
    }
    # Inside a container, only the browser knows the address on the home network.
    if request := current_request.get():
        with suppress(ValueError):
            addresses.setdefault(str(ip_address(request.url.host or "")), WIDEST_SWEEP)
    # Never the neighbours of a public address: they are strangers.
    return {
        address: prefix
        for address, prefix in addresses.items()
        if (ip := ip_address(address)).version == 4
        and ip.is_private
        and not ip.is_loopback
    }


async def _async_knock(host: str, port: int) -> bool | None:
    """Return whether a port is open, or None when nobody answers."""
    try:
        async with asyncio.timeout(CONNECT_SECONDS):
            _, writer = await asyncio.open_connection(host, port)
    except ConnectionRefusedError:
        return False
    except OSError, TimeoutError, ValueError:
        return None
    writer.close()
    return True


async def async_is_open(host: str, port: int) -> bool:
    """Return whether something listens there."""
    return bool(await _async_knock(host, port))


async def _async_speaks_onvif(hass: HomeAssistant, host: str, port: int) -> bool:
    try:
        async with async_get_clientsession(hass).post(
            URL.build(
                scheme="http", host=host, port=port, path="/onvif/device_service"
            ),
            data=ASK_THE_TIME,
            headers={"Content-Type": "application/soap+xml; charset=utf-8"},
            timeout=aiohttp.ClientTimeout(total=ANSWER_SECONDS),
        ) as answer:
            return "GetSystemDateAndTimeResponse" in await answer.text(errors="replace")
    except aiohttp.ClientError, TimeoutError, ValueError:
        return False


async def _async_speaks_rtsp(host: str) -> bool:
    try:
        async with asyncio.timeout(ANSWER_SECONDS):
            reader, writer = await asyncio.open_connection(host, RTSP_PORT)
            try:
                writer.write(
                    f"OPTIONS rtsp://{host}/ RTSP/1.0\r\nCSeq: 1\r\n\r\n".encode()
                )
                return (await reader.read(5)) == b"RTSP/"
            finally:
                writer.close()
    except OSError, TimeoutError:
        return False


async def _async_network_name(hass: HomeAssistant, host: str) -> str | None:
    """Return the name the home router gives to an address, if it does."""
    try:
        name, *_ = await hass.async_add_executor_job(socket.gethostbyaddr, host)
    except OSError, ValueError:
        return None
    return None if name == host else name.partition(".")[0]
