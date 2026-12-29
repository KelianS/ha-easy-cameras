"""What cameras speak besides ONVIF: how each proves it, and what turns it."""

import asyncio
from collections.abc import Awaitable, Callable, Mapping
from dataclasses import dataclass
import struct

ANSWER_SECONDS = 5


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
    answer = await reader.readexactly(256)
    return struct.unpack_from("<i", answer) == (logged_in,)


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


async def async_recognise(host: str) -> str | None:
    """Return the protocol that a camera which is on proves to speak, if any."""
    for name, protocol in PROTOCOLS.items():
        try:
            async with asyncio.timeout(ANSWER_SECONDS):
                line = await asyncio.open_connection(host, protocol.port)
                try:
                    if await protocol.async_proves(*line):
                        return name
                finally:
                    line[1].close()
        except OSError, asyncio.IncompleteReadError:
            continue
    return None
