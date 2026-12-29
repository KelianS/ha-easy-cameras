"""Play what a V380 camera answers on its own port: its login, its video and its head.

From the bench of V380 Local, which says where each message was read.
"""

from contextlib import suppress
import secrets
import select
import socket
import socketserver
import struct
import threading
import time

from cryptography.hazmat.primitives.ciphers import Cipher, algorithms, modes

PORT = 8800
# The one in the serial of the recorded camera.
NUMBER = 12345678

LOG_IN, LOGGED_IN = 1167, 1168
ACCEPTED, REFUSED, WRONG_NUMBER = 1001, 1012, 1018
OPEN_VIDEO, VIDEO_OPENED, START_VIDEO, VIDEO_TOKEN = 301, 401, 303, 402
FIRST_KEY = b"macrovideo+*#!^@"

# A piece of video: 500 bytes, the only piece of its picture.
FRAME = struct.pack("<BBxHHH3x", 0x7F, 1, 1, 0, 500) + bytes(500)
FRAME_SECONDS = 0.05

ASKED = {
    bytes.fromhex(f"aa000000e803e803{turn}00000100"): asked
    for asked, turn in {
        "stop": "e803e803",
        "left": "e903e803",
        "right": "ea03e803",
        "up": "e803eb03",
        "down": "e803ec03",
    }.items()
}


class V380(socketserver.ThreadingTCPServer):
    """The camera on port 8800, as it remembers since it was switched on."""

    def __init__(self, username: str, password: str) -> None:
        """Listen, with an account."""
        super().__init__(("", PORT), Line)
        self.account = username.encode(), password.encode()
        self.questions = 0
        self.refusals = 0
        self.is_silent = False
        self.moves: list[str] = []
        self.tickets: set[int] = set()
        threading.Thread(target=self.serve_forever, daemon=True).start()

    def log_in(self, frame: bytes) -> bytes:
        """Answer a login: a ticket for its own account, a refusal for any other."""
        number, username, key, secret = struct.unpack_from("<9xI32x32s16s16s", frame, 4)
        if number != NUMBER:
            # Easy Cameras asks so whether it is a V380.
            self.questions += number == 0
            return _logged_in(WRONG_NUMBER)
        password = _decrypt(FIRST_KEY, _decrypt(key, secret))
        if (username.rstrip(b"\0"), password.rstrip(b"\0")) != self.account:
            self.refusals += 1
            return _logged_in(REFUSED)
        ticket = secrets.randbits(32) or 1
        self.tickets.add(ticket)
        return _logged_in(ACCEPTED, ticket)


class Line(socketserver.BaseRequestHandler):
    """One connection: a login, or the video with the head."""

    server: V380

    def handle(self) -> None:
        """Answer the first message, then play the video if it asked for it."""
        frame = _read(self.request, 256)
        command = int.from_bytes(frame[:4], "little") if frame else None
        if command and self.server.is_silent:
            _read(self.request, 1)
        elif command == LOG_IN:
            self.request.sendall(self.server.log_in(frame))
        elif command == OPEN_VIDEO and _ticket(frame) in self.server.tickets:
            self.request.sendall(struct.pack("<ii24x", VIDEO_OPENED, VIDEO_TOKEN))
            start = _read(self.request, 256)
            if start and struct.unpack_from("<ii", start) == (START_VIDEO, VIDEO_TOKEN):
                with suppress(OSError):
                    self._play()

    def _play(self) -> None:
        next_frame = time.monotonic()
        while True:
            wait = max(0, next_frame - time.monotonic())
            if not select.select([self.request], [], [], wait)[0]:
                self.request.sendall(FRAME)
                next_frame += FRAME_SECONDS
            elif packet := _read(self.request, 16):
                self.server.moves.append(ASKED.get(packet, packet.hex()))
            else:
                return


def _ticket(frame: bytes) -> int:
    return struct.unpack_from("<I", frame, 14)[0]


def _logged_in(verdict: int, ticket: int = 0) -> bytes:
    return struct.pack("<ii4xBI239x", LOGGED_IN, verdict, 3, ticket)


def _decrypt(key: bytes, block: bytes) -> bytes:
    return Cipher(algorithms.AES(key), modes.ECB()).decryptor().update(block)


def _read(line: socket.socket, size: int) -> bytes | None:
    """Read a whole message, or nothing when the other end hung up."""
    message = b""
    while len(message) < size:
        if not (piece := line.recv(size - len(message))):
            return None
        message += piece
    return message
