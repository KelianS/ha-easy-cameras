"""Play a camera's ONVIF side by replaying what a real one answered.

Usage: python onvif_server.py <folder of recorded exchanges> [--quiet] [--v380]

With --quiet, the camera does not announce itself on the network. With --v380, it also
speaks the protocol of the V380 cameras.

The recordings hold neutral values in place of the private ones: the account and
the address below are the only ones they know. On port 9999, the bench has a hand
on the camera: see Control.
"""

import base64
import contextlib
from datetime import UTC, datetime
import hashlib
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
from pathlib import Path
import re
import socket
import socketserver
import struct
import sys
import threading
from typing import NamedTuple
import xml.etree.ElementTree as ET

CONTROL_PORT = 9999
PICTURE = ("127.0.0.1", 5555)
USERNAME = "fixture-user"
PASSWORD = "fixture-pass"
RECORDED_HOST = "192.0.2.10"
V380_PORT = 8800
RECORDED_SERIAL, ANOTHER_SERIAL = "FIXTURESERIAL0001", "FIXTURESERIAL0002"

# The first camera, whose picture the one without any can borrow.
LENDER = ("camera", 554)

SOAP = "{http://www.w3.org/2003/05/soap-envelope}"

CLOCK_ACTION = "{http://www.onvif.org/ver10/device/wsdl}GetSystemDateAndTime"
STREAM_ACTION = "{http://www.onvif.org/ver10/media/wsdl}GetStreamUri"
PTZ = "{http://www.onvif.org/ver20/ptz/wsdl}"
MOVES = {f"{PTZ}ContinuousMove", f"{PTZ}Stop"}

# How a camera says it did move. Not a recording: what the ONVIF standard asks for.
MOVED = """<?xml version="1.0" encoding="UTF-8"?>
<SOAP-ENV:Envelope xmlns:SOAP-ENV="http://www.w3.org/2003/05/soap-envelope" xmlns:tptz="http://www.onvif.org/ver20/ptz/wsdl">
<SOAP-ENV:Body><tptz:{action}Response></tptz:{action}Response></SOAP-ENV:Body></SOAP-ENV:Envelope>"""

# Where a camera says that it can turn. Without them, it is one that cannot.
TURNING = re.compile(
    r"<tt:PTZConfiguration\b.*?</tt:PTZConfiguration>|<tt:PTZ>.*?</tt:PTZ>"
    r"|<tds:Service><tds:Namespace>[^<]*/ptz/wsdl<.*?</tds:Service>",
    re.DOTALL,
)

# How cameras announce themselves. Not a recording: what the ONVIF standard asks for.
DISCOVERY_GROUP, DISCOVERY_PORT = "239.255.255.250", 3702
ANNOUNCEMENT = """<?xml version="1.0" encoding="UTF-8"?>
<s:Envelope xmlns:s="http://www.w3.org/2003/05/soap-envelope" xmlns:a="http://schemas.xmlsoap.org/ws/2004/08/addressing" xmlns:d="http://schemas.xmlsoap.org/ws/2005/04/discovery">
<s:Header><a:MessageID>urn:uuid:00000000-0000-0000-0000-000000000002</a:MessageID><a:RelatesTo>{question}</a:RelatesTo>
<a:To>http://schemas.xmlsoap.org/ws/2004/08/addressing/role/anonymous</a:To>
<a:Action>http://schemas.xmlsoap.org/ws/2005/04/discovery/ProbeMatches</a:Action></s:Header>
<s:Body><d:ProbeMatches><d:ProbeMatch>
<a:EndpointReference><a:Address>urn:uuid:00000000-0000-0000-0000-000000000001</a:Address></a:EndpointReference>
<d:Types xmlns:dn="http://www.onvif.org/ver10/network/wsdl">dn:NetworkVideoTransmitter</d:Types>
<d:Scopes>onvif://www.onvif.org/Profile/Streaming onvif://www.onvif.org/name/Tapo%20C200</d:Scopes>
<d:XAddrs>http://{host}:{port}/onvif/device_service</d:XAddrs><d:MetadataVersion>1</d:MetadataVersion>
</d:ProbeMatch></d:ProbeMatches></s:Body></s:Envelope>"""

# How the recorded cameras refuse an action they do not have.
NOT_IMPLEMENTED = """<?xml version="1.0" encoding="UTF-8"?>
<SOAP-ENV:Envelope xmlns:SOAP-ENV="http://www.w3.org/2003/05/soap-envelope"><SOAP-ENV:Body><SOAP-ENV:Fault>
<SOAP-ENV:Code><SOAP-ENV:Value>SOAP-ENV:Sender</SOAP-ENV:Value></SOAP-ENV:Code>
<SOAP-ENV:Reason><SOAP-ENV:Text xml:lang="en">Method '{action}' not implemented: method name or namespace not recognized</SOAP-ENV:Text></SOAP-ENV:Reason>
</SOAP-ENV:Fault></SOAP-ENV:Body></SOAP-ENV:Envelope>"""


class Answer(NamedTuple):
    """What the camera sends back."""

    status: int
    body: str


class Request:
    """A SOAP request: the action it asks for, and the account it carries."""

    def __init__(self, envelope: str | bytes) -> None:
        """Read the envelope."""
        self._root = ET.fromstring(envelope)
        self.action = self._root.find(f"{SOAP}Body")[0].tag

    @property
    def has_login(self) -> bool:
        """Whether an account was sent, right or wrong."""
        return self._root.find(".//{*}UsernameToken") is not None

    @property
    def is_authorized(self) -> bool:
        """Whether the account sent is the camera's own (WS-Security digest)."""
        if not self.has_login:
            return False
        nonce = base64.b64decode(self._text("Nonce"))
        created = self._text("Created")
        digest = hashlib.sha1(nonce + created.encode() + PASSWORD.encode()).digest()
        return (
            self._text("Username") == USERNAME
            and self._text("Password") == base64.b64encode(digest).decode()
        )

    @property
    def move(self) -> list[str | float]:
        """What a move asks for: its name, then how fast to the right and up."""
        name = self.action.rpartition("}")[2]
        speed = self._root.find(".//{*}Velocity/{*}PanTilt")
        if speed is None:
            return [name]
        return [name, float(speed.get("x")), float(speed.get("y"))]

    def asks_for(self, profile: str) -> bool:
        """Whether the request is about one of the camera's pictures."""
        return self._text("ProfileToken") == profile

    def _text(self, tag: str) -> str:
        # Any namespace: clients do not agree on the one of Created.
        return self._root.findtext(f".//{{*}}{tag}", default="")


class Camera:
    """The recorded answers, by action."""

    def __init__(self, recordings: Path) -> None:
        """Sort the exchanges: open to all, behind the account, or refused."""
        self.refusals = 0
        self.moves: list[list[str | float]] = []
        self.turns = True
        self.says_all = True
        self.is_another = False
        self.says_where = False
        self.says_number = True
        self._answers: dict[str, tuple[str, Answer]] = {}
        self._open_actions: set[str] = set()
        self._refusal: Answer
        for file in sorted(recordings.glob("*.json")):
            sent, received = json.loads(file.read_text(encoding="utf-8"))["messages"]
            request = Request(sent["body"])
            answer = Answer(received["status"], received["body"])
            if request.has_login and not request.is_authorized:
                self._refusal = answer
                continue
            self._answers[request.action] = sent["path"], answer
            if not request.has_login:
                self._open_actions.add(request.action)
        # Some cameras answer a wrong password as they answer the right one.
        self._takes_any_password = self._refusal.status == 200
        self.port = int(re.search(rf"{RECORDED_HOST}:(\d+)", str(self._answers))[1])

    def answer(self, request: Request, path: str, host: str) -> Answer:
        """Answer as the real camera would, at the address it was asked on."""
        if path not in {known for known, _ in self._answers.values()}:
            return Answer(404, "")
        if not (
            request.action in self._open_actions
            or request.is_authorized
            or (request.has_login and self._takes_any_password)
        ):
            self.refusals += request.has_login
            return self._refusal
        action = request.action.rpartition("}")[2]
        recorded_path, (status, body) = self._answers.get(
            request.action, (None, (0, ""))
        )
        if request.action.startswith(PTZ) and not self.turns:
            return Answer(400, NOT_IMPLEMENTED.format(action=action))
        if request.action in MOVES:
            self.moves.append(request.move)
            return Answer(200, MOVED.format(action=action))
        is_shy = request.action == STREAM_ACTION and not self.says_all
        if recorded_path != path or (is_shy and not request.asks_for("profile_1")):
            return Answer(400, NOT_IMPLEMENTED.format(action=action))
        if not self.turns:
            body = TURNING.sub("", body)
        if request.action == CLOCK_ACTION:
            body = _set_clock(body)
        # Only the first stream was recorded. The other one is its neighbour.
        if request.action == STREAM_ACTION and not request.asks_for("profile_1"):
            body = body.replace("/stream1", "/stream2").replace("ch00_1", "ch00_0")
        if self.says_where:
            body = body.replace("http:///", f"http://{host}:{self.port}/")
        if self.is_another:
            body = body.replace(RECORDED_SERIAL, ANOTHER_SERIAL)
        return Answer(status, body.replace(RECORDED_HOST, host))


def _set_clock(body: str) -> str:
    """Give the current time: Home Assistant warns about a camera that is late."""
    now = datetime.now(UTC)
    for part in ("Year", "Month", "Day", "Hour", "Minute", "Second"):
        value = getattr(now, part.lower())
        body = re.sub(rf"<tt:{part}>\d+<", f"<tt:{part}>{value}<", body)
    return body


def drive_car(where: str) -> None:
    """Move the car of the picture: ffmpeg's filter "zmq" takes orders, one a call."""

    def part(content: bytes, flags: int = 0) -> bytes:
        return bytes([flags, len(content)]) + content

    with socket.create_connection(PICTURE, timeout=10) as line:
        heard = line.makefile("rb")

        def hear() -> bytes:
            _, size = heard.read(2)
            return heard.read(size)

        # Who we are, how we speak, then an empty part before the order.
        line.sendall(b"\xff" + bytes(8) + b"\x7f\x03\x00" + b"NULL".ljust(52, b"\x00"))
        heard.read(64)
        line.sendall(
            part(b"\x05READY\x0bSocket-Type\x00\x00\x00\x03REQ", flags=4)
            + part(b"", flags=1)
            + part(f"overlay@car x {where}".encode())
        )
        answer = [hear(), hear(), hear()][-1]
        if not answer.startswith(b"0 "):
            raise RuntimeError(answer)


class Handler(BaseHTTPRequestHandler):
    """The camera's HTTP server."""

    camera: Camera

    def do_POST(self) -> None:
        """Answer one SOAP request."""
        request = Request(self.rfile.read(int(self.headers["Content-Length"])))
        host = self.headers["Host"].partition(":")[0]
        status, body = self.camera.answer(request, self.path, host)
        if not self.camera.says_number:
            body = re.sub("(?<=SerialNumber>)[0-9a-f]+(?=<)", "0", body)
        self.log_message("%s %s -> %s", self.path, request.action, status)
        _send(self, status, body, "application/soap+xml; charset=utf-8")


class BorrowedPicture(socketserver.BaseRequestHandler):
    """The picture of the first camera, given as its own."""

    def handle(self) -> None:
        """Stand between who looks and the first camera."""
        with socket.create_connection(LENDER) as lender:
            threading.Thread(
                target=_copy, args=(lender, self.request), daemon=True
            ).start()
            _copy(self.request, lender)


def _copy(source: socket.socket, target: socket.socket) -> None:
    with contextlib.suppress(OSError):
        while data := source.recv(65536):
            target.sendall(data)
    for end in (source, target):
        with contextlib.suppress(OSError):
            end.shutdown(socket.SHUT_RDWR)


class AnotherProtocol(socketserver.BaseRequestHandler):
    """What answers at once, and as long as a V380, but not as one."""

    def handle(self) -> None:
        """Answer whatever is said."""
        self.request.recv(256)
        self.request.sendall(b"HTTP/1.1 400 Bad Request\r\n".ljust(256))
        self.request.recv(1)


class Control(BaseHTTPRequestHandler):
    """The bench's hand on the camera."""

    camera: Camera
    power: ThreadingHTTPServer | None = None
    picture: socketserver.ThreadingTCPServer | None = None
    v380: socketserver.ThreadingTCPServer | None = None

    def do_GET(self) -> None:
        """Switch the camera (/on, /off), or read /refusals and /moves.

        Or bolt it (/fixed), or keep it from saying where its small picture is (/shy),
        or make a second whole camera of the one that has no picture (/another),
        or have a car drive by in front of it, again and again (/car, /no-car),
        or have it listen where a V380 does, without being one (/listens),
        or give whole addresses, which Home Assistant can read (/whole).
        A V380 also tells its /v380-questions, /v380-refusals and /v380-moves, or no
        longer its number (/numberless), or nothing at all there (/silent), or no longer
        listens there (/closed).
        """
        if self.path == "/refusals":
            return _send(self, 200, str(self.camera.refusals), "text/plain")
        if self.path == "/moves":
            return _send(self, 200, json.dumps(self.camera.moves), "application/json")
        if self.path.startswith("/v380-"):
            told = getattr(self.v380, self.path.removeprefix("/v380-"))
            return _send(self, 200, json.dumps(told), "application/json")
        if self.path == "/silent":
            self.v380.is_silent = True
            return _send(self, 200, "", "text/plain")
        if self.path == "/closed":
            self.v380.shutdown()
            self.v380.server_close()
            return _send(self, 200, "", "text/plain")
        if self.path == "/listens":
            Control.v380 = socketserver.ThreadingTCPServer(
                ("", V380_PORT), AnotherProtocol
            )
            threading.Thread(target=Control.v380.serve_forever, daemon=True).start()
            return _send(self, 200, "", "text/plain")
        if self.path in ("/whole", "/numberless"):
            self.camera.says_where = True
            self.camera.says_number = self.path != "/numberless"
            return _send(self, 200, "", "text/plain")
        if self.path in ("/car", "/no-car"):
            # From one side to the other in 20 seconds, or out of the picture.
            across = "mod(t/20,1)*(W+w)-w"
            drive_car(across if self.path == "/car" else "W")
            return _send(self, 200, "", "text/plain")
        if self.path in ("/fixed", "/shy"):
            self.camera.turns = self.path != "/fixed"
            self.camera.says_all = self.path != "/shy"
            return _send(self, 200, "", "text/plain")
        if self.path == "/another":
            self.camera.is_another = True
            Control.picture = socketserver.ThreadingTCPServer(
                ("", LENDER[1]), BorrowedPicture
            )
            threading.Thread(target=Control.picture.serve_forever, daemon=True).start()
            return _send(self, 200, "", "text/plain")
        for part in ("picture", "power", "v380"):
            if server := getattr(Control, part):
                server.shutdown()
                server.server_close()
                setattr(Control, part, None)
        if self.path == "/on":
            switch_on(self.camera.port)
        self.camera.refusals = 0
        self.camera.moves = []
        self.camera.turns = True
        self.camera.says_all = True
        self.camera.is_another = False
        self.camera.says_where = False
        self.camera.says_number = True
        return _send(self, 200, "", "text/plain")


def switch_on(port: int) -> None:
    """Have the camera listen where it does."""
    Control.power = ThreadingHTTPServer(("", port), Handler)
    threading.Thread(target=Control.power.serve_forever, daemon=True).start()
    if "--v380" in sys.argv:
        # Not a library that the other cameras have.
        from v380 import V380  # noqa: PLC0415

        Control.v380 = V380(USERNAME, PASSWORD)


def _send(handler: BaseHTTPRequestHandler, status: int, body: str, kind: str) -> None:
    content = body.encode()
    handler.send_response(status)
    handler.send_header("Content-Type", kind)
    handler.send_header("Content-Length", str(len(content)))
    handler.end_headers()
    handler.wfile.write(content)


def announce(port: int) -> None:
    """Answer whoever looks for cameras on the network."""
    with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as listener:
        listener.bind(("", DISCOVERY_PORT))
        group = struct.pack("4sL", socket.inet_aton(DISCOVERY_GROUP), socket.INADDR_ANY)
        listener.setsockopt(socket.IPPROTO_IP, socket.IP_ADD_MEMBERSHIP, group)
        while True:
            question, sender = listener.recvfrom(65535)
            asked = ET.fromstring(question).findtext(".//{*}MessageID", default="")
            host = socket.gethostbyname(socket.gethostname())
            answer = ANNOUNCEMENT.format(question=asked, host=host, port=port)
            listener.sendto(answer.encode(), sender)


if __name__ == "__main__":
    socketserver.ThreadingTCPServer.allow_reuse_address = True
    socketserver.ThreadingTCPServer.daemon_threads = True
    Handler.camera = Control.camera = Camera(Path(sys.argv[1]))
    if "--quiet" not in sys.argv:
        threading.Thread(
            target=announce, args=(Handler.camera.port,), daemon=True
        ).start()
    switch_on(Handler.camera.port)
    ThreadingHTTPServer(("", CONTROL_PORT), Control).serve_forever()
