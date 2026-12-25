"""The running bench, as the tests see it."""

from collections.abc import Callable, Iterator
import json
import re
import time
from typing import Any
from urllib.parse import urljoin

import pytest
import requests
import websocket

HOME_ASSISTANT = "http://homeassistant:8123"
FRIGATE = "http://frigate:5000"
CLIENT_ID = f"{HOME_ASSISTANT}/"


class HomeAssistant:
    """Home Assistant's REST API, signed in as the test account."""

    def __init__(self, access_token: str) -> None:
        """Keep the token for every request."""
        self._access_token = access_token
        self._session = requests.Session()
        self._session.headers["Authorization"] = f"Bearer {access_token}"

    def get(self, path: str) -> requests.Response:
        """Read from the API."""
        response = self._session.get(f"{HOME_ASSISTANT}/api/{path}", timeout=30)
        response.raise_for_status()
        return response

    def entries(self, integration: str) -> list[dict[str, Any]]:
        """List what is installed of an integration."""
        return self.get(f"config/config_entries/entry?domain={integration}").json()

    def remove(self, entry: dict[str, Any]) -> None:
        """Uninstall one entry."""
        path = f"config/config_entries/entry/{entry['entry_id']}"
        response = self._session.delete(f"{HOME_ASSISTANT}/api/{path}", timeout=60)
        response.raise_for_status()

    def wait_for_camera(self) -> str:
        """Return the camera on show, once Home Assistant has it."""
        return wait_for(
            lambda: next(
                (
                    state["entity_id"]
                    for state in self.get("states").json()
                    if state["entity_id"].startswith("camera.")
                ),
                None,
            ),
            "The camera in Home Assistant",
        )

    def open_live_video(self, camera: str) -> str:
        """Open the live video, and return its address."""
        link = websocket.create_connection(
            f"{HOME_ASSISTANT.replace('http', 'ws')}/api/websocket", timeout=60
        )
        try:
            link.recv()
            link.send(json.dumps({"type": "auth", "access_token": self._access_token}))
            link.recv()
            link.send(
                json.dumps({"id": 1, "type": "camera/stream", "entity_id": camera})
            )
            answer = json.loads(link.recv())
        finally:
            link.close()
        assert answer["success"], answer
        return urljoin(HOME_ASSISTANT, answer["result"]["url"])

    def wait_for_video(self, live: str, pieces: int) -> list[bytes]:
        """Download the first pieces of a live video."""
        playlist = urljoin(live, _addresses(_download(live))[0])

        def download() -> list[bytes] | None:
            addresses = _addresses(_download(playlist))
            if len(addresses) < pieces:
                return None
            return [
                _download(urljoin(playlist, address)) for address in addresses[:pieces]
            ]

        return wait_for(download, "The live video")

    def start_flow(self, integration: str) -> dict[str, Any]:
        """Open an integration's setup dialog, and return its first screen."""
        return self._post("config/config_entries/flow", {"handler": integration})

    def answer_flow(
        self, flow: dict[str, Any], answers: dict[str, Any]
    ) -> dict[str, Any]:
        """Fill in a screen, and return the next one."""
        return self._post(f"config/config_entries/flow/{flow['flow_id']}", answers)

    def _post(self, path: str, body: dict[str, Any]) -> dict[str, Any]:
        response = self._session.post(
            f"{HOME_ASSISTANT}/api/{path}", json=body, timeout=60
        )
        response.raise_for_status()
        return response.json()


def _download(address: str) -> bytes:
    response = requests.get(address, timeout=30)
    response.raise_for_status()
    return response.content


def _addresses(playlist: bytes) -> list[str]:
    return re.findall(r"^(?!#)\S+", playlist.decode(), flags=re.MULTILINE)


def wait_for[T](find: Callable[[], T | None], what: str, seconds: int = 60) -> T:
    """Return what is found as soon as it is there."""
    deadline = time.monotonic() + seconds
    while time.monotonic() < deadline:
        if found := find():
            return found
        time.sleep(1)
    pytest.fail(f"{what}: still nothing after {seconds} seconds")


@pytest.fixture(scope="session")
def home_assistant() -> HomeAssistant:
    """Create the test account on a brand new Home Assistant, and sign in."""
    created = requests.post(
        f"{HOME_ASSISTANT}/api/onboarding/users",
        json={
            "client_id": CLIENT_ID,
            "name": "Bench",
            "username": "bench",
            "password": "bench",
            "language": "en",
        },
        timeout=30,
    )
    created.raise_for_status()
    token = requests.post(
        f"{HOME_ASSISTANT}/auth/token",
        data={
            "grant_type": "authorization_code",
            "code": created.json()["auth_code"],
            "client_id": CLIENT_ID,
        },
        timeout=30,
    )
    token.raise_for_status()
    signed_in = HomeAssistant(token.json()["access_token"])
    wait_for(
        lambda: signed_in.get("config").json()["state"] == "RUNNING",
        "Home Assistant running",
        seconds=180,
    )
    return signed_in


@pytest.fixture(autouse=True)
def _nothing_left_behind(home_assistant: HomeAssistant) -> Iterator[None]:
    """Uninstall what a scenario installed, so the next one starts from nothing."""
    yield
    for integration in ("easy_cameras", "onvif"):
        for entry in home_assistant.entries(integration):
            home_assistant.remove(entry)
