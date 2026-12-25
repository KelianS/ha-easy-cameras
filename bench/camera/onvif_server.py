"""Play a camera's ONVIF side by replaying what a real one answered.

Usage: python onvif_server.py <folder of recorded exchanges>

The recordings hold neutral values in place of the private ones: the account and
the address below are the only ones they know.
"""

import base64
from datetime import UTC, datetime
import hashlib
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
from pathlib import Path
import re
import sys
from typing import NamedTuple
import xml.etree.ElementTree as ET

PORT = 2020
USERNAME = "fixture-user"
PASSWORD = "fixture-pass"
RECORDED_HOST = "192.0.2.10"

SOAP = "{http://www.w3.org/2003/05/soap-envelope}"

CLOCK_ACTION = "{http://www.onvif.org/ver10/device/wsdl}GetSystemDateAndTime"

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

    def _text(self, tag: str) -> str:
        # Any namespace: clients do not agree on the one of Created.
        return self._root.findtext(f".//{{*}}{tag}", default="")


class Camera:
    """The recorded answers, by action."""

    def __init__(self, recordings: Path) -> None:
        """Sort the exchanges: open to all, behind the account, or refused."""
        self._answers: dict[str, Answer] = {}
        self._open_actions: set[str] = set()
        self._refusal: Answer
        for file in sorted(recordings.glob("*.json")):
            sent, received = json.loads(file.read_text(encoding="utf-8"))["messages"]
            request = Request(sent["body"])
            answer = Answer(received["status"], received["body"])
            if request.has_login and not request.is_authorized:
                self._refusal = answer
                continue
            self._answers[request.action] = answer
            if not request.has_login:
                self._open_actions.add(request.action)

    def answer(self, request: Request, host: str) -> Answer:
        """Answer as the real camera would, at the address it was asked on."""
        if request.action not in self._open_actions and not request.is_authorized:
            return self._refusal
        if request.action not in self._answers:
            action = request.action.rpartition("}")[2]
            return Answer(400, NOT_IMPLEMENTED.format(action=action))
        status, body = self._answers[request.action]
        if request.action == CLOCK_ACTION:
            body = _set_clock(body)
        return Answer(status, body.replace(RECORDED_HOST, host))


def _set_clock(body: str) -> str:
    """Give the current time: Home Assistant warns about a camera that is late."""
    now = datetime.now(UTC)
    for part in ("Year", "Month", "Day", "Hour", "Minute", "Second"):
        value = getattr(now, part.lower())
        body = re.sub(rf"<tt:{part}>\d+<", f"<tt:{part}>{value}<", body)
    return body


class Handler(BaseHTTPRequestHandler):
    """The camera's HTTP server."""

    camera: Camera

    def do_POST(self) -> None:
        """Answer one SOAP request."""
        request = Request(self.rfile.read(int(self.headers["Content-Length"])))
        host = self.headers["Host"].partition(":")[0]
        status, body = self.camera.answer(request, host)
        self.log_message("%s -> %s", request.action, status)
        content = body.encode()
        self.send_response(status)
        self.send_header("Content-Type", "application/soap+xml; charset=utf-8")
        self.send_header("Content-Length", str(len(content)))
        self.end_headers()
        self.wfile.write(content)


if __name__ == "__main__":
    Handler.camera = Camera(Path(sys.argv[1]))
    ThreadingHTTPServer(("", PORT), Handler).serve_forever()
