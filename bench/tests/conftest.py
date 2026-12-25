"""The running bench, as the tests see it."""

from collections.abc import Callable
import time
from typing import Any

import pytest
import requests

HOME_ASSISTANT = "http://homeassistant:8123"
CLIENT_ID = f"{HOME_ASSISTANT}/"


class HomeAssistant:
    """Home Assistant's REST API, signed in as the test account."""

    def __init__(self, access_token: str) -> None:
        """Keep the token for every request."""
        self._session = requests.Session()
        self._session.headers["Authorization"] = f"Bearer {access_token}"

    def get(self, path: str) -> requests.Response:
        """Read from the API."""
        response = self._session.get(f"{HOME_ASSISTANT}/api/{path}", timeout=30)
        response.raise_for_status()
        return response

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
    return HomeAssistant(token.json()["access_token"])
