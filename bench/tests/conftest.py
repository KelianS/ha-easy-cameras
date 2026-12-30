"""The running bench, as the tests see it."""

from collections.abc import Callable, Iterator
import contextlib
from itertools import zip_longest
import json
import os
from pathlib import Path
import re
import socket
import threading
import time
from typing import Any
from urllib.parse import urljoin

from paho.mqtt import publish
from playwright.sync_api import Browser, Page, sync_playwright
import pytest
import requests
import websocket
import yaml

# The steps played with a finger, in a browser.
pytest_plugins = ["camera_view"]

HOME_ASSISTANT = "http://homeassistant:8123"
FRIGATE = "http://frigate:5000"
CLIENT_ID = f"{HOME_ASSISTANT}/"
CAMERAS = ("camera", "v380", "blind")
PERSON = "frigate/front_door/person/snapshot"
PASSWORD = "fixture-pass"
# Frigate takes no password under 12 characters.
FRIGATE_ACCOUNT = {"username": "bench", "password": "fixture-frigate-pass"}

# Frigate 0.18 stops looking at every camera when one comes and goes within a second.
FRIGATE_SETTLES = 3

# The rest of its file is what a scenario set there.
OURS = {"mqtt", "detectors", "cameras", "version", "go2rtc"}

# Seen from here too: V380 Local, whose release waits in a folder of its own, and what
# Home Assistant keeps of its integrations.
V380_LOCAL = Path("/config/custom_components/v380_local")
STORED = Path("/config/.storage/core.config_entries")

# What Home Assistant's own dialog creates once Easy Cameras is picked in it.
DASHBOARD = "dashboard-cameras"
STRATEGY = "easy-cameras"

PHONE = {
    "viewport": {"width": 390, "height": 844},
    "has_touch": True,
    "is_mobile": True,
}


def ask_camera(camera: str, what: str) -> str:
    """Put the bench's hand on a simulated camera, as its Control lets it."""
    return requests.get(f"http://{camera}:9999/{what}", timeout=30).text


class HomeAssistant:
    """Home Assistant's REST API, signed in as the test account."""

    def __init__(self, access_token: str) -> None:
        """Keep the token for every request."""
        self._access_token = access_token
        self._session = requests.Session()
        self._session.headers["Authorization"] = f"Bearer {access_token}"
        self._page: dict[str, Any] | None = None
        self._page_changes: tuple[str, Any] = ("", None)

    def open_browser(self, browser: Browser, **look: Any) -> Page:
        """Open a page of a browser signed in to this account."""
        account = {
            "hassUrl": HOME_ASSISTANT,
            "access_token": self._access_token,
            "expires": (time.time() + 3600) * 1000,
        }
        kept = [{"name": "hassTokens", "value": json.dumps(account)}]
        return browser.new_page(
            **look,
            storage_state={
                "origins": [{"origin": HOME_ASSISTANT, "localStorage": kept}]
            },
        )

    def get(self, path: str) -> requests.Response:
        """Read from the API."""
        response = self._session.get(f"{HOME_ASSISTANT}/api/{path}", timeout=30)
        response.raise_for_status()
        return response

    def entries(self, integration: str) -> list[dict[str, Any]]:
        """List what is installed of an integration."""
        return self.get(f"config/config_entries/entry?domain={integration}").json()

    def links(self, integration: str) -> list[str]:
        """List the addresses shown on the devices of an integration."""
        entries = [entry["entry_id"] for entry in self.entries(integration)]
        return [
            device["configuration_url"]
            for device in self.ask("config/device_registry/list")
            if device["primary_config_entry"] in entries
        ]

    def remove(self, entry: dict[str, Any]) -> None:
        """Uninstall one entry."""
        self.delete(f"config/config_entries/entry/{entry['entry_id']}")

    def delete(self, path: str) -> None:
        """Delete through the API."""
        response = self._session.delete(f"{HOME_ASSISTANT}/api/{path}", timeout=60)
        response.raise_for_status()

    def cameras(self, all_kinds: bool = False) -> list[dict[str, Any]]:
        """List the camera pictures Home Assistant has, hidden ones included."""
        return [
            state
            for state in self.get("states").json()
            if all_kinds or state["entity_id"].startswith("camera.")
        ]

    def visible_cameras(self) -> list[str]:
        """List the names of the cameras Home Assistant shows by itself."""
        hidden = {
            entity["entity_id"]
            for entity in self.ask("config/entity_registry/list")
            if entity["hidden_by"]
        }
        return [
            camera["attributes"]["friendly_name"]
            for camera in self.cameras()
            if camera["entity_id"] not in hidden
        ]

    def ask(self, question: str, **details: Any) -> Any:
        """Ask what the pages ask."""
        answer = self.answer(question, **details)
        assert answer["success"], answer
        return answer["result"]

    def answer(self, question: str, **details: Any) -> dict[str, Any]:
        """Ask what the pages ask, and return the answer even when it is a refusal."""
        link = websocket.create_connection(
            f"{HOME_ASSISTANT.replace('http', 'ws')}/api/websocket", timeout=60
        )
        try:
            link.recv()
            link.send(json.dumps({"type": "auth", "access_token": self._access_token}))
            link.recv()
            link.send(json.dumps({"id": 1, "type": question, **details}))
            return json.loads(link.recv())
        finally:
            link.close()

    def cameras_page(self) -> dict[str, Any]:
        """Return the Cameras page, as a browser that stays open on it shows it."""
        if self._page is None:
            stored = self.ask("lovelace/config", url_path=DASHBOARD)
            assert stored == {"strategy": {"type": f"custom:{STRATEGY}"}}
            self._page_changes = (self.ask("easy_cameras/page")["changes"], None)
        # What page.js does: it asks again only when told of a change.
        watched, seen = self._page_changes
        told = self._session.get(f"{HOME_ASSISTANT}/api/states/{watched}", timeout=30)
        now = told.json() if told.ok else {"state": "unavailable"}
        if self._page is None or (now != seen and now["state"] != "unavailable"):
            answer = self.ask("easy_cameras/page")
            self._page = answer["page"]
            self._page_changes = (answer["changes"], now)
        return self._page

    def add_cameras_page(self) -> None:
        """Do what Home Assistant's dialog does once Easy Cameras is picked in it."""
        self.ask(
            "lovelace/dashboards/create",
            url_path=DASHBOARD,
            title="Cameras",
            icon="mdi:cctv",
            mode="storage",
            require_admin=False,
            show_in_sidebar=True,
        )
        self.ask(
            "lovelace/config/save",
            url_path=DASHBOARD,
            config={"strategy": {"type": f"custom:{STRATEGY}"}},
        )

    def forget_dashboards(self) -> None:
        """Close the browser, and delete the Cameras page and the user's own."""
        self._page = None
        for dashboard in self.ask("lovelace/dashboards/list"):
            self.ask("lovelace/dashboards/delete", dashboard_id=dashboard["id"])

    def notices(self, about: str) -> list[dict[str, Any]]:
        """List the notices of a kind that Home Assistant shows."""
        return [
            notice
            for notice in self.ask("repairs/list_issues")["issues"]
            if notice["translation_key"] == about
        ]

    def texts(self, category: str, language: str = "en") -> dict[str, str]:
        """Return what Easy Cameras says in a language, by where it says it."""
        said = self.ask(
            "frontend/get_translations",
            language=language,
            category=category,
            integration=["easy_cameras"],
        )["resources"]
        return {
            place.removeprefix(f"component.easy_cameras.{category}."): text
            for place, text in said.items()
        }

    def open_live_video(self, camera: str) -> str:
        """Open the live video, and return its address."""
        answer = self.ask("camera/stream", entity_id=camera)
        return urljoin(HOME_ASSISTANT, answer["url"])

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

    def open(self, integration: str) -> Dialog:
        """Open an integration's setup dialog."""
        return Dialog(self, "config/config_entries/flow", integration)

    def open_add_camera(self) -> Dialog:
        """Press "Add a camera", and wait for the end of the search."""
        [entry] = self.entries("easy_cameras")
        return Dialog(
            self,
            "config/config_entries/subentries/flow",
            [entry["entry_id"], "camera"],
        )

    def post(self, path: str, body: dict[str, Any]) -> dict[str, Any]:
        """Send to the API."""
        response = self._session.post(
            f"{HOME_ASSISTANT}/api/{path}", json=body, timeout=120
        )
        assert response.ok, response.text
        return response.json()


class Dialog:
    """One of Home Assistant's dialogs, and the screen it shows."""

    def __init__(
        self, home_assistant: HomeAssistant, path: str, what: Any, **more: str
    ) -> None:
        """Open it."""
        self._home_assistant = home_assistant
        self._path = path
        self.shown: dict[str, dict[str, Any]] = {}
        self.screen: dict[str, Any] = home_assistant.post(
            path, {"handler": what, **more}
        )
        self._wait()

    def answer(self, **answers: Any) -> None:
        """Fill in the screen, and wait for the next one."""
        self.press(**answers)
        self._wait()

    def press(self, **answers: Any) -> None:
        """Fill in the screen, without waiting for what comes."""
        self.screen = self._home_assistant.post(self._here, answers)

    def choose(self, option: str) -> None:
        """Press one of the buttons of the screen."""
        assert option in self.screen["menu_options"]
        self.answer(next_step_id=option)

    def close(self) -> None:
        """Close it before the end."""
        self._home_assistant.delete(self._here)

    def options(self, field: str) -> list[dict[str, str]]:
        """List the choices of a field."""
        [found] = [
            asked for asked in self.screen["data_schema"] if asked["name"] == field
        ]
        return found["selector"]["select"]["options"]

    @property
    def _here(self) -> str:
        return f"{self._path}/{self.screen['flow_id']}"

    def _wait(self) -> None:
        def screen() -> dict[str, Any] | None:
            if self.screen["type"] == "progress":
                self.screen = self._home_assistant.get(self._here).json()
            return None if self.screen["type"] == "progress" else self.screen

        wait_for(screen, "The next screen")
        self.shown[self.screen.get("step_id", "")] = self.screen


def ask_frigate(
    method: str, path: str, headers: dict[str, str] | None = None, **details: Any
) -> Any:
    """Ask Frigate directly."""
    response = requests.request(
        method,
        f"{FRIGATE}/api/{path}",
        timeout=60,
        headers={"X-Cache-Bypass": "1"} | (headers or {}),
        **details,
    )
    response.raise_for_status()
    return response.json()


def frigate_cameras() -> dict[str, Any]:
    """Return what Frigate knows of its cameras."""
    return ask_frigate("GET", "config")["cameras"]


def announce(topic: str, what: bytes = b"", kept: bool = True) -> None:
    """Say what Frigate says, to who listens and who comes later; or take it back."""
    publish.single(topic, what, retain=kept, hostname="mosquitto")


class FrigateLine:
    """The line between Home Assistant and Frigate, that a scenario can cut."""

    PORT = 5000
    # Where Frigate asks who is there, behind a certificate it made itself.
    GUARDED_PORT = 8971
    VIDEO_PORT = 8554

    def __init__(self) -> None:
        """Open the line."""
        self.is_cut = False
        # What is answered in Frigate's place to a request, if anything.
        self._refuses: Callable[[str], str | None] | None = None
        self._calls: set[socket.socket] = set()
        for port in (self.PORT, self.GUARDED_PORT, self.VIDEO_PORT):
            listener = socket.create_server(("", port))
            threading.Thread(target=self._listen, args=(listener,), daemon=True).start()

    def cut(self) -> None:
        """Hang up on Home Assistant, and stop answering."""
        self.is_cut = True
        self._hang_up_all()

    def refuse(self, how: Callable[[str], str | None]) -> None:
        """Answer in Frigate's place each request that `how` gives an answer to."""
        self._refuses = how
        self._hang_up_all()

    def mend(self) -> None:
        """Let everything through again."""
        self.is_cut, self._refuses = False, None

    def _hang_up_all(self) -> None:
        for call in list(self._calls):
            _hang_up(call)

    def _listen(self, listener: socket.socket) -> None:
        port = listener.getsockname()[1]
        while True:
            caller, _ = listener.accept()
            if self.is_cut:
                caller.close()
                continue
            threading.Thread(
                target=self._connect, args=(caller, port), daemon=True
            ).start()

    def _connect(self, caller: socket.socket, port: int) -> None:
        self._calls.add(caller)
        with contextlib.suppress(OSError):
            # Until the call ends, even if the line is mended meanwhile.
            refuses = self._refuses if port == self.PORT else None
            if refuses:
                asked = caller.recv(65536)
                if refusal := refuses(asked.decode(errors="replace")):
                    caller.sendall(
                        f"HTTP/1.1 {refusal}\r\nContent-Length: 0\r\n"
                        "Connection: close\r\n\r\n".encode()
                    )
                    caller.shutdown(socket.SHUT_WR)
                    while caller.recv(65536):
                        pass
                    caller.close()
                    return
            frigate = socket.create_connection(("frigate", port))
            self._calls.add(frigate)
            if refuses:
                # One request a connection: Home Assistant shares them.
                frigate.sendall(
                    asked.replace(b"\r\n\r\n", b"\r\nConnection: close\r\n\r\n", 1)
                )
            threading.Thread(target=_copy, args=(frigate, caller), daemon=True).start()
            _copy(caller, frigate)


def _copy(source: socket.socket, target: socket.socket) -> None:
    with contextlib.suppress(OSError):
        while data := source.recv(65536):
            target.sendall(data)
    _hang_up(source)
    _hang_up(target)


def _hang_up(call: socket.socket) -> None:
    with contextlib.suppress(OSError):
        call.shutdown(socket.SHUT_RDWR)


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


# The scenarios that take the longest in CI, about three times as long as the others.
LONG = {
    "test_a_camera_sent_to_frigate_before",
    "test_a_camera_sent_to_frigate_before_and_someone_who_is_not_an_administrator",
    "test_a_camera_that_does_not_answer_every_question_1",
    "test_a_camera_that_frigate_has_stops_answering",
    "test_a_car_drives_by",
    "test_a_new_camera_is_not_watched",
    "test_add_a_camera_back_without_easy_cameras",
    "test_camera_should_leave_frigate_when_it_stopped_answering_as_it_took_it",
    "test_choice_should_hold_when_it_is_saved_again_after_a_failure",
    "test_frigate_should_restart_once_when_several_ask_for_it",
    "test_reload_should_be_one_when_a_second_camera_leaves_before_it",
    "test_reload_should_wait_for_frigate_when_an_answer_fails",
    "test_remove_one_camera_of_two",
    "test_stop_recording",
}


def pytest_collection_modifyitems(items: list[pytest.Item]) -> None:
    """Keep one part of the tests, when several benches share them: PART=2/4.

    The long ones are dealt first, each test to the part with the least to do.
    """
    part, parts = map(int, os.environ.get("PART", "1/1").split("/"))
    loads = [0] * parts
    kept = set()
    for item in sorted(items, key=lambda item: item.name not in LONG):
        lightest = loads.index(min(loads))
        loads[lightest] += 3 if item.name in LONG else 1
        if lightest == part - 1:
            kept.add(item)
    # Frigate is slow to forget the cameras of a scenario: where the part allows, one that
    # gives it none comes between two that do, those of frigate.feature.
    gives, others = [], []
    for item in items:
        if item in kept:
            # pytest-bdd documents a scenario with the file it comes from.
            of_frigate = "/frigate.feature:" in str(item.function.__doc__)
            (gives if of_frigate else others).append(item)
    items[:] = [item for two in zip_longest(gives, others) for item in two if item]


def _signed_in(code: str) -> HomeAssistant:
    token = requests.post(
        f"{HOME_ASSISTANT}/auth/token",
        data={"grant_type": "authorization_code", "code": code, "client_id": CLIENT_ID},
        timeout=30,
    )
    token.raise_for_status()
    return HomeAssistant(token.json()["access_token"])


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
    signed_in = _signed_in(created.json()["auth_code"])
    wait_for(
        lambda: signed_in.get("config").json()["state"] == "RUNNING",
        "Home Assistant running",
        seconds=180,
    )
    # Its pages open only once these questions are answered.
    for question in ("core_config", "analytics", "integration"):
        signed_in.post(
            f"onboarding/{question}",
            {"client_id": CLIENT_ID, "redirect_uri": CLIENT_ID}
            if question == "integration"
            else {},
        )
    return signed_in


@pytest.fixture
def someone_else(home_assistant: HomeAssistant) -> Iterator[HomeAssistant]:
    """Sign in as a user who is not an administrator."""
    account = {"username": "someone", "password": "someone"}
    user = home_assistant.ask(
        "config/auth/create", name="Someone", group_ids=["system-users"]
    )["user"]["id"]
    home_assistant.ask(
        "config/auth_provider/homeassistant/create", user_id=user, **account
    )
    login = f"{HOME_ASSISTANT}/auth/login_flow"
    asked = requests.post(
        login,
        json={
            "client_id": CLIENT_ID,
            "handler": ["homeassistant", None],
            "redirect_uri": CLIENT_ID,
        },
        timeout=30,
    ).json()
    answer = requests.post(
        f"{login}/{asked['flow_id']}",
        json=account | {"client_id": CLIENT_ID},
        timeout=30,
    ).json()
    yield _signed_in(answer["result"])
    home_assistant.ask("config/auth/delete", user_id=user)


@pytest.fixture
def phone(home_assistant: HomeAssistant, browser: Browser) -> Iterator[Page]:
    """Hold the phone of who set Home Assistant up."""
    page = home_assistant.open_browser(browser, **PHONE)
    yield page
    page.close()


@pytest.fixture
def their_phone(someone_else: HomeAssistant, browser: Browser) -> Iterator[Page]:
    """Hold the phone of someone who is not an administrator."""
    page = someone_else.open_browser(browser, **PHONE)
    yield page
    page.close()


@pytest.fixture(scope="session")
def frigate_line() -> FrigateLine:
    """Stand between Home Assistant and Frigate."""
    return FrigateLine()


@pytest.fixture(autouse=True)
def _nothing_left_behind(
    home_assistant: HomeAssistant, frigate_line: FrigateLine
) -> Iterator[None]:
    """Uninstall what a scenario installed, so the next one starts from nothing."""
    for camera in CAMERAS:
        ask_camera(camera, "on")
    yield
    # A stream's address holds the password: Home Assistant must never log it.
    logged = json.dumps(home_assistant.ask("system_log/list"))
    assert PASSWORD not in logged
    assert FRIGATE_ACCOUNT["password"] not in logged
    home_assistant.forget_dashboards()
    frigate_line.mend()
    announce(PERSON)
    for seen in ask_frigate("GET", "events"):
        ask_frigate("DELETE", f"events/{seen['id']}")
    frigate = ask_frigate("GET", "config")
    if frigate["cameras"]:
        time.sleep(FRIGATE_SETTLES)
    for camera in frigate["cameras"]:
        ask_frigate("DELETE", f"cameras/{camera}")
    if mine := yaml.safe_load(ask_frigate("GET", "config/raw")).keys() - OURS:
        ask_frigate(
            "PUT",
            "config/set",
            json={"requires_restart": 0, "config_data": dict.fromkeys(mine, "")},
        )
    if relays := frigate["go2rtc"].get("streams"):
        forget = {"go2rtc": {"streams": dict.fromkeys(relays, "")}}
        ask_frigate(
            "PUT", "config/set", json={"requires_restart": 0, "config_data": forget}
        )
    for integration in ("easy_cameras", "v380_local", "onvif", "frigate"):
        for entry in home_assistant.entries(integration):
            home_assistant.remove(entry)
    ask_frigate("DELETE", f"users/{FRIGATE_ACCOUNT['username']}")


@pytest.fixture(scope="session")
def browser() -> Iterator[Browser]:
    """Open a browser."""
    with sync_playwright() as playwright:
        yield playwright.chromium.launch()
