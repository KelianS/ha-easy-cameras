"""Play the scenarios of specs/. A step checks all that its sentence says."""

import base64
from collections.abc import Callable
from datetime import datetime
import io
import json
import random
import re
import shutil
import socket
import time
from typing import Any
from urllib.parse import parse_qs, urlsplit
import warnings

from camera_view import (
    CARD,
    OPENS,
    RECORDING,
    back_to_the_controls,
    choice,
    has_no_arrows,
    live_plays,
    open_its_detections,
    open_view,
    plays,
    press_the_left_arrow,
    pressable,
    recording,
    soon,
    switch_recording,
    tick,
    turns_left_and_stops,
)
from conftest import (
    DASHBOARD,
    FRIGATE,
    FRIGATE_ACCOUNT,
    FRIGATE_SETTLES,
    HOME_ASSISTANT,
    PASSWORD,
    PERSON,
    PHONE,
    STORED,
    STRATEGY,
    V380_LOCAL,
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
from playwright.sync_api import Browser, Page, expect
import pytest
from pytest_bdd import given, parsers, scenarios, then, when
import requests
import yaml

ACCOUNT = {"username": "fixture-user", "password": PASSWORD}
NAME = "Front door"

# What the recorded camera announces for its two video streams.
LARGE, LIGHT = (1280, 720), (640, 360)

PHOTO_COMES_AFTER = 2
# Longer than Frigate takes to list what it keeps, in seconds.
KEEPS_WITHIN = 12
# How often Home Assistant asks Frigate whether it records, in seconds.
HOME_ASSISTANT_ASKS = 30
# Longer than Frigate takes to begin with a camera, or to notice that it should.
FRIGATE_BEGINS = 12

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


def offered() -> dict[str, str]:
    """Return where Home Assistant's pages load each script of Easy Cameras."""
    pages = requests.get(HOME_ASSISTANT, timeout=30).text
    assert "__haLoadExtraModules" in pages
    return {
        name: address
        for address, name in re.findall(
            r'import\("(/easy_cameras/([^"?]+)[^"]+)"\)', pages
        )
    }


@then("Home Assistant offers the Cameras page among its dashboards")
def offers_the_page(home_assistant: HomeAssistant) -> None:
    address = offered()["page.js"]
    said = parse_qs(urlsplit(address).query)
    assert said["title.en"] == ["Cameras"]
    assert said["description.en"] == ["All your cameras on one page"]
    assert said["description.fr"] == ["Toutes vos caméras sur une page"]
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
    assert offered() == {}


@then("I am told how to add the Cameras page")
def told_how_to_add_the_page(home_assistant: HomeAssistant, dialog: Dialog) -> None:
    # Where the dialog ends, and in a notice for who closed it without reading.
    where = f"camera.create_entry.{dialog.screen['description']}"
    script = offered()["page.js"]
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
    refusals = ask_camera("camera", "refusals"), ask_camera("v380", "v380-refusals")
    assert sorted(refusals) == ["0", "1"]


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
    everyday, others = [field["selector"]["select"]["options"] for field in asked]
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
def send_to_frigate(home_assistant: HomeAssistant, phone: Page) -> None:
    accept(phone, offers_to_send(home_assistant))


@when("I accept, and choose people")
def accept(phone: Page, offer: dict[str, Any]) -> None:
    phone.goto(f"{HOME_ASSISTANT}/{DASHBOARD}")
    phone.get_by_role("button", name=offer["name"]).tap(timeout=OPENS)
    expect(choice(phone).get_by_role("checkbox", checked=True)).to_have_count(0)
    tick(phone, "People")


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
    "and a camera has nothing to press but itself"
)
def at_a_glance(home_assistant: HomeAssistant, phone: Page) -> None:
    where_a_press_leads(home_assistant)
    phone.goto(f"{HOME_ASSISTANT}/{DASHBOARD}")
    camera = phone.locator("hui-grid-section").filter(has_text=NAME)
    picture = camera.locator("hui-picture-entity-card")
    expect(picture).to_be_visible(timeout=OPENS)
    plays(picture.locator("video"), "Its live picture")


@given(
    "Home Assistant speaks French, and I chose English for myself",
    target_fixture="phone",
)
def chose_english(
    home_assistant: HomeAssistant, browser: Browser, request: pytest.FixtureRequest
) -> Page:
    request.addfinalizer(
        lambda: home_assistant.ask("config/core/update", language="en")
    )
    home_assistant.ask("config/core/update", language="fr")
    home_assistant.ask(
        "frontend/set_user_data", key="language", value={"language": "en"}
    )
    # Its browser too speaks French: only my profile says English.
    phone = home_assistant.open_browser(browser, **PHONE, locale="fr")
    request.addfinalizer(phone.close)
    return phone


@then("the Cameras page speaks to me in English")
def speaks_to_me_in_english(home_assistant: HomeAssistant, phone: Page) -> None:
    english, french = (home_assistant.texts("common", one) for one in ("en", "fr"))
    phone.goto(f"{HOME_ASSISTANT}/{DASHBOARD}")
    for said in ("add", "frigate"):
        expect(phone.get_by_text(english[said])).to_be_visible(timeout=OPENS)
        expect(phone.get_by_text(french[said])).to_have_count(0)
    ask_camera("camera", "off")
    expect(phone.get_by_text(english["silent"])).to_be_visible(timeout=60_000)
    expect(phone.get_by_text(french["silent"])).to_have_count(0)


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


@when("someone who is not an administrator opens the Cameras page")
def someone_else_opens_the_page(
    home_assistant: HomeAssistant, someone_else: HomeAssistant
) -> None:
    offers_to_send(home_assistant)
    glance(someone_else)


@when("someone who is not an administrator opens its view")
def someone_else_opens_its_view(their_phone: Page) -> None:
    live_plays(open_view(their_phone))


@then("they read that Frigate looks for people, and nothing lets them change it")
def they_read_what_it_looks_for(
    home_assistant: HomeAssistant, someone_else: HomeAssistant, their_phone: Page
) -> None:
    view = their_phone.locator(CARD)
    expect(view.get_by_text("Frigate looks for")).to_be_visible()
    expect(view.get_by_text("People", exact=True)).to_be_visible()
    over_the_picture = ["Listen to the camera", "Full screen"]
    arrows = [f"Turn {way}" for way in ("up", "left", "right", "down")]
    assert pressable(their_phone) == [*over_the_picture, *arrows, RECORDING]
    # Nor without a button.
    switch = recording(home_assistant)["entity_id"]
    refused = someone_else.answer("easy_cameras/look_for", entity=switch, kinds=[])
    assert refused["error"]["code"] == "unauthorized"
    assert frigate_cameras()["front_door"]["objects"]["track"] == ["person"]


@then("nothing lets them add a camera, or record it with Frigate")
def nothing_lets_them(someone_else: HomeAssistant, their_phone: Page) -> None:
    # On their page: the camera, nothing else.
    assert blocks(someone_else) == [glance(someone_else)]
    where_a_press_leads(someone_else)
    # In its view, a sentence.
    told = open_its_detections(their_phone).get_by_role("tabpanel")
    expect(told).to_have_text(
        "This camera is not recorded. With Frigate, you would watch here what it saw.",
        use_inner_text=True,
    )
    over_the_picture = ["Listen to the camera", "Full screen"]
    assert pressable(their_phone) == over_the_picture
    back_to_the_controls(their_phone)
    arrows = [f"Turn {way}" for way in ("up", "left", "right", "down")]
    assert pressable(their_phone) == over_the_picture + arrows
    # Nor without a button.
    with pytest.raises(AssertionError, match="Unauthorized"):
        someone_else.post("services/easy_cameras/send_to_frigate", {})
    refused = someone_else.answer("easy_cameras/look_for", kinds=["person"])
    assert refused["error"]["code"] == "unauthorized"
    assert frigate_cameras() == {}
    with pytest.raises(AssertionError, match="Unauthorized"):
        add_a_camera(someone_else)


@then('they see "Front door", and can turn it')
def they_see_it_and_can_turn_it(their_phone: Page) -> None:
    live_plays(open_view(their_phone))
    press_the_left_arrow(their_phone)
    turns_left_and_stops()


@when("I switch its recording off, in its view", target_fixture="refusal")
def switch_recording_off(
    home_assistant: HomeAssistant, frigate_line: FrigateLine, phone: Page
) -> str | None:
    # Frigate reads the small picture until then: that is where it looks for things.
    wait_for(readers_of_the_small_picture, "Frigate reading the small picture")
    refusal = switch_recording(phone, home_assistant, "off")
    assert (refusal is not None) is frigate_line.is_cut, refusal
    return refusal


@when(parsers.re("I switch it on( again)?"))
def switch_recording_on(home_assistant: HomeAssistant, phone: Page) -> None:
    assert switch_recording(phone, home_assistant, "on") is None


@when("I switch its recording on, in its view", target_fixture="refusal")
def switch_on_what_looks_for_nothing(
    home_assistant: HomeAssistant, phone: Page
) -> str | None:
    return switch_recording(phone, home_assistant, "on")


@then("I am told to choose first what it looks for")
def told_to_choose_first(phone: Page, refusal: str | None) -> None:
    assert refusal == (
        f"Choose first what Frigate should look for with the camera {NAME}, "
        "in its view on the Cameras page."
    )
    # Which is there already, under the switch.
    expect(phone.get_by_role("button", name="Frigate looks for")).to_be_visible()
    assert not frigate_cameras()["front_door"]["enabled"]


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


def things_seen() -> list[dict[str, Any]]:
    """Return what Frigate says it saw in front of the camera, the last first."""
    return ask_frigate("GET", "events")


@when("Frigate sees a person in front of it", target_fixture="seen")
def frigate_sees_a_person(
    home_assistant: HomeAssistant,
) -> tuple[float, float]:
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
    return seen, seen + PHOTO_COMES_AFTER


@when("Frigate sees a car in front of it", target_fixture="seen")
def frigate_sees_a_car(home_assistant: HomeAssistant) -> tuple[float, float]:
    says_nothing_of_it(home_assistant)
    sent = time.time()
    # This one drives by, and nobody tells Frigate.
    ask_camera("camera", "car")
    try:
        wait_for(things_seen, "The car in Frigate")
    finally:
        ask_camera("camera", "no-car")
    # It drove by once or more. No other comes once Frigate saw the last one leave.
    wait_for(lambda: all(car["end_time"] for car in things_seen()), "The car gone")
    assert {car["label"] for car in things_seen()} == {"car"}
    return sent, time.time()


@then("the Cameras page shows how long ago, beside its name")
def shows_how_long_ago(
    home_assistant: HomeAssistant, seen: tuple[float, float]
) -> None:
    sent, gone = seen
    # When Frigate saw it, to the second: not when its photo came.
    since = things_seen()[0]["start_time"]
    assert sent <= since < gone
    [fact] = wait_for(lambda: facts(home_assistant), "How long ago")
    assert (fact["name"], fact["state_content"]) == ("Seen", ["name", "state"])

    def says_when() -> bool:
        shown = home_assistant.get(f"states/{fact['entity']}").json()
        # Home Assistant shows how long ago such a time was.
        assert shown["attributes"]["device_class"] == "timestamp"
        when = datetime.fromisoformat(shown["state"]).timestamp()
        return 0 <= since - when < 1

    wait_for(says_when, "The last time")


def frigate_said_it_sees_nothing() -> None:
    """Wait until Frigate has counted: its first look says zero, once, for each kind."""

    def looked() -> float:
        cameras = ask_frigate("GET", "stats")["cameras"]
        return cameras.get("front_door", {}).get("process_fps", 0)

    wait_for(looked, "Frigate looking at the camera")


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
        "seen_device": {
            "target": the_device,
            "options": {"behavior": "first", "for": {"seconds": 1}},
        },
        "seen_cars": {"target": the_camera, "options": {"kinds": ["car"]}},
    }
    assert trigger in home_assistant.ask("get_triggers_for_target", target=the_device)

    def ran() -> dict[str, str | None]:
        return {
            state["attributes"]["id"]: state["attributes"]["last_triggered"]
            for state in home_assistant.cameras(all_kinds=True)
            if state["attributes"].get("id") in automations
        }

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
        wait_for(lambda: ran() == dict.fromkeys(automations), "The automations")
        wait_for(listens, "Frigate's integration listening")
        frigate_said_it_sees_nothing()
        sees("person", all_kinds=1)
        wait_for(
            lambda: ran()["seen_camera"] and ran()["seen_device"], "Those for anything"
        )
        first = ran()
        assert first["seen_cars"] is None
        sees("car", all_kinds=2)
        wait_for(lambda: ran()["seen_cars"], "The one for cars")
        # What joins what is there already does not start the others again.
        time.sleep(2)
        assert ran() | {"seen_cars": None} == first
    finally:
        for automation in automations:
            home_assistant.delete(f"config/automation/config/{automation}")


@when('I remove "Front door"', target_fixture="before")
def remove_it(home_assistant: HomeAssistant) -> set[str]:
    before = set(known(home_assistant))
    time.sleep(FRIGATE_SETTLES)
    leave(home_assistant, NAME)
    return before


def known(home_assistant: HomeAssistant) -> dict[str, str]:
    """Return all that Home Assistant knows, by entity."""
    return {
        state["entity_id"]: state["state"]
        for state in home_assistant.cameras(all_kinds=True)
    }


def leave(home_assistant: HomeAssistant, name: str) -> None:
    """Delete a camera on the page of Easy Cameras."""
    [entry] = home_assistant.entries("easy_cameras")
    [camera] = [
        camera
        for camera in home_assistant.ask(
            "config_entries/subentries/list", entry_id=entry["entry_id"]
        )
        if camera["title"] == name
    ]
    home_assistant.ask(
        "config_entries/subentries/delete",
        entry_id=entry["entry_id"],
        subentry_id=camera["subentry_id"],
    )


# Recognise


@pytest.fixture
def v380_local() -> bool:
    """Whether V380 Local is there from the start: not unless the scenario says so."""
    return False


def have_v380_local(home_assistant: HomeAssistant, there: bool = True) -> None:
    """Put the folder of V380 Local, or take it away, and restart if that changed."""
    if (V380_LOCAL / "manifest.json").exists() is there:
        return
    released = V380_LOCAL / "released"
    if there:
        shutil.copytree(released, V380_LOCAL, dirs_exist_ok=True)
    else:
        for file in V380_LOCAL.iterdir():
            if file.is_dir() and file != released:
                shutil.rmtree(file)
            elif file != released:
                file.unlink()
    restarts(home_assistant)


@given("V380 Local is installed", target_fixture="v380_local")
def v380_local_is_installed(home_assistant: HomeAssistant) -> bool:
    have_v380_local(home_assistant)
    return True


when("I install V380 Local")(have_v380_local)


@given("V380 Local already has my camera", target_fixture="v380_local")
def v380_local_already_has_it(
    home_assistant: HomeAssistant, host: str | None = None
) -> bool:
    have_v380_local(home_assistant)
    ask_camera("v380", "whole")
    dialog = home_assistant.open("v380_local")
    dialog.answer(host=host or address("v380"), **ACCOUNT)
    assert dialog.screen["type"] == "create_entry", dialog.screen
    return True


@then("my V380 camera is in the list, named a V380 camera")
def in_the_list_as_a_v380(dialog: Dialog) -> None:
    here = address("v380")
    named = [
        choice["value"]
        for choice in dialog.options("camera")
        if choice["label"].startswith("V380") and choice["value"] in choice["label"]
    ]
    assert named == [here]


@when(
    "I add a camera that is not a V380, with the same port open",
    target_fixture="dialog",
)
def add_one_that_is_not_a_v380(home_assistant: HomeAssistant) -> Dialog:
    ask_camera("camera", "listens")
    return add_the_camera(home_assistant)


@then("it is added as before, with its own arrows")
def added_as_before(home_assistant: HomeAssistant, dialog: Dialog, phone: Page) -> None:
    [label] = [
        choice["label"]
        for choice in dialog.shown["pick"]["data_schema"][0]["selector"]["select"][
            "options"
        ]
        if choice["value"] == address("camera")
    ]
    assert label.startswith("Tapo C200")
    on_the_page(home_assistant)
    press_the_left_arrow(phone)
    turns_left_and_stops()


@when('I add the camera "Front door", a V380')
def add_a_v380(home_assistant: HomeAssistant, v380_local: bool) -> None:
    add_the_v380(home_assistant, v380_local)
    if v380_local:
        v380_local_has_it(home_assistant)


@when('I add the camera "Front door", a V380 that refuses this password')
def add_a_v380_that_refuses(home_assistant: HomeAssistant, v380_local: bool) -> None:
    # Over ONVIF, this camera takes any.
    add_the_v380(home_assistant, v380_local, password="wrong")


def add_the_v380(
    home_assistant: HomeAssistant, v380_local: bool, how: str = "whole", **answers: str
) -> None:
    have_v380_local(home_assistant, there=v380_local)
    ask_camera("v380", how)
    dialog = sign_in(home_assistant, "v380", **answers)
    dialog.choose("finish")
    assert dialog.screen["type"] == "create_entry", dialog.screen


@given('an older Easy Cameras added it as "Front door"')
def an_older_one_added_it(home_assistant: HomeAssistant, v380_local: bool) -> None:
    add_the_v380(home_assistant, v380_local)
    newer = {"protocol", "turned_by", "turned_by_is_ours"}

    def forget(entries: list[dict[str, Any]]) -> bool:
        for entry in entries:
            for camera in entry["subentries"]:
                if newer <= camera["data"].keys():
                    for key in newer:
                        del camera["data"][key]
                    return True
        return False

    rewrite(home_assistant, forget)


def rewrite(
    home_assistant: HomeAssistant, change: Callable[[list[dict[str, Any]]], bool]
) -> None:
    """Change what Home Assistant keeps of its integrations, and restart it."""

    def changed() -> dict[str, Any] | None:
        stored = json.loads(STORED.read_text())
        return stored if change(stored["data"]["entries"]) else None

    # It writes what it keeps a moment later.
    STORED.write_text(json.dumps(wait_for(changed, "What Home Assistant keeps")))
    restarts(home_assistant)


@then("V380 Local has it too, with the same account")
def v380_local_has_it(home_assistant: HomeAssistant) -> None:
    [entry] = wait_for(lambda: home_assistant.entries("v380_local"), "V380 Local")
    wait_for(
        lambda: home_assistant.entries("v380_local")[0]["state"] == "loaded",
        "V380 Local having the camera",
    )
    # It keeps an account only once the camera took it, and a wrong one was never tried.
    assert ask_camera("v380", "v380-refusals") == "0"
    assert entry["title"] == "V380"


@then("the arrows of its view go through V380 Local")
def arrows_go_through_v380_local(phone: Page) -> None:
    press_the_left_arrow(phone)
    turns_left_one_step()


@then("V380 Local turns it left, one step")
def turns_left_one_step() -> None:
    def moves() -> list[str]:
        return json.loads(ask_camera("v380", "v380-moves"))

    soon(lambda: "stop" in moves(), "The stop")
    time.sleep(1)
    *left, stop = moves()
    assert (set(left), stop) == ({"left"}, "stop")
    # And nothing the other way, which it does not obey.
    assert ask_camera("v380", "moves") == "[]"


@then("its live video plays, and it has no arrows in its view")
def plays_without_arrows(home_assistant: HomeAssistant, phone: Page) -> None:
    wait_for(
        lambda: [
            notice
            for notice in home_assistant.ask("repairs/list_issues")["issues"]
            if notice["issue_id"].startswith("no_arrows_")
        ],
        "The notice",
    )
    has_no_arrows(phone)


def why_no_arrows(home_assistant: HomeAssistant, why: str) -> tuple[str, str]:
    """Return the title and the words of the notice about a camera without arrows."""
    [notice] = wait_for(
        lambda: home_assistant.notices(f"no_arrows_{why}"), f"The notice: {why}"
    )
    texts, about = home_assistant.texts("issues"), notice["translation_placeholders"]
    title, told = (
        texts[f"no_arrows_{why}.{part}"].format(**about)
        for part in ("title", "description")
    )
    return title, told


@then("I am told that it refused the password, and to add it in V380 Local myself")
def told_that_it_refused(home_assistant: HomeAssistant) -> None:
    title, told = why_no_arrows(home_assistant, "invalid_auth")
    assert title == f"The camera {NAME} cannot be turned: it refused the password"
    assert (
        "[Add the camera in V380 Local]"
        "(/config/integrations/dashboard/add?domain=v380_local)"
    ) in told


@when("I remove it from V380 Local")
def remove_it_from_v380_local(home_assistant: HomeAssistant) -> None:
    [entry] = home_assistant.entries("v380_local")
    home_assistant.remove(entry)


@then("V380 Local does not get it back")
def v380_local_does_not_get_it_back(home_assistant: HomeAssistant) -> None:
    restarts(home_assistant)
    # Longer than it took to give it.
    time.sleep(5)
    assert home_assistant.entries("v380_local") == []


@then("I am told to install V380 Local to turn it, one press away")
def told_to_install_v380_local(home_assistant: HomeAssistant) -> None:
    title, told = why_no_arrows(home_assistant, "missing")
    assert title == f"Install V380 Local to turn the camera {NAME}"
    assert (
        "[Open V380 Local in the Marketplace](https://my.home-assistant.io/redirect/"
        "hacs_repository/?owner=KelianS&repository=ha-v380-local&category=integration)"
    ) in told
    assert "(https://github.com/KelianS/ha-v380-local#install)" in told


@then("V380 Local has it only once")
@then("V380 Local still has it")
def v380_local_has_it_once(home_assistant: HomeAssistant) -> None:
    # What Easy Cameras added for it is what it takes back.
    if not home_assistant.ask(
        "config_entries/subentries/list",
        entry_id=home_assistant.entries("easy_cameras")[0]["entry_id"],
    ):
        wait_for(lambda: not home_assistant.entries("onvif"), "The camera leaving")
    [entry] = home_assistant.entries("v380_local")
    assert entry["state"] == "loaded"


@then("V380 Local no longer has it")
def v380_local_no_longer_has_it(home_assistant: HomeAssistant) -> None:
    wait_for(lambda: not home_assistant.entries("v380_local"), "V380 Local without it")


# In Frigate


def hears_messages(home_assistant: HomeAssistant) -> None:
    """Have Home Assistant listen to what `announce` says."""
    if not home_assistant.entries("mqtt"):
        messages = home_assistant.open("mqtt")
        messages.answer(
            broker="mosquitto",
            port=1883,
            other_settings={"set_client_cert": False, "set_ca_cert": "off"},
        )
        assert messages.screen["type"] == "create_entry", messages.screen


@given("Frigate is connected to Home Assistant")
@when("I connect Frigate to Home Assistant")
def frigate_is_connected(
    home_assistant: HomeAssistant, frigate_line: FrigateLine, **account: str
) -> None:
    hears_messages(home_assistant)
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
    assert dialog.screen["type"] == "form"
    asked = [field["name"] for field in dialog.screen["data_schema"]]
    assert asked == ["username", "password", "verify_ssl", "without_frigate"]
    title = f"camera.step.{dialog.screen['step_id']}.title"
    assert home_assistant.texts("config_subentries")[title] == "Sign in to Frigate"
    assert "administrator" in said_before_typing(home_assistant, dialog)
    # Nothing that Frigate's integration signed in with was borrowed.
    assert frigate_cameras() == {}


def said_before_typing(home_assistant: HomeAssistant, dialog: Dialog) -> str:
    """Return why the account is asked, which is not said as a mistake of the user."""
    assert not dialog.screen["errors"]
    where = f"camera.step.{dialog.screen['step_id']}.description"
    return home_assistant.texts("config_subentries")[where]


def refused_with(home_assistant: HomeAssistant, dialog: Dialog) -> str:
    """Return what is said in red once an account was typed."""
    [reason] = dialog.screen["errors"].values()
    return home_assistant.texts("config_subentries")[f"camera.error.{reason}"]


@then("I am told that its certificate is not trusted")
def told_of_the_certificate(home_assistant: HomeAssistant, dialog: Dialog) -> None:
    told = said_before_typing(home_assistant, dialog)
    assert told.startswith("Home Assistant does not trust Frigate's certificate.")
    assert "switch off the check of the certificate." in told
    # And again to who only types the account.
    dialog.answer(**FRIGATE_ACCOUNT)
    assert told.startswith(refused_with(home_assistant, dialog))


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
    home_assistant: HomeAssistant, frigate_line: FrigateLine, phone: Page
) -> None:
    heard_of_the_camera(home_assistant)
    if frigate_cameras()["front_door"]["enabled"]:
        is_about_to_switch(home_assistant, phone)
    frigate_line.cut()


def is_about_to_switch(home_assistant: HomeAssistant, phone: Page) -> None:
    """Have the switch ready under the finger, and there to stay a moment."""
    wait_for(readers_of_the_small_picture, "Frigate reading the small picture")
    switch = open_view(phone).get_by_role("switch", name=RECORDING)
    expect(switch).to_be_checked(timeout=OPENS)

    def was_just_told() -> bool:
        told = datetime.fromisoformat(recording(home_assistant)["last_reported"])
        return time.time() - told.timestamp() < HOME_ASSISTANT_ASKS / 3

    # Home Assistant takes it away when it asks a Frigate that does not answer.
    wait_for(was_just_told, "The switch staying")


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
    has_a_picture("front_door")


def has_a_picture(camera: str) -> None:
    """Wait until Frigate looks at a camera."""

    def looks() -> bool:
        counted = ask_frigate("GET", "stats")["cameras"].get(camera, {})
        return counted.get("detection_fps") is not None and counted["camera_fps"] > 0

    wait_for(looks, "Frigate's picture")


@then('Frigate has "Front door", and neither records it nor looks for anything')
def frigate_leaves_it_alone() -> None:
    camera = frigate_cameras()["front_door"]
    assert camera["friendly_name"] == NAME
    assert camera["objects"]["track"] == []
    assert not camera["enabled"]
    # It does not even read its pictures, nor begins to: told to rest too early, it
    # reads for good, a second or two after it took the camera.
    until = time.monotonic() + FRIGATE_BEGINS
    while time.monotonic() < until:
        assert not any(map(readers, ("front_door", "front_door_light")))
        time.sleep(0.5)


@given('Frigate has the video of a person at "Front door"')
def frigate_has_a_video(home_assistant: HomeAssistant) -> None:
    add_the_camera(home_assistant, "people")
    wait_for(readers_of_the_small_picture, "Frigate reading the small picture")
    wait_for(lambda: films("front_door", "person"), "The video of the person")


def films(camera: str, what: str) -> bool:
    """Tell Frigate that it saw something: return whether it kept a video of it."""
    seen = ask_frigate("POST", f"events/{camera}/{what}/create", json={"duration": 4})[
        "event_id"
    ]
    for _ in range(8):
        time.sleep(1)
        if requests.get(f"{FRIGATE}/vod/event/{seen}/index.m3u8", timeout=30).ok:
            return True
    ask_frigate("DELETE", f"events/{seen}")
    return False


@given('Frigate has "Front door" from Easy Cameras, without recording')
def frigate_has_it_without_recording(home_assistant: HomeAssistant) -> None:
    add_the_camera(home_assistant, "people and cars")
    goes_back_to_no_recording("front_door")


def goes_back_to_no_recording(name: str) -> None:
    """Leave a camera in Frigate as the first Easy Cameras sent it."""
    camera = frigate_cameras()[name]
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
        # Not only people: it is a car that drives by here.
        "objects": {"track": ["person", "car"]},
    }
    # Frigate remembers what it was last asked, even for a camera that comes back.
    forgotten = {"record": {"enabled": False}, "snapshots": {"enabled": False}}
    change_frigate(name, "record", forgotten)
    time.sleep(FRIGATE_SETTLES)
    change_frigate(name, "remove", "")
    time.sleep(FRIGATE_SETTLES)
    change_frigate(name, "add", before)
    camera = frigate_cameras()[name]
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


def readers(relay: str) -> list[Any]:
    """Return how Frigate itself reads a picture that it relays to others too."""
    everyone = ask_frigate("GET", "go2rtc/streams")[relay]["consumers"] or []
    return [reader for reader in everyone if "127.0.0.1" in reader["remote_addr"]]


def readers_of_the_small_picture() -> list[Any]:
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
def still_knows_what_the_other_sees(
    home_assistant: HomeAssistant, before: set[str]
) -> None:
    # Until Home Assistant followed Frigate, nothing could be wrong yet.
    assert "camera.front_door" in before
    wait_for(
        lambda: "camera.front_door" not in known(home_assistant),
        "Home Assistant without the camera",
    )
    people = "sensor.garden_person_count"
    wait_for(
        lambda: known(home_assistant).get(people, "unavailable") != "unavailable",
        "What Frigate says of the other camera",
        seconds=20,
    )
    assert known(home_assistant)["sensor.garden_review_status"] != "unavailable"
    announce("frigate/garden/person", b"1", kept=False)
    wait_for(
        lambda: known(home_assistant)[people] == "1", "The person in Home Assistant"
    )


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
    assert title == "Restart Frigate for the camera {name}"
    told = home_assistant.texts("issues")[
        "restart_frigate.fix_flow.step.confirm.description"
    ]
    assert "keep photos and videos of what it sees only after it restarts" in told
    # And it is true: it sees, and keeps nothing.
    assert a_car_drives_by(home_assistant) == []


def a_car_drives_by(home_assistant: HomeAssistant) -> list[dict[str, Any]]:
    """Have Frigate see a car come and go, and return what it kept of it.

    It lists nothing of a car it keeps neither a photo nor a video of.
    """

    def counted(cars: str) -> bool:
        return known(home_assistant).get("sensor.front_door_car_count") == cars

    ask_camera("camera", "car")
    try:
        wait_for(lambda: counted("1"), "The car in Home Assistant")
    finally:
        ask_camera("camera", "no-car")
    wait_for(lambda: counted("0"), "The car gone")
    # What it keeps is listed while the car is there, and ended apart from the count.
    for _ in range(KEEPS_WITHIN):
        kept = things_seen()
        if kept and all(car["end_time"] for car in kept):
            return kept
        time.sleep(1)
    assert things_seen() == []
    return []


def open_restart(home_assistant: HomeAssistant) -> Dialog:
    """Press one of the notices that offer to restart Frigate."""
    return Dialog(
        home_assistant,
        "repairs/issues/fix",
        "easy_cameras",
        issue_id=home_assistant.notices("restart_frigate")[0]["issue_id"],
    )


@when("I let Easy Cameras restart Frigate")
def let_it_restart_frigate(home_assistant: HomeAssistant) -> None:
    before = frigate_started()
    dialog = open_restart(home_assistant)
    assert (dialog.screen["type"], dialog.screen["step_id"]) == ("form", "confirm")
    dialog.answer()
    assert dialog.screen["type"] == "create_entry", dialog.screen
    assert frigate_started() > before


def frigate_started() -> int:
    """Return when Frigate started, by its own clock."""
    service = ask_frigate("GET", "stats")["service"]
    return service["last_updated"] - service["uptime"]


@then("I am no longer told to restart it")
def no_longer_told_to_restart(home_assistant: HomeAssistant) -> None:
    assert home_assistant.notices("restart_frigate") == []
    # Rightly so.
    kept = a_car_drives_by(home_assistant)
    assert {(car["has_snapshot"], car["has_clip"]) for car in kept} == {(True, True)}


@when(
    "someone who is not an administrator switches its recording on",
    target_fixture="refusal",
)
def someone_else_switches_it_on(
    home_assistant: HomeAssistant, their_phone: Page
) -> str | None:
    says_it_is_not_recorded(home_assistant)
    return switch_recording(their_phone, home_assistant, "on")


@then("they are told that an administrator must do it once")
def told_that_an_administrator_must(refusal: str | None) -> None:
    assert refusal == (
        f"Frigate must first be set to record the camera {NAME}. Ask an administrator "
        "of Home Assistant to switch the recording on once."
    )
    record = frigate_cameras()["front_door"]["record"]
    assert (record["enabled_in_config"], record["enabled"]) == (False, False)
