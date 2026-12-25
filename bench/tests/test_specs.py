"""Play the scenarios of specs/. A step checks all that its sentence says."""

import io
from typing import Any

from conftest import FRIGATE, HomeAssistant
from PIL import Image
from pytest_bdd import given, parsers, scenarios, then, when
import requests

CAMERA = {
    "host": "camera",
    "port": 2020,
    "username": "fixture-user",
    "password": "fixture-pass",
}

scenarios("/specs")


@when("I add Easy Cameras", target_fixture="screen")
def add(home_assistant: HomeAssistant) -> dict[str, Any]:
    return home_assistant.start_flow("easy_cameras")


@when("I confirm")
def confirm(home_assistant: HomeAssistant, screen: dict[str, Any]) -> None:
    home_assistant.answer_flow(screen, {})


@given("Easy Cameras is installed")
def installed(home_assistant: HomeAssistant) -> None:
    confirm(home_assistant, add(home_assistant))


@then("Home Assistant only asks to confirm")
def only_asks_to_confirm(screen: dict[str, Any]) -> None:
    assert (screen["type"], screen["data_schema"]) == ("form", [])


@then("Easy Cameras is running")
def is_running(home_assistant: HomeAssistant) -> None:
    [entry] = home_assistant.entries("easy_cameras")
    assert entry["state"] == "loaded"


@then("Home Assistant says it is already installed")
def is_already_installed(screen: dict[str, Any]) -> None:
    assert (screen["type"], screen["reason"]) == ("abort", "single_instance_allowed")


@given("Frigate knows no camera")
def frigate_knows_no_camera() -> None:
    assert requests.get(f"{FRIGATE}/api/config", timeout=30).json()["cameras"] == {}


@when(
    parsers.re("I add a camera with (?P<which>its|a wrong) password"),
    target_fixture="screen",
)
def add_a_camera(home_assistant: HomeAssistant, which: str) -> dict[str, Any]:
    account = home_assistant.answer_flow(
        home_assistant.start_flow("onvif"), {"auto": False}
    )
    password = CAMERA["password"] if which == "its" else "wrong"
    return home_assistant.answer_flow(account, CAMERA | {"password": password})


@then("its picture shows")
def picture_shows(home_assistant: HomeAssistant) -> None:
    camera = home_assistant.wait_for_camera()
    picture = home_assistant.get(f"camera_proxy/{camera}").content

    # The size the recorded camera announces for its main stream.
    assert Image.open(io.BytesIO(picture)).size == (1280, 720)


@then("its live video plays")
def live_video_plays(home_assistant: HomeAssistant) -> None:
    live = home_assistant.open_live_video(home_assistant.wait_for_camera())
    first, second = home_assistant.wait_for_video(live, pieces=2)

    # Two different pieces: the video moves on.
    assert first
    assert second not in (b"", first)


@then("the password is refused")
def password_is_refused(screen: dict[str, Any]) -> None:
    assert screen["errors"] == {"password": "auth_failed"}


@then("no camera is added")
def no_camera_is_added(home_assistant: HomeAssistant) -> None:
    assert home_assistant.entries("onvif") == []
