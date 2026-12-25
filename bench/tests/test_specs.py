"""Play every scenario of specs/ on the running bench.

A step does what its sentence says and nothing more: the sentence is all the
owner reads.
"""

import io
import os
from typing import Any

from conftest import HomeAssistant
from PIL import Image
from pytest_bdd import given, parsers, scenarios, then, when
import requests

FRIGATE = "http://frigate:5000"
CAMERA = {
    "host": "camera",
    "port": 2020,
    "username": "fixture-user",
    "password": "fixture-pass",
}

scenarios("/specs")


# Install Easy Cameras


@given("Easy Cameras is installed")
def installed(home_assistant: HomeAssistant) -> None:
    confirm(home_assistant, add(home_assistant))


@when("I add Easy Cameras", target_fixture="screen")
def add(home_assistant: HomeAssistant) -> dict[str, Any]:
    return home_assistant.start_flow("easy_cameras")


@then("Home Assistant asks to confirm, and nothing else")
def asks_to_confirm(screen: dict[str, Any]) -> None:
    assert (screen["type"], screen["data_schema"]) == ("form", [])


@when("I confirm")
def confirm(home_assistant: HomeAssistant, screen: dict[str, Any]) -> None:
    home_assistant.answer_flow(screen, {})


@then("Easy Cameras is installed and running")
def is_installed(home_assistant: HomeAssistant) -> None:
    [entry] = home_assistant.entries("easy_cameras")
    assert entry["state"] == "loaded"


@then("Home Assistant says it is already installed")
def is_already_installed(screen: dict[str, Any]) -> None:
    assert (screen["type"], screen["reason"]) == ("abort", "single_instance_allowed")


# What Home Assistant does on its own


@given("a simulated ONVIF camera on the network", target_fixture="camera")
def camera_on_the_network() -> dict[str, Any]:
    return CAMERA


@when(
    parsers.re(
        "I add the camera to Home Assistant with (?P<which>the right|a wrong) password"
    ),
    target_fixture="screen",
)
def add_the_camera(
    home_assistant: HomeAssistant, camera: dict[str, Any], which: str
) -> dict[str, Any]:
    if which == "a wrong":
        camera = camera | {"password": "wrong"}
    account = home_assistant.answer_flow(
        home_assistant.start_flow("onvif"), {"auto": False}
    )
    return home_assistant.answer_flow(account, camera)


@then("Home Assistant shows the camera's picture")
def shows_the_picture(home_assistant: HomeAssistant) -> None:
    camera = home_assistant.wait_for_camera()
    picture = home_assistant.get(f"camera_proxy/{camera}").content

    # The size the recorded camera announces for its main stream.
    assert Image.open(io.BytesIO(picture)).size == (1280, 720)


@given("Frigate knows no camera")
def frigate_knows_no_camera() -> None:
    assert requests.get(f"{FRIGATE}/api/config", timeout=30).json()["cameras"] == {}


@then("its live video plays in Home Assistant")
def live_video_plays(home_assistant: HomeAssistant) -> None:
    live = home_assistant.open_live_video(home_assistant.wait_for_camera())
    first, second = home_assistant.wait_for_video(live, pieces=2)

    # Two different pieces: the video moves on.
    assert first
    assert second not in (b"", first)


@then("Home Assistant refuses the password")
def refuses_the_password(screen: dict[str, Any]) -> None:
    assert screen["errors"] == {"password": "auth_failed"}


@then("no camera is added")
def no_camera_is_added(home_assistant: HomeAssistant) -> None:
    assert home_assistant.entries("onvif") == []


# The versions everything is tested with


@then("Home Assistant runs the version the tests are meant for")
def home_assistant_version(home_assistant: HomeAssistant) -> None:
    version = home_assistant.get("config").json()["version"]
    assert version == os.environ["HOME_ASSISTANT_VERSION"]


@then("Frigate runs the version the tests are meant for")
def frigate_version() -> None:
    version = requests.get(f"{FRIGATE}/api/version", timeout=30).text
    # Frigate adds its build to the version, after a dash.
    assert version.partition("-")[0] == os.environ["FRIGATE_VERSION"]
