"""Home Assistant, Frigate and a simulated camera work together."""

import io
import os

from conftest import HomeAssistant, wait_for
from PIL import Image
import requests

CAMERA = {
    "host": "camera",
    "port": 2020,
    "username": "fixture-user",
    "password": "fixture-pass",
}


def test_home_assistant_should_run_the_pinned_version_when_the_bench_starts(
    home_assistant: HomeAssistant,
) -> None:
    config = wait_for(
        lambda: (
            (config := home_assistant.get("config").json())["state"] == "RUNNING"
            and config
        ),
        "Home Assistant running",
        seconds=180,
    )

    assert config["version"] == os.environ["HOME_ASSISTANT_VERSION"]


def test_frigate_should_run_the_pinned_version_when_the_bench_starts() -> None:
    version = requests.get("http://frigate:5000/api/version", timeout=30).text

    # Frigate adds its build to the version: 0.18.4-1a2b3c4.
    assert version.partition("-")[0] == os.environ["FRIGATE_VERSION"]


def test_easy_cameras_should_load_when_installed_from_its_dialog(
    home_assistant: HomeAssistant,
) -> None:
    confirmation = home_assistant.start_flow("easy_cameras")
    installed = home_assistant.answer_flow(confirmation, {})

    assert installed["type"] == "create_entry"
    [entry] = home_assistant.get(
        "config/config_entries/entry?domain=easy_cameras"
    ).json()
    assert entry["state"] == "loaded"


def test_onvif_should_refuse_the_camera_when_the_password_is_wrong(
    home_assistant: HomeAssistant,
) -> None:
    account = home_assistant.answer_flow(
        home_assistant.start_flow("onvif"), {"auto": False}
    )
    refused = home_assistant.answer_flow(account, CAMERA | {"password": "wrong"})

    assert refused["errors"] == {"password": "auth_failed"}


def test_onvif_should_show_the_picture_when_the_camera_is_added(
    home_assistant: HomeAssistant,
) -> None:
    account = home_assistant.answer_flow(
        home_assistant.start_flow("onvif"), {"auto": False}
    )
    added = home_assistant.answer_flow(account, CAMERA)
    assert added["type"] == "create_entry", added

    camera = wait_for(
        lambda: next(
            (
                state["entity_id"]
                for state in home_assistant.get("states").json()
                if state["entity_id"].startswith("camera.")
            ),
            None,
        ),
        "The camera in Home Assistant",
    )
    picture = Image.open(
        io.BytesIO(home_assistant.get(f"camera_proxy/{camera}").content)
    )

    # The size the recorded camera announces for its main stream.
    assert picture.size == (1280, 720)
