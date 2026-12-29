"""Play the scenarios of specs/. A step checks all that its sentence says."""

import base64
from collections.abc import Callable
from datetime import datetime
import io
import json
import random
import re
import socket
import time
from typing import Any
from urllib.parse import parse_qs, unquote, urljoin, urlsplit
import warnings

from conftest import (
    DASHBOARD,
    FRIGATE_ACCOUNT,
    FRIGATE_SETTLES,
    HOME_ASSISTANT,
    PASSWORD,
    PERSON,
    STRATEGY,
    Dialog,
    FrigateLine,
    HomeAssistant,
    announce,
    ask_camera,
    ask_frigate,
    frigate_cameras,
    wait_for,
)
from PIL import Image
import pytest
from pytest_bdd import given, parsers, scenarios, then, when
import requests
import yaml

ACCOUNT = {"username": "fixture-user", "password": PASSWORD}
NAME = "Front door"

# What the recorded camera announces for its two video streams.
LARGE, LIGHT = (1280, 720), (640, 360)

PHOTO_COMES_AFTER = 2

# How Frigate calls what the scenarios name.
KINDS = {"people": "person", "cars": "car"}

MY_DAYS = 45
# What someone who knows Frigate writes in it.
MY_FRIGATE = f"""\
# My notes on this house.
mqtt:
  host: mosquitto
detectors:
  cpu:
    type: cpu
record:
  detections:
    retain:
      days: {MY_DAYS} # Not the 10 days Frigate starts with.
go2rtc:
  streams:
    garden:
      - rtsp://v380:554/live/ch00_1
cameras:
  garden:
    friendly_name: Garden
    ffmpeg:
      inputs:
        - path: rtsp://127.0.0.1:8554/garden
          input_args: preset-rtsp-restream
          roles: [detect]
    motion:
      # The neighbour's tree.
      mask:
        tree:
          coordinates: 0,0,0.2,0,0.2,0.3,0,0.3
    zones:
      gate:
        coordinates: 0.5,0.5,0.9,0.5,0.9,0.9,0.5,0.9
version: 0.18-0
"""

scenarios("/specs")


def address(name: str) -> str:
    return socket.gethostbyname(name)


# Install


@when("I add Easy Cameras", target_fixture="dialog")
def add_easy_cameras(home_assistant: HomeAssistant) -> Dialog:
    return home_assistant.open("easy_cameras")


@then("Home Assistant only asks to confirm")
def only_asks_to_confirm(dialog: Dialog) -> None:
    assert (dialog.screen["type"], dialog.screen["data_schema"]) == ("form", [])


@when("I confirm")
def confirm(dialog: Dialog) -> None:
    dialog.answer()


@given("Easy Cameras is installed")
def installed(home_assistant: HomeAssistant) -> None:
    confirm(add_easy_cameras(home_assistant))


def offered() -> list[str]:
    """Return what Home Assistant's pages load of Easy Cameras."""
    pages = requests.get(HOME_ASSISTANT, timeout=30).text
    assert "__haLoadExtraModules" in pages
    return re.findall(r'import\("(/easy_cameras/[^"]+)"\)', pages)


@then("Home Assistant offers the Cameras page among its dashboards")
def offers_the_page(home_assistant: HomeAssistant) -> None:
    [address] = offered()
    said = parse_qs(urlsplit(address).query)
    assert said["title"] == ["Cameras"]
    assert said["description"] == ["All your cameras on one page"]
    script = requests.get(f"{HOME_ASSISTANT}{address}", timeout=30)
    assert script.headers["Content-Type"].startswith("text/javascript")
    # How the dialog lists it, then how Home Assistant finds it.
    listed = script.text.partition("window.customStrategies.push(")[2]
    assert f'type: "{STRATEGY}"' in listed
    assert 'strategyType: "dashboard"' in listed
    assert f'define("ll-strategy-dashboard-{STRATEGY}"' in script.text
    # And once added, it has something to show.
    home_assistant.add_cameras_page()
    assert "markdown" in [card["type"] for card in page(home_assistant)]


@then("Home Assistant no longer offers the Cameras page")
def no_longer_offers_the_page() -> None:
    assert offered() == []


@then("I am told how to add the Cameras page")
def told_how_to_add_the_page(home_assistant: HomeAssistant, dialog: Dialog) -> None:
    # Where the dialog ends, and in a notice for who closed it without reading.
    where = f"camera.create_entry.{dialog.screen['description']}"
    [script] = offered()
    listed = requests.get(f"{HOME_ASSISTANT}{script}", timeout=30).text
    [name] = re.findall(r'name: "(.+)"', listed)
    [notice] = home_assistant.notices("add_page")
    for text, links in (
        (
            home_assistant.texts("config_subentries")[where],
            dialog.screen["description_placeholders"],
        ),
        (
            home_assistant.texts("issues")["add_page.description"],
            notice["translation_placeholders"],
        ),
    ):
        assert "Settings > Dashboards" in text
        assert f"pick **{name}** at the bottom, then **Create**" in text
        assert "press **Add dashboard**" in text
        # With this target, the link loads Home Assistant anew, with our script.
        assert '<a href="/config/lovelace/dashboards" target="_top">' in text.format(
            **links
        )


@given("the Cameras page is in my menu")
@when("I add it from Home Assistant's dashboards")
def add_the_page(home_assistant: HomeAssistant) -> None:
    home_assistant.add_cameras_page()


@then("I am no longer told to add it")
def no_longer_told_to_add_it(home_assistant: HomeAssistant) -> None:
    assert home_assistant.notices("add_page") == []


@then("Easy Cameras looks for my first camera")
def looks_for_my_first_camera(home_assistant: HomeAssistant, dialog: Dialog) -> None:
    kind, flow = dialog.screen["next_flow"]
    assert kind == "config_subentries_flow"
    search = home_assistant.get(f"config/config_entries/subentries/flow/{flow}").json()
    assert search["progress_action"] == "search"


@then("Home Assistant says it is already installed")
def is_already_installed(dialog: Dialog) -> None:
    assert dialog.screen["reason"] == "single_instance_allowed"


@when("I uninstall Easy Cameras")
def uninstall(home_assistant: HomeAssistant) -> None:
    [entry] = home_assistant.entries("easy_cameras")
    home_assistant.remove(entry)


# Find


@when("I add a camera", target_fixture="dialog")
def add_a_camera(home_assistant: HomeAssistant) -> Dialog:
    return home_assistant.open_add_camera()


@then("my camera is in the list, by its name")
def in_the_list_by_its_name(dialog: Dialog) -> None:
    here = address("camera")
    assert {"value": here, "label": f"Tapo C200 ({here})"} in dialog.options("camera")


@then("the quiet camera is in the list, by its address")
def in_the_list_by_its_address(dialog: Dialog) -> None:
    here = address("v380")
    [label] = [
        choice["label"]
        for choice in dialog.options("camera")
        if choice["value"] == here
    ]
    assert here in label


@when(
    parsers.re("I type the address of (?P<what>my camera|something else)"),
    target_fixture="dialog",
)
def type_an_address(home_assistant: HomeAssistant, what: str) -> Dialog:
    dialog = add_a_camera(home_assistant)
    dialog.answer(camera="not_listed")
    dialog.answer(address="camera" if what == "my camera" else "mosquitto")
    return dialog


@then("I am asked for its password")
def asked_for_its_password(dialog: Dialog) -> None:
    assert dialog.screen["step_id"] == "account"


# Sign in


def sign_in(
    home_assistant: HomeAssistant, camera: str = "camera", **answers: str
) -> Dialog:
    dialog = add_a_camera(home_assistant)
    pick(dialog, camera, **answers)
    return dialog


def pick(dialog: Dialog, camera: str = "camera", **answers: str) -> None:
    dialog.answer(camera=address(camera))
    dialog.answer(**({"name": NAME} | ACCOUNT | answers))


when('I pick it, call it "Front door" and type its password')(pick)


@when("I type a wrong password", target_fixture="dialog")
def type_a_wrong_password(home_assistant: HomeAssistant) -> Dialog:
    return sign_in(home_assistant, password="wrong")


@when("I type the password of a camera that gives no picture", target_fixture="dialog")
def type_the_password_of_a_blind_camera(home_assistant: HomeAssistant) -> Dialog:
    return sign_in(home_assistant, "blind")


@then(
    parsers.re(
        "I am told that "
        "(?P<what>no camera answers there|the password is refused|there is no picture"
        "|Home Assistant cannot read this camera)"
    )
)
def told(dialog: Dialog, what: str) -> None:
    error = {
        "no camera answers there": "no_camera",
        "the password is refused": "auth_failed",
        "there is no picture": "no_picture",
        "Home Assistant cannot read this camera": "onvif_error",
    }
    assert dialog.screen["errors"] == {"base": error[what]}


@then("the camera refused the password only once")
def refused_only_once() -> None:
    assert ask_camera("camera", "refusals") == "1"


@when("I type the password of the quiet camera", target_fixture="dialog")
def type_the_password_of_the_quiet_camera(home_assistant: HomeAssistant) -> Dialog:
    return sign_in(home_assistant, "v380")


# Check the picture


@then("I see its picture")
def see_its_picture(home_assistant: HomeAssistant, dialog: Dialog) -> None:
    step = f"camera.step.{dialog.screen['step_id']}.description"
    assert "![]({picture})" in home_assistant.texts("config_subentries")[step]
    link = dialog.screen["description_placeholders"]["picture"]
    # Without signing in: the dialog shows it as a plain image.
    picture = requests.get(f"{HOME_ASSISTANT}{link}", timeout=30)
    assert Image.open(io.BytesIO(picture.content)).size == LARGE


@when("I say it is the right one")
def right_one(dialog: Dialog) -> None:
    dialog.choose("finish")
    assert dialog.screen["type"] == "create_entry"


@when("I say it is not the right one", target_fixture="dialog")
def not_the_right_one(home_assistant: HomeAssistant) -> Dialog:
    dialog = sign_in(home_assistant)
    dialog.choose("other")
    return dialog


@then("I am back to the list")
def back_to_the_list(dialog: Dialog) -> None:
    in_the_list_by_its_name(dialog)


@when("I close the window in front of the picture")
def close_the_window(home_assistant: HomeAssistant) -> None:
    dialog = sign_in(home_assistant)
    assert dialog.screen["step_id"] == "check"
    dialog.close()


@when(
    parsers.re('I add the camera "Front door"(, and choose (?P<kinds>.+))?'),
    target_fixture="dialog",
)
def add_the_camera(home_assistant: HomeAssistant, kinds: str | None = None) -> Dialog:
    dialog = sign_in(home_assistant)
    dialog.choose("finish")
    choose(dialog, kinds)
    return dialog


def choose(dialog: Dialog, kinds: str | None = None) -> None:
    """Answer what is asked when a camera goes to Frigate, if it goes there."""
    if dialog.screen.get("step_id") == "looks_for":
        # With nothing chosen, a press is enough.
        dialog.answer(**({"everyday": named(kinds)} if kinds else {}))
    elif dialog.screen.get("step_id") == "frigate_had_it":
        dialog.answer()


def named(kinds: str) -> list[str]:
    """Return what Frigate calls "people and cars"."""
    return [KINDS[kind] for kind in kinds.split(" and ")]


@then("I was asked what Frigate should look for, with nothing chosen")
def asked_what_to_look_for(home_assistant: HomeAssistant, dialog: Dialog) -> None:
    texts = home_assistant.texts("config_subentries")
    assert texts["camera.step.looks_for.title"] == "What should Frigate look for?"
    asked = dialog.shown["looks_for"]["data_schema"]
    assert [field["default"] for field in asked] == [[], []]
    assert not any(field.get("description") for field in asked)
    everyday, others = [
        field["selector"]["select"]["options"]
        for field in asked
    ]
    said = home_assistant.texts("selector")
    assert [said[f"kind.options.{kind}"] for kind in everyday[:3]] == [
        "People",
        "Cars",
        "Cats",
    ]
    # All that Frigate knows, each once.
    config = ask_frigate("GET", "config")
    [detector] = config["detectors"].values()
    details = set(config["model"]["all_attributes"])
    known = set(detector["model"]["labelmap"].values())
    assert sorted(everyday + others) == sorted(known - details)


@when('I add the camera "Garden", and choose people')
def add_another_camera(home_assistant: HomeAssistant) -> None:
    ask_camera("blind", "another")
    dialog = sign_in(home_assistant, "blind", name="Garden")
    dialog.choose("finish")
    choose(dialog, "people")
    assert dialog.screen["type"] == "create_entry", dialog.screen


# In Home Assistant


@then("no camera is added")
def no_camera_is_added(home_assistant: HomeAssistant) -> None:
    wait_for(lambda: not home_assistant.cameras(), "No camera", seconds=10)
    assert home_assistant.entries("onvif") == []


@given("Home Assistant already has my camera")
def home_assistant_already_has_it(home_assistant: HomeAssistant) -> None:
    dialog = home_assistant.open("onvif")
    dialog.answer(auto=False)
    # Before 2026.12, this form also asks for a name.
    known = {"host": address("camera"), "port": 2020, "name": "Tapo"} | ACCOUNT
    asked = {field["name"] for field in dialog.screen["data_schema"]}
    dialog.answer(**{field: known[field] for field in asked})
    assert dialog.screen["type"] == "create_entry"


@when("I add it to Home Assistant without Easy Cameras")
def add_it_without_easy_cameras(home_assistant: HomeAssistant) -> None:
    wait_for(lambda: not home_assistant.entries("onvif"), "The camera leaving")
    home_assistant_already_has_it(home_assistant)


@then("Home Assistant shows my camera")
def shows_my_camera(home_assistant: HomeAssistant) -> None:
    def shown() -> bool:
        # Frigate counts for a while the one that was removed.
        states = [camera["state"] for camera in home_assistant.cameras()]
        return len(states) == 1 and states != ["unavailable"]

    wait_for(shown, "The camera")
    assert len(home_assistant.visible_cameras()) == 1
    # Not a camera of Frigate's: the one just added.
    [entry] = home_assistant.entries("onvif")
    [camera] = home_assistant.cameras()
    known = home_assistant.ask(
        "config/entity_registry/get", entity_id=camera["entity_id"]
    )
    assert known["config_entry_id"] == entry["entry_id"]


@then('Home Assistant calls it "Front door"')
def calls_it_by_its_name(home_assistant: HomeAssistant) -> None:
    assert home_assistant.visible_cameras() == [NAME]


@when("I give Home Assistant the new address of the camera")
def give_its_new_address(home_assistant: HomeAssistant) -> None:
    [entry] = home_assistant.entries("onvif")
    # The simulated camera also answers to its name.
    dialog = Dialog(
        home_assistant,
        "config/config_entries/flow",
        "onvif",
        entry_id=entry["entry_id"],
    )
    dialog.answer(host="camera", port=2020, **ACCOUNT)
    assert dialog.screen["reason"] == "reconfigure_successful", dialog.screen
    wait_for(
        lambda: "http://camera:2020" in home_assistant.links("onvif"),
        "Home Assistant reading the camera there",
    )


@then('Frigate looks for "Front door" at that address')
def frigate_looks_at_that_address() -> None:
    frigate_looks_for("people", "small")
    relays = ask_frigate("GET", "config/raw_paths")["go2rtc"]["streams"]
    sources = [urlsplit(source) for [source] in relays.values()]
    assert [source.hostname for source in sources] == ["camera", "camera"]


@then("Home Assistant has my camera only once")
def home_assistant_has_it_once(home_assistant: HomeAssistant) -> None:
    [entry] = home_assistant.entries("onvif")
    assert entry["state"] == "loaded"
    assert len(home_assistant.cameras()) == 1


def blocks(home_assistant: HomeAssistant) -> list[list[dict[str, Any]]]:
    """Return the cards the Cameras page shows now, one above the other in each block."""
    home = home_assistant.cameras_page()["views"][0]
    states = {
        state["entity_id"]: state["state"]
        for state in home_assistant.cameras(all_kinds=True)
    }

    def is_met(condition: dict[str, Any]) -> bool:
        match condition["condition"]:
            case "and":
                return all(map(is_met, condition["conditions"]))
            case "or":
                return any(map(is_met, condition["conditions"]))
            case "not":
                return not all(map(is_met, condition["conditions"]))
        state = states.get(condition["entity"], "unknown")
        if "state" in condition:
            return state == condition["state"]
        return state not in condition["state_not"]

    def shown(cards: list[dict[str, Any]]) -> list[dict[str, Any]]:
        return [card for card in cards if all(map(is_met, card.get("visibility", [])))]

    return [
        [
            card | {"badges": shown(card.get("badges", []))}
            for card in shown(section["cards"])
        ]
        for section in home["sections"]
    ]


def page(home_assistant: HomeAssistant) -> list[dict[str, Any]]:
    """Return the cards the Cameras page shows now."""
    shown = [card for block in blocks(home_assistant) for card in block]
    [add] = [
        card
        for card in shown
        if "Add a camera" in (card.get("name"), card.get("heading"))
    ]
    shown.remove(add)
    return shown


def glance(home_assistant: HomeAssistant) -> list[dict[str, Any]]:
    """Return what the Cameras page shows of the only camera: its name, its picture."""
    [camera] = wait_for(
        lambda: [
            block
            for block in blocks(home_assistant)
            if "picture-entity" in [card["type"] for card in block]
        ],
        "The camera on the page",
    )
    assert [card["type"] for card in camera] == ["heading", "picture-entity"]
    assert camera[0]["heading"] == NAME
    return camera


def facts(home_assistant: HomeAssistant) -> list[dict[str, Any]]:
    """Return what the Cameras page says beside the name of the only camera."""
    name, _ = glance(home_assistant)
    return name["badges"]


def pictures(home_assistant: HomeAssistant) -> list[dict[str, Any]]:
    """Return the picture of the only camera, unless something stands in its place."""
    _, picture = glance(home_assistant)
    return [picture] if picture["entity"].startswith("camera.") else []


@then('"Front door" is on the Cameras page')
def on_the_page(home_assistant: HomeAssistant) -> bytes:
    [card] = wait_for(lambda: pictures(home_assistant), "The camera on the page")
    picture = home_assistant.get(f"camera_proxy/{card['entity']}").content
    assert Image.open(io.BytesIO(picture)).size in (LARGE, LIGHT)
    return picture


@then(
    "the Cameras page still shows its picture, "
    'and says that "Front door" is not recorded'
)
def still_shows_its_picture(home_assistant: HomeAssistant) -> None:
    first = on_the_page(home_assistant)
    # Not the last one Frigate took: the picture moves on.
    wait_for(lambda: on_the_page(home_assistant) != first, "The picture moving on")
    says_it_is_not_recorded(home_assistant)


@then('the Cameras page says that "Front door" is not recorded')
def says_it_is_not_recorded(home_assistant: HomeAssistant) -> None:
    wait_for(
        lambda: (
            [fact.get("text") for fact in facts(home_assistant)] == ["Not recorded"]
        ),
        "The words beside its name",
    )


@then("the Cameras page is empty")
def page_is_empty(home_assistant: HomeAssistant) -> None:
    kinds = [card["type"] for card in page(home_assistant)]
    assert kinds in ([], ["markdown"])


@when("Home Assistant restarts")
def restarts(home_assistant: HomeAssistant) -> None:
    home_assistant.post("services/homeassistant/restart", {})

    def is_running() -> bool:
        try:
            return home_assistant.get("config").json()["state"] == "RUNNING"
        except requests.RequestException:
            return False

    wait_for(lambda: not is_running(), "Home Assistant stopping")
    wait_for(is_running, "Home Assistant running again", seconds=180)


@when("I switch the camera off")
def switch_off() -> None:
    ask_camera("camera", "off")


@then(
    parsers.re(
        'the Cameras page says that "Front door" does not answer'
        "(, in place of its picture)?"
    )
)
def says_it_does_not_answer(home_assistant: HomeAssistant) -> None:
    wait_for(lambda: not pictures(home_assistant), "The page without the picture")
    name, instead = glance(home_assistant)
    assert (name["badges"], instead["name"]) == ([], "Does not answer")
    assert instead["image"].startswith("data:image/svg+xml,")


def under_the_notice(home_assistant: HomeAssistant) -> list[dict[str, Any]]:
    """Return what the page shows under the words in place of the picture."""
    notice, *under = page(home_assistant)
    assert (notice["title"], notice["content"][:15]) == (NAME, "Does not answer")
    return under


@then("the Cameras page says what Frigate is for")
def says_what_frigate_is_for(home_assistant: HomeAssistant) -> None:
    text = page(home_assistant)[-1]["content"]
    assert "Frigate records your cameras when it sees what you choose" in text
    assert "docs.frigate.video" in text


@then(
    "the Cameras page offers to record my cameras with Frigate", target_fixture="offer"
)
def offers_to_send(home_assistant: HomeAssistant) -> dict[str, Any]:
    offer = wait_for(
        lambda: [card for card in page(home_assistant) if card["type"] == "button"],
        "The offer",
    )[0]
    assert offer["name"] == "Record my cameras with Frigate"
    return offer


@when("I record my cameras with Frigate")
def send_to_frigate(home_assistant: HomeAssistant) -> None:
    accept(home_assistant, offers_to_send(home_assistant))


@when("I accept, and choose people")
def accept(home_assistant: HomeAssistant, offer: dict[str, Any]) -> None:
    # What kinds.js asks, then does.
    assert offer["tap_action"] == {"action": "fire-dom-event", "easy_cameras": {}}
    known = home_assistant.ask("easy_cameras/kinds")
    assert known["everyday"][0] == "person"
    assert known["chosen"] == []
    home_assistant.ask("easy_cameras/look_for", kinds=["person"])


@then("its live video plays")
def live_video_plays(home_assistant: HomeAssistant) -> None:
    [card] = pictures(home_assistant)
    assert card["camera_view"] == "live"
    live = home_assistant.open_live_video(card["entity"])
    first, second = home_assistant.wait_for_video(live, pieces=2)

    # Two different pieces: the video moves on.
    assert first
    assert second not in (b"", first)


def where_a_press_leads(home_assistant: HomeAssistant) -> str:
    """Return the only thing that pressing the camera on the page does."""
    name, picture = glance(home_assistant)
    opens = name["tap_action"]
    assert opens["action"] == "navigate"
    for card in (name, *name["badges"], picture):
        assert card["tap_action"] == opens
        assert card["hold_action"] == card["double_tap_action"] == {"action": "none"}
    return opens["navigation_path"]


@then(
    'the Cameras page shows "Front door" with its live picture, '
    "and nothing to press but the camera"
)
def at_a_glance(home_assistant: HomeAssistant) -> None:
    live_video_plays(home_assistant)
    where_a_press_leads(home_assistant)
    # Under it, only what Frigate is for.
    kinds = [card["type"] for card in page(home_assistant)]
    assert kinds == ["heading", "picture-entity", "markdown"]


@when('I press "Front door" on the Cameras page', target_fixture="view")
def press_it(home_assistant: HomeAssistant) -> dict[str, Any]:
    # From where the browser is.
    there = urljoin(f"/{DASHBOARD}/0", where_a_press_leads(home_assistant))
    [view] = [
        view
        for view in home_assistant.cameras_page()["views"]
        if f"/{DASHBOARD}/{view.get('path')}" == there
    ]
    assert (view["title"], view["subview"]) == (NAME, True)
    [picture] = pictures(home_assistant)
    assert view["cards"] == [
        {"type": "custom:easy-cameras-camera", "entity": picture["entity"]}
    ]
    return view


def under_the_picture(home_assistant: HomeAssistant) -> list[dict[str, Any]]:
    """Return what the page shows under the picture of the only camera."""
    [[picture, *under]] = wait_for(
        lambda: [
            block
            for block in blocks(home_assistant)
            if block and block[0]["type"] == "picture-entity"
        ],
        "The camera on the page",
    )
    assert picture["name"] == NAME
    return under


@when("I press the left arrow under its picture")
def press_the_left_arrow(home_assistant: HomeAssistant) -> None:
    [arrows] = under_the_picture(home_assistant)
    icons = [arrow["icon"].removeprefix("mdi:arrow-") for arrow in arrows["cards"]]
    assert icons == ["left", "up", "down", "right"]
    press = arrows["cards"][0]["tap_action"]
    assert press["action"] == "perform-action"
    domain, _, action = press["perform_action"].partition(".")
    # What the page does on a press.
    home_assistant.ask(
        "call_service",
        domain=domain,
        service=action,
        service_data=press["data"],
        target=press["target"],
    )


@then("the camera is asked to turn left")
def asked_to_turn_left() -> None:
    [[move, right, up], stop] = json.loads(ask_camera("camera", "moves"))
    assert (move, up, stop) == ("ContinuousMove", 0, ["Stop"])
    assert right < 0


@when("I add a camera that cannot turn")
def add_a_camera_that_cannot_turn(home_assistant: HomeAssistant) -> None:
    ask_camera("camera", "fixed")
    add_the_camera(home_assistant)


@when("I add a camera that does not answer every question", target_fixture="dialog")
def add_a_camera_that_is_shy(home_assistant: HomeAssistant) -> Dialog:
    ask_camera("camera", "shy")
    dialog = add_the_camera(home_assistant)
    assert dialog.screen["type"] == "create_entry", dialog.screen
    return dialog


@when("the camera answers every question")
def camera_answers_every_question() -> None:
    ask_camera("camera", "on")


@when("I let Easy Cameras ask it again", target_fixture="dialog")
def let_it_ask_again(home_assistant: HomeAssistant) -> Dialog:
    assert noticed(home_assistant, "ask_cameras", "names", "title") == (
        "Easy Cameras has a question for {names}"
    )
    [notice] = home_assistant.notices("ask_cameras")
    dialog = Dialog(
        home_assistant,
        "repairs/issues/fix",
        "easy_cameras",
        issue_id=notice["issue_id"],
    )
    assert (dialog.screen["type"], dialog.screen["data_schema"]) == ("form", [])
    dialog.answer()
    return dialog


@then("I am told that it still does not answer")
def told_that_it_still_does_not_answer(
    home_assistant: HomeAssistant, dialog: Dialog
) -> None:
    place = f"ask_cameras.fix_flow.abort.{dialog.screen['reason']}"
    told = home_assistant.texts("issues")[place]
    assert told.format(**dialog.screen["description_placeholders"]).startswith(
        f"{NAME}: no answer."
    )
    assert home_assistant.notices("ask_cameras") != []


@then("it has no arrows on the Cameras page")
def has_no_arrows(home_assistant: HomeAssistant) -> None:
    assert "mdi:arrow" not in json.dumps(under_the_picture(home_assistant))


@when("someone who is not an administrator opens the Cameras page")
def someone_else_opens_the_page(
    home_assistant: HomeAssistant, someone_else: HomeAssistant
) -> None:
    offers_to_send(home_assistant)
    glance(someone_else)


@then('they see "Front door", and can turn it')
def they_see_it_and_can_turn_it(someone_else: HomeAssistant) -> None:
    [[picture, _]] = blocks(someone_else)
    seen = someone_else.get(f"camera_proxy/{picture['entity']}").content
    assert Image.open(io.BytesIO(seen)).size == LARGE
    press_the_left_arrow(someone_else)
    asked_to_turn_left()


@then(
    "nothing lets them add a camera, record it with Frigate, or choose what it looks for"
)
def nothing_lets_them(someone_else: HomeAssistant) -> None:
    # On their page: the camera, nothing else.
    assert blocks(someone_else) == [glance(someone_else)]
    where_a_press_leads(someone_else)
    # Nor without a button.
    with pytest.raises(AssertionError, match="Unauthorized"):
        someone_else.post("services/easy_cameras/send_to_frigate", {})
    refused = someone_else.answer("easy_cameras/look_for", kinds=["person"])
    assert refused["error"]["code"] == "unauthorized"
    assert frigate_cameras() == {}
    with pytest.raises(AssertionError, match="Unauthorized"):
        add_a_camera(someone_else)


def recording(home_assistant: HomeAssistant) -> dict[str, Any]:
    """Return the switch under the picture, that one press turns on or off."""
    [switch] = wait_for(
        lambda: [
            card
            for card in under_the_picture(home_assistant)
            if card["type"] == "tile" and {"type": "toggle"} in card.get("features", [])
        ],
        "The switch under the picture",
    )
    assert switch["name"] == "Recording"
    shown = home_assistant.get(f"states/{switch['entity']}").json()
    # Away from the page, its name tells it from another camera's.
    assert shown["attributes"]["friendly_name"] == f"{NAME} Recording"
    return shown


def switch_recording(home_assistant: HomeAssistant, way: str) -> str | None:
    """Press the switch, and return what the page then says went wrong."""
    shown = recording(home_assistant)
    assert shown["state"] in {"on", "off"} - {way}
    # What the card does on a press.
    answer = home_assistant.answer(
        "call_service",
        domain="switch",
        service=f"turn_{way}",
        target={"entity_id": shown["entity_id"]},
    )
    return None if answer["success"] else answer["error"]["message"]


@when("I switch its recording off on the Cameras page", target_fixture="refusal")
def switch_recording_off(
    home_assistant: HomeAssistant, frigate_line: FrigateLine
) -> str | None:
    # Frigate reads the small picture until then: that is where it looks for people.
    wait_for(readers_of_the_small_picture, "Frigate reading the small picture")
    refusal = switch_recording(home_assistant, "off")
    assert (refusal is not None) is frigate_line.is_cut, refusal
    return refusal


@when("I switch it on")
def switch_recording_on(home_assistant: HomeAssistant) -> None:
    assert switch_recording(home_assistant, "on") is None


@then("I am told that Frigate did not change the recording")
def told_that_recording_did_not_change(refusal: str | None) -> None:
    assert refusal == (
        f"Frigate did not change the recording of the camera {NAME}. "
        "Is Frigate running?"
    )
    assert frigate_cameras()["front_door"]["enabled"]


def says_nothing_of_it(home_assistant: HomeAssistant) -> None:
    """Wait until the Cameras page has nothing to say beside the camera's name."""
    wait_for(lambda: facts(home_assistant) == [], "The camera recorded")


def last_person(under: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Return the cards that show a person, among others: when, then who."""
    return [
        card
        for card in under
        if card.get("entity", "").startswith("image.")
        or card.get("name") == "Last person"
    ]


def things_seen() -> list[dict[str, Any]]:
    """Return what Frigate says it saw in front of the camera, the last first."""
    return ask_frigate("GET", "events")


@when("Frigate sees a person in front of it", target_fixture="seen")
def frigate_sees_a_person(home_assistant: HomeAssistant) -> tuple[bytes, float]:
    # It is recorded, and nobody yet.
    says_nothing_of_it(home_assistant)
    # No person walks by a test pattern: Frigate is told that it saw one.
    seen = time.time()
    ask_frigate(
        "POST",
        "events/front_door/person/create",
        json={"duration": 1, "pre_capture": 0},
    )
    wait_for(things_seen, "The person in Frigate")
    # Its photo comes later, and again each time Home Assistant asks for it:
    # cut around the person, at the height Frigate announces.
    photo = io.BytesIO()
    Image.new("RGB", (120, 270), tuple(random.randbytes(3))).save(photo, "JPEG")
    time.sleep(PHOTO_COMES_AFTER)
    announce(PERSON, photo.getvalue())
    return photo.getvalue(), seen


@when("Frigate sees a car in front of it", target_fixture="seen")
def frigate_sees_a_car(home_assistant: HomeAssistant) -> tuple[bytes, float]:
    says_nothing_of_it(home_assistant)
    # This one drives by, and nobody tells Frigate.
    ask_camera("camera", "car")
    try:
        [car] = wait_for(things_seen, "The car in Frigate")
    finally:
        ask_camera("camera", "no-car")
    assert car["label"] == "car"
    return b"", car["start_time"]


@then("the Cameras page shows how long ago, beside its name")
def shows_how_long_ago(
    home_assistant: HomeAssistant, seen: tuple[bytes, float]
) -> None:
    _, came = seen
    [fact] = wait_for(lambda: facts(home_assistant), "How long ago")
    assert (fact["name"], fact["state_content"]) == ("Seen", ["name", "state"])
    shown = home_assistant.get(f"states/{fact['entity']}").json()
    # Home Assistant shows how long ago such a time was.
    assert shown["attributes"]["device_class"] == "timestamp"
    when = datetime.fromisoformat(shown["state"]).timestamp()
    # When Frigate saw it, to the second: not when its photo came.
    since = things_seen()[0]["start_time"]
    assert came <= since < came + PHOTO_COMES_AFTER
    assert 0 <= since - when < 1


@then("the Cameras page shows that person, and how long ago")
def shows_that_person(
    home_assistant: HomeAssistant,
    person: tuple[bytes, float],
    under: Callable[[HomeAssistant], list[dict[str, Any]]] = under_the_picture,
) -> None:
    photo, seen = person
    # The time first: it is what says whose photo this is.
    age, picture = wait_for(
        lambda: len(shown := last_person(under(home_assistant))) == 2 and shown,
        "The person",
    )
    assert picture["type"] == "picture-entity"
    assert home_assistant.get(f"image_proxy/{picture['entity']}").content == photo
    # A tile shows how long ago such a time was.
    assert (age["type"], age.get("state_content", "state")) == ("tile", "state")
    shown = home_assistant.get(f"states/{age['entity']}").json()
    assert shown["attributes"]["device_class"] == "timestamp"
    when = datetime.fromisoformat(shown["state"]).timestamp()
    # When Frigate saw the person, to the second: not when its photo came.
    since = things_seen()[0]["start_time"]
    assert seen <= since < seen + PHOTO_COMES_AFTER
    assert 0 <= since - when < 1


@then("still shows the last person seen")
def still_shows_the_last_person(
    home_assistant: HomeAssistant, person: tuple[bytes, float]
) -> None:
    shows_that_person(home_assistant, person, under_the_notice)


def clips(home_assistant: HomeAssistant) -> dict[str, Any]:
    """Return what a press on the button under the picture does."""
    [button] = wait_for(
        lambda: [
            card
            for card in under_the_picture(home_assistant)
            if card["type"] == "button"
        ],
        "The button under the picture",
    )
    assert button["name"] == "Clips"
    assert home_assistant.texts("common", "fr")["clips"] == "Vidéos"
    return button["tap_action"]


@then('the clips of "Front door" are one press away')
def clips_are_one_press_away(home_assistant: HomeAssistant) -> None:
    press = clips(home_assistant)
    assert press["action"] == "navigate"
    browser, _, media = press["navigation_path"].rpartition("/")
    assert browser == "/media-browser/browser"
    kind, _, where = unquote(media).partition(",")
    [camera] = [
        name
        for name, known in frigate_cameras().items()
        if known["friendly_name"] == NAME
    ]
    assert where.split("/")[-3] == camera
    # What the media browser asks when it opens there.
    found = home_assistant.ask("media_source/browse_media", media_content_id=where)
    assert (found["media_content_type"], found["children_media_class"]) == (kind, kind)


@then(
    'I can start an automation with "Something is seen", for "Front door", '
    "and for cars only"
)
def can_start_an_automation(home_assistant: HomeAssistant) -> None:
    names = home_assistant.texts("triggers")
    [name] = [key for key, text in names.items() if text == "Something is seen"]
    assert home_assistant.texts("triggers", "fr")[name] == "Quelque chose est vu"
    trigger = "easy_cameras." + name.split(".")[0]
    # What the automation editor lets me point it at: the camera, once.
    [camera] = [
        camera
        for camera in home_assistant.cameras()
        if trigger
        in home_assistant.ask(
            "get_triggers_for_target", target={"entity_id": [camera["entity_id"]]}
        )
    ]
    assert camera["attributes"]["friendly_name"] == NAME
    # And what Frigate made for it, which the editor lists under the same name.
    device = home_assistant.ask(
        "config/entity_registry/get", entity_id=camera["entity_id"]
    )["device_id"]
    assert [
        known["name_by_user"]
        for known in home_assistant.ask("config/device_registry/list")
        if known["id"] == device
    ] == [NAME]
    the_camera, the_device = (
        {"entity_id": [camera["entity_id"]]},
        {"device_id": [device]},
    )
    automations = {
        "seen_camera": {"target": the_camera},
        "seen_device": {"target": the_device},
        "seen_cars": {"target": the_camera, "options": {"kinds": ["car"]}},
    }
    assert trigger in home_assistant.ask("get_triggers_for_target", target=the_device)

    def ran() -> list[str | None]:
        return [
            state["attributes"]["last_triggered"]
            for state in home_assistant.cameras(all_kinds=True)
            if state["attributes"].get("id") in automations
        ]

    def listens() -> bool:
        heard = home_assistant.get("states/sensor.front_door_car_count")
        return heard.json()["state"] == "0"

    def sees(kind: str, all_kinds: int) -> None:
        # What Frigate counts: said once, to who listens.
        for what, number in ((kind, 1), ("all", all_kinds)):
            announce(f"frigate/front_door/{what}", str(number).encode(), kept=False)

    for automation, waits_for in automations.items():
        home_assistant.post(
            f"config/automation/config/{automation}",
            {
                "alias": automation,
                "triggers": [{"trigger": trigger, **waits_for}],
                "actions": [],
            },
        )
    try:
        wait_for(lambda: ran() == [None] * 3, "The automations")
        wait_for(listens, "Frigate's integration listening")
        sees("person", all_kinds=1)
        wait_for(lambda: len([*filter(None, ran())]) == 2, "Those for anything")
        sees("car", all_kinds=2)
        wait_for(lambda: all(ran()), "The one for cars")
    finally:
        for automation in automations:
            home_assistant.delete(f"config/automation/config/{automation}")


@when('I remove "Front door"')
def remove_it(home_assistant: HomeAssistant) -> None:
    [entry] = home_assistant.entries("easy_cameras")
    [camera] = [
        camera
        for camera in home_assistant.ask(
            "config_entries/subentries/list", entry_id=entry["entry_id"]
        )
        if camera["title"] == NAME
    ]
    time.sleep(FRIGATE_SETTLES)
    home_assistant.ask(
        "config_entries/subentries/delete",
        entry_id=entry["entry_id"],
        subentry_id=camera["subentry_id"],
    )


# In Frigate


@given("Frigate is connected to Home Assistant")
@when("I connect Frigate to Home Assistant")
def frigate_is_connected(
    home_assistant: HomeAssistant, frigate_line: FrigateLine, **account: str
) -> None:
    if not home_assistant.entries("mqtt"):
        messages = home_assistant.open("mqtt")
        messages.answer(
            broker="mosquitto",
            port=1883,
            other_settings={"set_client_cert": False, "set_ca_cert": "off"},
        )
        assert messages.screen["type"] == "create_entry", messages.screen
    # Frigate's integration starts without its figures while Frigate still counts
    # a camera of the scenario before.
    wait_for(
        lambda: not ask_frigate("GET", "stats")["cameras"],
        "Frigate forgetting the cameras it had",
    )
    frigate = home_assistant.open("frigate")
    frigate.answer(url=f"http://tests:{frigate_line.PORT}", **account)
    assert frigate.screen["type"] == "create_entry", frigate.screen


def change_frigate(camera: str, change: str, config: Any) -> None:
    ask_frigate(
        "PUT",
        "config/set",
        json={
            "requires_restart": 0,
            "update_topic": f"config/cameras/{camera}/{change}",
            "config_data": {"cameras": {camera: config}},
        },
    )


def give_to_frigate(name: str, stream: str, **more: Any) -> None:
    video = {"inputs": [{"path": stream, "roles": ["detect"]}]}
    change_frigate(name, "add", {"ffmpeg": video, **more})


@given("Frigate already has my camera")
def frigate_already_has_it(**more: Any) -> None:
    account = ":".join(ACCOUNT.values())
    here = f"rtsp://{account}@{address('camera')}:554/stream1"
    give_to_frigate("mine", here, **more)


@given("Frigate already has my camera, looking for cars", target_fixture="mine")
def frigate_already_has_it_looking_for_cars() -> dict[str, Any]:
    frigate_already_has_it(objects={"track": ["car"]})
    return frigates_file()


@then("Frigate still looks for cars there, and I am told to change it in Frigate")
def told_to_change_it_in_frigate(
    home_assistant: HomeAssistant, dialog: Dialog, mine: dict[str, Any]
) -> None:
    assert frigates_file() == mine
    assert frigate_cameras()["mine"]["objects"]["track"] == ["car"]
    assert "looks_for" not in dialog.shown
    assert dialog.shown["frigate_had_it"]
    told = home_assistant.texts("config_subentries")["camera.step.frigate_had_it.title"]
    assert told == "Frigate already has this camera"
    told = home_assistant.texts("config_subentries")[
        "camera.step.frigate_had_it.description"
    ]
    assert "To choose what Frigate looks for, open Frigate" in told


@given('Frigate already has another camera called "Front door"')
def frigate_already_has_another() -> None:
    give_to_frigate("front_door", f"rtsp://{address('v380')}:554/live/ch00_1")


@given("Frigate does not answer")
def frigate_does_not_answer(frigate_line: FrigateLine) -> None:
    frigate_line.cut()


@given("Frigate asks for an account")
def frigate_asks_for_an_account(
    home_assistant: HomeAssistant, frigate_line: FrigateLine
) -> None:
    # Frigate has two doors: Home Assistant now takes the one that asks who is there,
    # behind a certificate Frigate made itself.
    guarded = f"https://tests:{frigate_line.GUARDED_PORT}"
    with warnings.catch_warnings(action="ignore"):
        refusal = requests.get(f"{guarded}/api/config", verify=False, timeout=30)
    assert refusal.status_code == 401
    ask_frigate("POST", "users", json=FRIGATE_ACCOUNT | {"role": "admin"})
    [entry] = home_assistant.entries("frigate")
    home_assistant.remove(entry)
    frigate = home_assistant.open("frigate")
    frigate.answer(url=guarded, validate_ssl=False, **FRIGATE_ACCOUNT)
    assert frigate.screen["type"] == "create_entry", frigate.screen
    [entry] = home_assistant.entries("frigate")
    assert entry["state"] == "loaded"


@given("Frigate is behind another sign-in")
def frigate_is_behind_another_sign_in(
    home_assistant: HomeAssistant, frigate_line: FrigateLine
) -> None:
    proxy = {"username": "proxy", "password": "fixture-proxy-pass"}
    account = base64.b64encode(":".join(proxy.values()).encode()).decode()
    frigate_line.refuse(
        lambda asked: (
            None
            if f"Basic {account}" in asked
            else '401 Unauthorized\r\nWWW-Authenticate: Basic realm="proxy"'
        )
    )
    [entry] = home_assistant.entries("frigate")
    home_assistant.remove(entry)
    frigate_is_connected(home_assistant, frigate_line, auth_mode="basic", **proxy)
    [entry] = home_assistant.entries("frigate")
    assert entry["state"] == "loaded"


@then("I am told that Easy Cameras cannot pass that sign-in")
def told_of_the_other_sign_in(home_assistant: HomeAssistant, dialog: Dialog) -> None:
    why = "Another sign-in stands in front of Frigate, and Easy Cameras cannot pass it."
    assert said_before_typing(home_assistant, dialog) == why
    # Whatever is typed, it is not the account that is wrong.
    type_frigates_account(dialog)
    assert refused_with(home_assistant, dialog) == why
    assert frigate_cameras() == {}


def heard_of_the_camera(home_assistant: HomeAssistant) -> None:
    """Wait until Home Assistant knows what Frigate says of the camera it just took."""
    wait_for(
        lambda: any(
            state["entity_id"].startswith("switch.") and state["state"] in ("on", "off")
            for state in home_assistant.cameras(all_kinds=True)
        ),
        "What Frigate says of the camera",
    )


@when("Frigate starts to ask for an account")
def frigate_starts_to_ask(
    home_assistant: HomeAssistant, frigate_line: FrigateLine
) -> None:
    heard_of_the_camera(home_assistant)
    frigate_line.refuse(lambda _: "401 Unauthorized")


@then("I am asked for Frigate's account")
def asked_for_frigates_account(home_assistant: HomeAssistant, dialog: Dialog) -> None:
    assert (dialog.screen["type"], dialog.screen["step_id"]) == (
        "form",
        "frigate_account",
    )
    asked = [field["name"] for field in dialog.screen["data_schema"]]
    assert asked == ["username", "password", "verify_ssl", "without_frigate"]
    texts = home_assistant.texts("config_subentries")
    assert texts["camera.step.frigate_account.title"] == "Sign in to Frigate"
    assert said_before_typing(home_assistant, dialog)
    # Nothing that Frigate's integration signed in with was borrowed.
    assert frigate_cameras() == {}


def said_before_typing(home_assistant: HomeAssistant, dialog: Dialog) -> str:
    """Return why the account is asked, which is not said as a mistake of the user."""
    assert not dialog.screen["errors"]
    where = f"camera.step.{dialog.screen['step_id']}.description"
    assert home_assistant.texts("config_subentries")[where].startswith("{why}\n\n")
    return dialog.screen["description_placeholders"]["why"]


def refused_with(home_assistant: HomeAssistant, dialog: Dialog) -> str:
    """Return what is said in red once an account was typed."""
    [reason] = dialog.screen["errors"].values()
    assert dialog.screen["description_placeholders"] == {"why": ""}
    return home_assistant.texts("config_subentries")[f"camera.error.{reason}"]


@then("I am told that its certificate is not trusted")
def told_of_the_certificate(home_assistant: HomeAssistant, dialog: Dialog) -> None:
    told = said_before_typing(home_assistant, dialog)
    assert told.startswith("Home Assistant does not trust Frigate's certificate.")
    assert told.endswith("switch off the check of the certificate.")
    # And again to who only types the account.
    dialog.answer(**FRIGATE_ACCOUNT)
    assert refused_with(home_assistant, dialog) == told


def type_frigates_account(dialog: Dialog, **account: str) -> None:
    dialog.answer(**FRIGATE_ACCOUNT | account, verify_ssl=False)


@when("I type it, and switch off the check of the certificate")
def type_it(home_assistant: HomeAssistant, dialog: Dialog) -> None:
    type_frigates_account(dialog)
    choose(dialog)
    assert dialog.screen["type"] == "create_entry", dialog.screen
    nothing_left_to_ask(home_assistant)


def nothing_left_to_ask(home_assistant: HomeAssistant) -> None:
    """Make sure Home Assistant's own pages do not ask for Frigate's account."""
    assert [
        asked
        for asked in home_assistant.ask("config_entries/flow/progress")
        if asked["handler"] == "easy_cameras"
    ] == []


@when("I type a wrong one, and switch off the check of the certificate")
def type_a_wrong_one(dialog: Dialog) -> None:
    type_frigates_account(dialog, password="wrong")


@then("I am told that Frigate refused the account")
def told_that_frigate_refused(home_assistant: HomeAssistant, dialog: Dialog) -> None:
    assert dialog.screen["step_id"] == "frigate_account"
    told = refused_with(home_assistant, dialog)
    assert told.startswith("Frigate refused this account.")
    assert frigate_cameras() == {}


@when("Frigate does not answer")
def frigate_stops_answering(
    home_assistant: HomeAssistant, frigate_line: FrigateLine
) -> None:
    heard_of_the_camera(home_assistant)
    frigate_line.cut()


@then(
    parsers.re(
        "Frigate looks for (?P<kinds>.+) in the (?P<size>small|large) picture of "
        '"Front door"'
    )
)
def frigate_looks_for(kinds: str, size: str) -> None:
    camera = frigate_cameras()["front_door"]
    assert camera["friendly_name"] == NAME
    assert camera["enabled"]
    assert camera["detect"]["enabled"]
    assert camera["objects"]["track"] == named(kinds)
    assert (camera["detect"]["width"], camera["detect"]["height"]) == (
        LIGHT if size == "small" else LARGE
    )
    wait_for(
        lambda: (
            ask_frigate("GET", "stats")["cameras"]
            .get("front_door", {})
            .get("detection_fps")
            is not None
            and ask_frigate("GET", "stats")["cameras"]["front_door"]["camera_fps"] > 0
        ),
        "Frigate's picture",
    )


@then('Frigate has "Front door", and neither records it nor looks for anything')
def frigate_leaves_it_alone() -> None:
    camera = frigate_cameras()["front_door"]
    assert camera["friendly_name"] == NAME
    assert camera["objects"]["track"] == []
    assert not camera["enabled"]
    # It does not even read its pictures.
    relays = ("front_door", "front_door_light")
    wait_for(
        lambda: not any(map(readers, relays)), "Frigate leaving the camera", seconds=20
    )


@given('Frigate has "Front door" from Easy Cameras, without recording')
def frigate_has_it_without_recording(home_assistant: HomeAssistant) -> None:
    add_the_camera(home_assistant, "people")
    camera = frigate_cameras()["front_door"]
    # All that Easy Cameras wrote before it asked Frigate to record, and the user
    # what to look for.
    before = {
        "friendly_name": camera["friendly_name"],
        "ffmpeg": {
            "inputs": [
                {key: source[key] for key in ("path", "input_args", "roles")}
                for source in camera["ffmpeg"]["inputs"]
            ]
        },
        "detect": {"enabled": True},
    }
    # Frigate remembers what it was last asked, even for a camera that comes back.
    forgotten = {"record": {"enabled": False}, "snapshots": {"enabled": False}}
    change_frigate("front_door", "record", forgotten)
    time.sleep(FRIGATE_SETTLES)
    change_frigate("front_door", "remove", "")
    time.sleep(FRIGATE_SETTLES)
    change_frigate("front_door", "add", before)
    camera = frigate_cameras()["front_door"]
    assert camera["enabled"]
    assert not camera["record"]["enabled"]
    assert not camera["record"]["enabled_in_config"]
    assert not camera["snapshots"]["enabled"]


@then(
    parsers.re(
        'Frigate records "Front door" when it sees a person'
        "(?P<photo>, and keeps a photo)?"
    )
)
def frigate_keeps_people(photo: str | None) -> None:
    camera = frigate_cameras()["front_door"]
    assert camera["enabled"]
    assert camera["detect"]["enabled"]
    assert "person" in camera["objects"]["track"]
    record = camera["record"]
    assert record["enabled"]
    assert max(record[kind]["retain"]["days"] for kind in ("alerts", "detections")) > 0
    # Only then: nothing of the rest of the day is kept.
    assert (record["continuous"]["days"], record["motion"]["days"]) == (0, 0)
    if photo:
        assert camera["snapshots"]["enabled"]
        assert camera["snapshots"]["retain"]["default"] > 0


@then('Frigate no longer records "Front door"')
def frigate_no_longer_records() -> None:
    assert not frigate_cameras()["front_door"]["enabled"]


def readers(relay: str) -> list[Any] | None:
    """Return who reads a picture that Frigate relays."""
    return ask_frigate("GET", "go2rtc/streams")[relay]["consumers"]


def readers_of_the_small_picture() -> list[Any] | None:
    """Return who reads the picture where Frigate looks for things."""
    return readers("front_door_light")


@then('Frigate no longer looks for people on "Front door"')
def frigate_no_longer_looks_for_people() -> None:
    wait_for(
        lambda: not readers_of_the_small_picture(), "Frigate leaving the small picture"
    )


@given("Frigate has settings of my own", target_fixture="mine")
def frigate_has_my_settings() -> dict[str, Any]:
    # As typed in Frigate's own editor, then taken as when Frigate starts.
    ask_frigate(
        "POST",
        "config/save",
        params={"save_option": "saveonly"},
        headers={"Content-Type": "text/plain"},
        data=MY_FRIGATE,
    )
    change_frigate("garden", "add", {"friendly_name": "Garden"})
    wait_for(
        lambda: "garden" in ask_frigate("GET", "stats")["cameras"],
        "Frigate reading my camera",
    )
    return frigates_file()


def frigates_file() -> dict[str, Any]:
    """Return what the user reads in Frigate's file."""
    return yaml.safe_load(ask_frigate("GET", "config/raw"))


@then("Frigate still has my settings")
def frigate_still_has_my_settings(mine: dict[str, Any]) -> None:
    now = frigates_file()
    # Without what Easy Cameras added, not a word changed.
    del now["cameras"]["front_door"]
    for relay in ("front_door", "front_door_light"):
        del now["go2rtc"]["streams"][relay]
    assert now == mine
    # And Frigate goes by it.
    garden = frigate_cameras()["garden"]
    assert list(garden["zones"]) == ["gate"]
    assert list(garden["motion"]["mask"]) == ["tree"]
    assert garden["record"]["detections"]["retain"]["days"] == MY_DAYS


@then('Home Assistant shows "Front door" only once')
def shown_once(home_assistant: HomeAssistant) -> None:
    assert home_assistant.visible_cameras() == [NAME]


@then("Frigate has my camera only once")
def frigate_has_it_once() -> None:
    assert list(frigate_cameras()) == ["mine"]


@then("Frigate has both")
def frigate_has_both() -> None:
    cameras = frigate_cameras()
    assert list(cameras) == ["front_door", "front_door_2"]
    assert address("v380") in cameras["front_door"]["ffmpeg"]["inputs"][0]["path"]
    relay = ask_frigate("GET", "config")["go2rtc"]["streams"]["front_door_2"]
    assert address("camera") in str(relay)


@then("I am told that Frigate did not take it")
def frigate_did_not_take_it(dialog: Dialog) -> None:
    assert dialog.screen["step_id"] == "frigate_failed"


@when("I go on without Frigate")
def go_on_without_frigate(home_assistant: HomeAssistant, dialog: Dialog) -> None:
    if dialog.screen["type"] == "menu":
        dialog.choose("without_frigate")
    else:
        dialog.answer(without_frigate=True)
    assert dialog.screen["type"] == "create_entry"
    nothing_left_to_ask(home_assistant)
    assert frigate_cameras() == {}


@then("Frigate no longer has it")
def frigate_no_longer_has_it() -> None:
    wait_for(lambda: not frigate_cameras(), "Frigate without the camera")
    assert ask_frigate("GET", "config")["go2rtc"]["streams"] == {}


@then('Frigate still looks for people on "Garden"')
def frigate_still_looks_on_the_other() -> None:
    wait_for(
        lambda: list(frigate_cameras()) == ["garden"], "Frigate without the camera"
    )
    camera = frigate_cameras()["garden"]
    assert camera["detect"]["enabled"]
    assert "person" in camera["objects"]["track"]
    # It still reads the picture, now that it no longer counts the other camera.
    wait_for(
        lambda: (
            list(counted := ask_frigate("GET", "stats")["cameras"]) == ["garden"]
            and counted["garden"]["camera_fps"] > 0
        ),
        "Frigate's picture of the other camera",
    )


@then('Home Assistant still knows what "Garden" sees')
def still_knows_what_the_other_sees(home_assistant: HomeAssistant) -> None:
    def known() -> dict[str, str]:
        return {
            state["entity_id"]: state["state"]
            for state in home_assistant.cameras(all_kinds=True)
        }

    # Until Home Assistant followed Frigate, nothing could be wrong yet.
    wait_for(
        lambda: "camera.front_door" not in known(), "Home Assistant without the camera"
    )
    people = "sensor.garden_person_count"
    wait_for(
        lambda: known().get(people, "unavailable") != "unavailable",
        "What Frigate says of the other camera",
        seconds=20,
    )
    assert known()["sensor.garden_review_status"] != "unavailable"
    announce("frigate/garden/person", b"1", kept=False)
    wait_for(lambda: known()[people] == "1", "The person in Home Assistant")


def noticed(
    home_assistant: HomeAssistant,
    notice: str,
    whom: str = "name",
    part: str = "description",
) -> str:
    """Return the words of a notice Home Assistant shows about the camera."""

    def cameras() -> list[str]:
        return [
            shown["translation_placeholders"][whom]
            for shown in home_assistant.notices(notice)
        ]

    assert wait_for(cameras, "The notice") == [NAME]
    return home_assistant.texts("issues")[f"{notice}.{part}"]


@then(
    parsers.re(
        "I am told that Frigate still has it"
        "(?P<asked>, and that it asked for an account)?"
    )
)
def told_that_frigate_still_has_it(
    home_assistant: HomeAssistant, asked: str | None
) -> None:
    notice = "frigate_kept_out" if asked else "still_in_frigate"
    assert noticed(home_assistant, notice, part="title").startswith(
        "Frigate still has the camera"
    )
    why = "asked Easy Cameras to sign in" if asked else "did not answer"
    assert f"Frigate {why} when you removed it." in noticed(home_assistant, notice)
    assert list(frigate_cameras()) == ["front_door"]


@then('Home Assistant shows its own picture of "Front door" again, beside Frigate\'s')
def shows_both_pictures(home_assistant: HomeAssistant) -> None:
    assert home_assistant.visible_cameras() == [NAME, NAME]
    assert len(home_assistant.cameras()) == 2


@then("I am told to restart Frigate to keep photos of people")
def told_to_restart_frigate(home_assistant: HomeAssistant) -> None:
    title = noticed(home_assistant, "restart_frigate", part="title")
    assert title.startswith("Restart Frigate for the camera")
    told = noticed(home_assistant, "restart_frigate")
    assert "keep photos" in told
    assert told.endswith("only after it restarts.")


@when(
    "someone who is not an administrator switches its recording on",
    target_fixture="refusal",
)
def someone_else_switches_it_on(
    home_assistant: HomeAssistant, someone_else: HomeAssistant
) -> str | None:
    says_it_is_not_recorded(home_assistant)
    return switch_recording(someone_else, "on")


@then("they are told that an administrator must do it once")
def told_that_an_administrator_must(refusal: str | None) -> None:
    assert refusal == (
        f"Frigate must first be set to record the camera {NAME}. Ask an administrator "
        "of Home Assistant to switch the recording on once"
    )
    record = frigate_cameras()["front_door"]["record"]
    assert (record["enabled_in_config"], record["enabled"]) == (False, False)
