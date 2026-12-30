"""What cameras speak besides ONVIF: how each proves it, and what turns it."""

import asyncio
from collections.abc import Awaitable, Callable, Mapping
from dataclasses import dataclass
import struct


@dataclass(frozen=True)
class Protocol:
    """A protocol, and the integration that turns a camera with it."""

    brand: str
    # An open port makes a candidate. Only the camera's answer to this proves it.
    port: int
    async_proves: Callable[
        [asyncio.StreamReader, asyncio.StreamWriter], Awaitable[bool]
    ]
    integration: str
    integration_name: str
    repository: str
    # The end of the unique id of the button for each arrow.
    arrows: Mapping[str, str]


async def _async_answers_as_v380(
    reader: asyncio.StreamReader, writer: asyncio.StreamWriter
) -> bool:
    """Send a login that carries no account, as V380 Local does: only a V380 answers."""
    log_in, logged_in = 1167, 1168
    writer.write(struct.pack("<i252x", log_in))
    # Its first bytes are enough to know another one, which may say no more.
    if await reader.readexactly(4) != struct.pack("<i", logged_in):
        return False
    return bool(await reader.readexactly(252))


PROTOCOLS = {
    "v380": Protocol(
        brand="V380",
        port=8800,
        async_proves=_async_answers_as_v380,
        integration="v380_local",
        integration_name="V380 Local",
        repository="KelianS/ha-v380-local",
        arrows={
            "left": "pan_left",
            "up": "tilt_up",
            "down": "tilt_down",
            "right": "pan_right",
        },
    )
}


class NotKnownYet(Exception):
    """A camera did not say whether it speaks a protocol."""


async def async_recognise(host: str, seconds: float) -> str | None:
    """Return the protocol a camera proves to speak, or None when it answers otherwise.

    Raise NotKnownYet when it leaves a question open: only asking again will tell.
    """
    is_unsure = False
    for name, protocol in PROTOCOLS.items():
        try:
            async with asyncio.timeout(seconds):
                line = await asyncio.open_connection(host, protocol.port)
                try:
                    if await protocol.async_proves(*line):
                        return name
                finally:
                    line[1].close()
        except OSError, asyncio.IncompleteReadError:
            # Even a closed port proves nothing: the camera may be starting, or busy.
            is_unsure = True
    if is_unsure:
        raise NotKnownYet
    return None
