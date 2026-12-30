"""One camera's view, as a finger and an eye meet it: in a real browser."""

from collections.abc import Callable
from functools import cache
from itertools import chain, repeat
import json
import re
import time
from typing import Any
from urllib.parse import unquote

from conftest import (
    DASHBOARD,
    FRIGATE,
    HOME_ASSISTANT,
    HomeAssistant,
    ask_camera,
    ask_frigate,
    wait_for,
)
from playwright.sync_api import CDPSession, Locator, Page, expect
import pytest
from pytest_bdd import parsers, then, when
import requests

NAME = "Front door"
CARD = "easy-cameras-camera"
RECORDING = "Record and detect"
OWN_DASHBOARD = "my-dashboard"

# A page of Home Assistant can take that long to open beside Frigate.
OPENS = 30_000
# Longer than a step, its stop included.
STEP_SECONDS = 1.5
CLOSER = 1.5
# Under what the card takes for two presses.
TWICE_SECONDS = 0.3

# Two players race for the live picture, and one replaces the other: any of them will do.
PLAYING = """videos => videos.filter(
    video => !video.paused && video.readyState > 2 && video.videoWidth > 0
).map(video => video.currentTime)"""


def soon[T](find: Callable[[], T | None], what: str, seconds: float = 30) -> T:
    """Return what is found as soon as it is there: what a finger did does not last."""
    deadline = time.monotonic() + seconds
    while time.monotonic() < deadline:
        if found := find():
            return found
        time.sleep(0.05)
    pytest.fail(f"{what}: still nothing after {seconds} seconds")


def open_view(phone: Page) -> Locator:
    """Press the camera on the Cameras page, unless its view is already there."""
    card = phone.locator(CARD)
    if not card.count():
        phone.goto(f"{HOME_ASSISTANT}/{DASHBOARD}")
        phone.get_by_text(NAME).first.tap(timeout=OPENS)
    expect(card.locator(".screen")).to_be_visible(timeout=OPENS)
    return card


def plays(videos: Locator, what: str) -> None:
    """Wait for a video that moves on."""

    def moves_on() -> bool:
        before = videos.evaluate_all(PLAYING)
        time.sleep(0.3)
        return any(now not in (0, *before) for now in videos.evaluate_all(PLAYING))

    soon(moves_on, what)


def live_plays(card: Locator) -> None:
    """Make sure the picture is Home Assistant's live one, and moves."""
    expect(card.locator(".stage hui-picture-entity-card")).to_be_visible(timeout=OPENS)
    plays(card.locator(".stage video"), "The live picture")


# Fingers


def box(what: Locator) -> tuple[float, float, float, float]:
    """Return where something is on the screen, and how large."""
    found = what.last.bounding_box()
    return found["x"], found["y"], found["width"], found["height"]


@cache
def screen(phone: Page) -> CDPSession:
    """Return what feels the fingers: Playwright's own finger only taps."""
    return phone.context.new_cdp_session(phone)


def touch(phone: Page, kind: str, *places: tuple[float, float]) -> None:
    """Put fingers on the screen, move them, or lift them."""
    points = [{"x": x, "y": y, "id": at} for at, (x, y) in enumerate(places)]
    screen(phone).send(
        "Input.dispatchTouchEvent", {"type": kind, "touchPoints": points}
    )


def fingers(phone: Page, *paths: tuple[tuple[float, float], ...]) -> None:
    """Put fingers on the screen, move each along its path, and lift them."""
    kinds = chain(["touchStart"], repeat("touchMove"))
    for kind, places in zip(kinds, zip(*paths, strict=True), strict=False):
        touch(phone, kind, *places)
    touch(phone, "touchEnd")


def slide(*towards: tuple[float, float]) -> tuple[tuple[float, float], ...]:
    """Return the path of a finger from a place to another."""
    (x, y), (to_x, to_y) = towards
    return tuple(
        (x + (to_x - x) * part / 10, y + (to_y - y) * part / 10) for part in range(11)
    )


def hold(phone: Page, button: Locator) -> None:
    """Put a finger on a button, and leave it there."""
    button.tap(trial=True, timeout=OPENS)
    left, top, width, height = box(button)
    touch(phone, "touchStart", (left + width / 2, top + height / 2))


# Turn


def moves() -> list[list[Any]]:
    """Return what the camera was asked since it was switched on."""
    return json.loads(ask_camera("camera", "moves"))


def turned_left(steps: list[list[Any]]) -> None:
    """Make sure these are steps to the left, each with its stop."""
    assert steps[1::2] == [["Stop"]] * (len(steps) // 2)
    for move, right, up in steps[::2]:
        assert (move, up) == ("ContinuousMove", 0)
        assert right < 0


@when('I press "Front door" on the Cameras page')
def press_the_camera(phone: Page) -> None:
    open_view(phone)


@then('I see "Front door" alone, with its arrows')
def see_it_alone(phone: Page) -> None:
    card = phone.locator(CARD)
    expect(phone.locator("hui-root .main-title")).to_have_text(NAME)
    assert card.count() == 1
    assert phone.locator("hui-card").count() == 1
    live_plays(card)
    arrows = card.get_by_role("group", name="Turn the camera").get_by_role("button")
    assert [arrow.get_attribute("aria-label") for arrow in arrows.all()] == [
        f"Turn {way}" for way in ("up", "left", "right", "down")
    ]


@when("I press the left arrow in its view")
def press_the_left_arrow(phone: Page) -> None:
    open_view(phone).get_by_role("button", name="Turn left").tap(timeout=OPENS)


@then("the camera turns left, and stops by itself")
def turns_left_and_stops() -> None:
    soon(lambda: ["Stop"] in moves(), "The stop")
    time.sleep(STEP_SECONDS)
    steps = moves()
    assert len(steps) == 2
    turned_left(steps)


@when("I hold the left arrow in its view")
def hold_the_left_arrow(phone: Page) -> None:
    hold(phone, open_view(phone).get_by_role("button", name="Turn left"))


@then("the camera turns step after step")
def turns_step_after_step() -> None:
    three_steps = 5
    turned_left(soon(lambda: len(asked := moves()) >= three_steps and asked, "Steps"))


@when("I let go", target_fixture="begun")
def let_go(phone: Page) -> list[list[Any]]:
    for _ in range(5):
        begun = soon(lambda: (asked := moves())[-1] != ["Stop"] and asked, "A step")
        touch(phone, "touchEnd")
        if moves() == begun:
            return begun
        # Too slow to know which step it was: again.
        hold_the_left_arrow(phone)
    pytest.fail("The finger never left during a step")


@then("it stops")
def it_stops(begun: list[list[Any]]) -> None:
    # The step under way goes to its end, and no other begins.
    ended = [*begun, ["Stop"]]
    soon(lambda: len(moves()) >= len(ended), "The end of the step")
    time.sleep(STEP_SECONDS)
    assert moves() == ended
    turned_left(ended)


@then("it has no arrows in its view")
def has_no_arrows(phone: Page) -> None:
    card = open_view(phone)
    live_plays(card)
    assert card.get_by_role("button", name=re.compile("Turn")).count() == 0


# Look closer


@when("I zoom into its live picture")
def zoom_in(phone: Page) -> None:
    card = open_view(phone)
    live_plays(card)
    left, top, width, height = box(card.locator(".stage"))
    x, y = left + width / 2, top + height / 2
    fingers(phone, slide((x - 20, y), (x - 80, y)), slide((x + 20, y), (x + 80, y)))


@then("I see a part of it larger, and can move it")
def see_a_part_larger(phone: Page) -> None:
    card = phone.locator(CARD)
    stage, video = card.locator(".stage"), card.locator(".stage video")
    left, top, width, height = box(stage)
    x, y, wide, high = box(video)
    assert wide > width * CLOSER
    assert high > height * CLOSER
    middle = left + width / 2, top + height / 2
    fingers(phone, slide(middle, (middle[0] - 60, middle[1] + 30)))
    moved_x, moved_y, *size = box(video)
    assert (moved_x - x, moved_y - y) == pytest.approx((-60, 30), abs=2)
    assert size == pytest.approx([wide, high], abs=2)
    # The picture only: neither the page nor its frame.
    assert box(stage) == (left, top, width, height)
    assert phone.evaluate("visualViewport.scale") == 1


@when("I press twice")
def press_twice(phone: Page) -> None:
    left, top, width, height = box(phone.locator(f"{CARD} .stage"))
    middle = [(left + width / 2, top + height / 2)]
    for _ in range(5):
        began = time.monotonic()
        fingers(phone, middle)
        # Closer than that, a browser hears one press only.
        time.sleep(0.1)
        fingers(phone, middle)
        if time.monotonic() - began < TWICE_SECONDS:
            return
        # Too slow: these were two times one press.
        time.sleep(1)
    pytest.fail("Never two presses at once")


@then("I see the whole picture again")
def see_it_whole(phone: Page) -> None:
    card = phone.locator(CARD)
    soon(
        lambda: (
            box(card.locator(".stage video"))
            == pytest.approx(box(card.locator(".stage")), abs=2)
        ),
        "The whole picture",
        seconds=5,
    )


# Detections


@when("I open its detections")
def open_its_detections(phone: Page) -> Locator:
    card = open_view(phone)
    card.get_by_role("tab", name="Detections").tap()
    return card


@then("I am told what Frigate would add")
def told_what_frigate_would_add(phone: Page) -> None:
    assert phone.locator(CARD).get_by_role("tabpanel").inner_text() == (
        "This camera is not recorded. With Frigate, which is free, you would watch "
        "here what it saw. The Cameras page says how to install it."
    )


def last_seen(card: Locator) -> Locator:
    """Return the first line of the list, once its photo is there."""
    line = card.locator(".day button").first
    expect(line).to_be_visible(timeout=OPENS)
    soon(lambda: line.locator("img").evaluate("it => it.naturalWidth"), "The photo")
    return line


@then("its view shows that person, and its videos one press away")
def view_shows_that_person(phone: Page) -> None:
    card = open_its_detections(phone)
    shows_the_last_person(card)
    card.get_by_role("link", name="All its videos").tap()
    video = phone.locator("ha-media-player-browse .title", has_text="Person")
    expect(video).to_be_visible(timeout=OPENS)
    # This camera's, not every camera's.
    assert unquote(phone.url).split("/")[-3] == "front_door"


@then("its view lists that car, and its video one press away")
def view_lists_that_car(phone: Page) -> None:
    line = last_seen(open_its_detections(phone))
    expect(line.locator("b")).to_have_text("Car")
    line.tap()
    its_video_plays(phone)


def shows_the_last_person(card: Locator) -> None:
    """Make sure the list starts with the person Frigate saw, and says when."""
    line = last_seen(card)
    [seen, *_] = ask_frigate("GET", "events", params={"labels": "person"})
    clock = line.page.evaluate(
        """at => new Date(at).toLocaleTimeString(
            "en", { hour: "numeric", minute: "2-digit" })""",
        seen["start_time"] * 1000,
    )
    photo = line.locator("img").evaluate(
        "async it => [...new Uint8Array(await (await fetch(it.src)).arrayBuffer())]"
    )
    kept = f"{FRIGATE}/api/events/{seen['id']}/thumbnail.jpg"
    assert bytes(photo) == requests.get(kept, timeout=30).content
    assert line.locator("b").inner_text() == "Person"
    assert line.locator("small").inner_text().startswith(clock)
    assert card.locator("h3").first.inner_text().lower() in ("today", "yesterday")


@then("its view still shows the last person seen")
def view_still_shows_the_last_person(phone: Page) -> None:
    card = open_its_detections(phone)
    expect(card.locator(".stage")).to_contain_text("Does not answer", timeout=OPENS)
    shows_the_last_person(card)


@when("I open its detections and press the last one")
def press_the_last_detection(phone: Page) -> None:
    card = open_its_detections(phone)
    live_plays(card)
    last_seen(card).tap()


@then("its video plays in place of the live picture")
def its_video_plays(phone: Page) -> None:
    stage = phone.locator(f"{CARD} .stage")
    # The video itself, that Frigate kept: nothing of the live picture is left.
    video = stage.locator("> video")
    expect(video).to_have_count(1)
    expect(stage.locator("> *")).to_have_count(1)
    plays(video, "Its video")
    assert "/vod/" in video.evaluate("it => it.src")


@when("I go back to the controls")
def back_to_the_controls(phone: Page) -> None:
    phone.locator(CARD).get_by_role("tab", name="Controls").tap()


@then("the live picture plays again")
def live_plays_again(phone: Page) -> None:
    live_plays(phone.locator(CARD))
    expect(phone.locator(f"{CARD} .stage > video")).to_have_count(0)


# Record


def pressable(phone: Page) -> list[str]:
    """Return all that the view lets one press now, its tabs apart."""
    return [
        one.get_attribute("aria-label") or one.inner_text()
        for role in ("button", "link", "switch")
        for one in phone.locator("hui-view").get_by_role(role).all()
    ]


def recording(home_assistant: HomeAssistant, name: str = NAME) -> dict[str, Any]:
    """Return what Home Assistant knows of the switch."""
    [switch] = wait_for(
        lambda: [
            state
            for state in home_assistant.cameras(all_kinds=True)
            if state["attributes"].get("friendly_name") == f"{name} {RECORDING}"
        ],
        "The switch",
    )
    return switch


def switch_recording(
    phone: Page, home_assistant: HomeAssistant, way: str
) -> str | None:
    """Press the switch in the view, and return what then says that it failed."""
    switch = open_view(phone).get_by_role("switch", name=RECORDING)
    expect(switch).to_be_checked(checked=way == "off", timeout=OPENS)
    switch.tap()
    toast = phone.locator("ha-toast .message")

    def answered() -> str | None:
        if toast.count() and (told := toast.inner_text().strip()):
            return told
        return way if recording(home_assistant)["state"] == way else None

    answer = soon(answered, "The switch")
    # Refused, it goes back to what is.
    soon(
        lambda: switch.is_checked() is (recording(home_assistant)["state"] == "on"),
        "The switch showing what is",
    )
    return None if answer == way else answer


# Choose what Frigate looks for


def choice(page: Page) -> Locator:
    """Return the dialog that asks what Frigate should look for."""
    dialog = page.get_by_role("dialog", name="What should Frigate look for?")
    expect(dialog).to_be_visible(timeout=OPENS)
    return dialog


def tick(page: Page, *kinds: str) -> None:
    """Leave only these ticked, then save."""
    dialog = choice(page)
    for line in dialog.locator("label:visible").all():
        line.get_by_role("checkbox").set_checked(line.inner_text().strip() in kinds)
    dialog.get_by_role("button", name="Save").tap()
    # Frigate, then Home Assistant, take it in.
    expect(dialog).to_have_count(0, timeout=60_000)


@when(parsers.re("I choose (?P<kind>nothing|people), in its view"))
def choose_in_its_view(phone: Page, kind: str) -> None:
    card = open_view(phone)
    line = card.get_by_role("button", name=re.compile("Frigate looks for"))
    before, after = (
        ("People", "Nothing") if kind == "nothing" else ("Nothing", "People")
    )
    expect(line).to_contain_text(before, timeout=OPENS)
    line.tap()
    tick(phone, after)
    expect(line).to_contain_text(after, timeout=OPENS)


# On a dashboard of my own


def make_my_dashboard(home_assistant: HomeAssistant, *cards: dict[str, Any]) -> None:
    """Make a dashboard by hand."""
    home_assistant.ask(
        "lovelace/dashboards/create",
        url_path=OWN_DASHBOARD,
        title="Mine",
        mode="storage",
        require_admin=False,
        show_in_sidebar=True,
    )
    home_assistant.ask(
        "lovelace/config/save",
        url_path=OWN_DASHBOARD,
        config={
            "views": [
                {"type": "sections", "sections": [{"type": "grid", "cards": cards}]}
            ]
        },
    )


@when('I add the Easy Cameras card to my dashboard, for "Front door"')
def add_the_card_to_my_dashboard(home_assistant: HomeAssistant, phone: Page) -> None:
    make_my_dashboard(home_assistant)
    phone.goto(f"{HOME_ASSISTANT}/{OWN_DASHBOARD}?edit=1")
    phone.locator("hui-grid-section .add").tap(timeout=OPENS)
    phone.get_by_role("tab", name="By card").tap()
    phone.get_by_placeholder("Search cards").fill("Easy Cameras")
    phone.get_by_role("button", name="Easy Cameras", exact=True).last.tap()
    editor = phone.locator("hui-dialog-edit-card")
    expect(editor.locator("ha-entity-picker")).to_contain_text(NAME)
    editor.get_by_role("button", name="Save").tap()
    expect(editor.locator("ha-entity-picker")).to_have_count(0)
    phone.get_by_role("button", name="Done").tap()


@then("I can watch it, turn it, and see its detections")
def can_use_it_there(phone: Page) -> None:
    card = phone.locator(f"hui-grid-section {CARD}")
    live_plays(card)
    card.get_by_role("button", name="Turn left").tap()
    turns_left_and_stops()
    card.get_by_role("tab", name="Detections").tap()
    shows_the_last_person(card)
