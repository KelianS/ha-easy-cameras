"""The card of a camera, where a scenario would not look: what goes wrong around it."""

import json
import re
from typing import Any

from camera_view import (
    CARD,
    OPENS,
    OWN_DASHBOARD,
    RECORDING,
    back_to_the_controls,
    box,
    hold,
    last_seen,
    live_plays,
    make_my_dashboard,
    moves,
    open_its_detections,
    open_view,
    plays,
    recording,
    soon,
    touch,
)
from conftest import (
    HOME_ASSISTANT,
    FrigateLine,
    HomeAssistant,
    announce,
    ask_frigate,
    wait_for,
)
from playwright.sync_api import Locator, Page, WebSocketRoute, expect
import pytest
from test_specs import (
    add_the_camera,
    add_the_page,
    facts,
    films,
    frigate_has_a_video,
    frigate_is_connected,
    hears_messages,
    installed,
    says_nothing_of_it,
    where_a_press_leads,
)

# Remember every video the card makes, even one that is no longer on the page.
WATCH_VIDEOS = """
    window.videos = [];
    const make = document.createElement.bind(document);
    document.createElement = (...what) => {
        const made = make(...what);
        if (made.tagName === "VIDEO") videos.push(made);
        return made;
    };
"""
PLAYS_ALONE = "videos.some(video => !video.isConnected && !video.paused)"

# Remember every photo the browser keeps.
WATCH_PHOTOS = """
    window.photos = new Set();
    const { createObjectURL, revokeObjectURL } = URL;
    URL.createObjectURL = (what) => {
        const url = createObjectURL.call(URL, what);
        if (what.type?.startsWith("image/")) photos.add(url);
        return url;
    };
    URL.revokeObjectURL = (url) => {
        photos.delete(url);
        revokeObjectURL.call(URL, url);
    };
"""


class Line:
    """The line between a page and Home Assistant, that a test can slow or cut."""

    def __init__(self, phone: Page) -> None:
        """Stand on it, before the page opens."""
        self._phone = phone
        self._slow: tuple[str, ...] = ()
        self._cut: tuple[str, ...] = ()
        self._waits: set[int] = set()
        self._held: list[tuple[WebSocketRoute, str | bytes]] = []
        phone.route_web_socket(re.compile("/api/websocket"), self._connect)

    def hold(self, question: str) -> None:
        """Keep the next answers to a kind of question from the page."""
        self._slow = (question,)

    def cut_at(self, *words: str) -> None:
        """Hang up once, at the first question with these words."""
        self._cut = words

    def wait(self) -> None:
        """Wait until an answer is held."""

        def is_holding() -> bool:
            # The browser says nothing while a test sleeps.
            self._phone.wait_for_timeout(50)
            return bool(self._held)

        soon(is_holding, "The answer")

    def release(self) -> None:
        """Let everything through."""
        self._slow = ()
        self._waits.clear()
        for page, answer in self._held:
            page.send(answer)
        self._held.clear()

    def _connect(self, page: WebSocketRoute) -> None:
        home_assistant = page.connect_to_server()

        def is_about(asked: str | bytes, words: tuple[str, ...]) -> bool:
            return bool(words) and all(word in str(asked) for word in words)

        def ask(asked: str | bytes) -> None:
            if is_about(asked, self._cut):
                self._cut = ()
                home_assistant.close()
                page.close()
                return
            if is_about(asked, self._slow):
                self._waits.add(json.loads(asked)["id"])
            home_assistant.send(asked)

        def answer(answers: str | bytes) -> None:
            said = json.loads(answers)
            ids = {
                one.get("id") for one in (said if isinstance(said, list) else [said])
            }
            if ids & self._waits:
                self._held.append((page, answers))
            else:
                page.send(answers)

        page.on_message(ask)
        home_assistant.on_message(answer)


def on_my_dashboard(
    home_assistant: HomeAssistant, phone: Page, *cards: dict[str, Any]
) -> Locator:
    """Open a dashboard made of these cards of Easy Cameras."""
    make_my_dashboard(
        home_assistant, *({"type": f"custom:{CARD}"} | card for card in cards)
    )
    phone.goto(f"{HOME_ASSISTANT}/{OWN_DASHBOARD}")
    return phone.locator(CARD)


def camera_of(home_assistant: HomeAssistant) -> str:
    """Return the picture Home Assistant itself has of the camera."""
    return home_assistant.cameras()[0]["entity_id"]


@pytest.fixture
def ready(home_assistant: HomeAssistant) -> None:
    """Have one camera, and the Cameras page."""
    installed(home_assistant)
    add_the_page(home_assistant)
    add_the_camera(home_assistant)


@pytest.fixture
def ready_with_frigate(
    home_assistant: HomeAssistant, frigate_line: FrigateLine
) -> None:
    """Have one camera, that Frigate records, and the Cameras page."""
    installed(home_assistant)
    add_the_page(home_assistant)
    frigate_is_connected(home_assistant, frigate_line)
    add_the_camera(home_assistant, "people")
    says_nothing_of_it(home_assistant)


# What it says


def test_cards_should_all_have_their_words_when_they_open_together(
    home_assistant: HomeAssistant, phone: Page, ready: None
) -> None:
    camera = {"entity": camera_of(home_assistant)}

    cards = on_my_dashboard(home_assistant, phone, camera, camera)

    arrows = cards.locator(".left")
    expect(arrows).to_have_count(2, timeout=OPENS)
    for arrow in arrows.all():
        expect(arrow).to_have_accessible_name("Turn left")


def test_card_should_have_its_words_when_the_line_was_cut_as_they_came(
    home_assistant: HomeAssistant, phone: Page, ready: None
) -> None:
    line = Line(phone)
    line.cut_at("get_translations", '"common"', "easy_cameras")

    card = on_my_dashboard(home_assistant, phone, {"entity": camera_of(home_assistant)})

    expect(card.locator(".left")).to_have_accessible_name("Turn left", timeout=OPENS)


def test_card_should_say_so_when_its_camera_is_gone(
    home_assistant: HomeAssistant, phone: Page
) -> None:
    installed(home_assistant)

    card = on_my_dashboard(home_assistant, phone, {"entity": "camera.gone"})

    said = card.get_by_text("Home Assistant has no camera camera.gone.")
    expect(said).to_be_visible(timeout=OPENS)


def test_page_should_not_say_not_recorded_when_frigate_does_not_answer(
    home_assistant: HomeAssistant, frigate_line: FrigateLine, ready_with_frigate: None
) -> None:
    switch = recording(home_assistant)["entity_id"]

    frigate_line.cut()
    home_assistant.post("services/homeassistant/update_entity", {"entity_id": switch})

    assert recording(home_assistant)["state"] == "unavailable"
    assert facts(home_assistant) == []


def test_view_should_open_when_home_assistants_own_picture_is_gone(
    home_assistant: HomeAssistant,
    phone: Page,
    ready_with_frigate: None,
    request: pytest.FixtureRequest,
) -> None:
    [onvif] = home_assistant.entries("onvif")
    [own] = [
        entity["entity_id"]
        for entity in home_assistant.ask("config/entity_registry/list")
        if entity["config_entry_id"] == onvif["entry_id"]
        and entity["entity_id"].startswith("camera.")
        and not entity["disabled_by"]
    ]

    def disable(by: str | None) -> None:
        home_assistant.ask(
            "config/entity_registry/update", entity_id=own, disabled_by=by
        )

    # Home Assistant remembers it, even for a camera that comes back.
    request.addfinalizer(lambda: disable(None))
    disable("user")
    home_assistant.post(f"config/config_entries/entry/{onvif['entry_id']}/reload", {})
    wait_for(
        lambda: own not in [camera["entity_id"] for camera in home_assistant.cameras()],
        "Home Assistant without its own picture",
    )

    card = open_view(phone)

    live_plays(card)
    expect(card.get_by_role("switch", name=RECORDING)).to_be_checked()
    card.get_by_role("tab", name="Detections").tap()
    expect(card.get_by_role("tabpanel")).to_have_text(
        "This camera has not seen anything yet.", use_inner_text=True
    )
    # Nor when Frigate goes too.
    home_assistant.remove(home_assistant.entries("frigate")[0])
    wait_for(
        lambda: home_assistant.cameras() == [], "Home Assistant without any picture"
    )
    _, *views = home_assistant.cameras_page()["views"]
    assert where_a_press_leads(home_assistant) in [view["path"] for view in views]


def test_card_should_start_clean_when_its_camera_changes(
    home_assistant: HomeAssistant, phone: Page, ready_with_frigate: None
) -> None:
    ask_frigate("POST", "events/front_door/person/create", json={"duration": 1})
    line = Line(phone)
    card = on_my_dashboard(home_assistant, phone, {"entity": camera_of(home_assistant)})
    card.get_by_role("tab", name="Detections").tap(timeout=OPENS)
    last_seen(card)
    back_to_the_controls(phone)
    line.hold("browse_media")
    card.get_by_role("tab", name="Detections").tap()
    line.wait()

    card.evaluate(
        """card => {
            card.setConfig({ entity: "camera.gone" });
            card.hass = { ...card._hass };
        }"""
    )

    expect(card).to_contain_text("Home Assistant has no camera camera.gone.")
    line.release()
    phone.wait_for_timeout(2000)
    expect(card.locator(".day")).to_have_count(0)


# What it plays, and what it keeps


def test_video_should_not_play_alone_when_it_comes_too_late(
    home_assistant: HomeAssistant,
    frigate_line: FrigateLine,
    phone: Page,
) -> None:
    installed(home_assistant)
    add_the_page(home_assistant)
    frigate_is_connected(home_assistant, frigate_line)
    frigate_has_a_video(home_assistant)
    wait_for(lambda: films("front_door", "person"), "Another video")
    phone.add_init_script(WATCH_VIDEOS)
    line = Line(phone)

    def press_another(card: Locator) -> None:
        card.locator(".day button").last.tap()

    def leave(_: Locator) -> None:
        phone.locator("ha-icon-button-arrow-prev").tap()

    def go_back(_: Locator) -> None:
        back_to_the_controls(phone)

    for look_elsewhere in (press_another, go_back, leave):
        card = open_its_detections(phone)
        last_seen(card)
        line.hold("resolve_media")
        card.locator(".day button").first.tap()
        line.wait()

        look_elsewhere(card)
        # Just removed, a video is stopped by the browser. Later, nobody stops it.
        phone.wait_for_timeout(1000)
        line.release()

        phone.wait_for_timeout(2000)
        assert not phone.evaluate(PLAYS_ALONE), look_elsewhere
        if look_elsewhere is press_another:
            plays(card.locator(".stage > video"), "The other video")


def test_photos_should_be_given_back_when_nobody_looks_at_them(
    phone: Page, ready_with_frigate: None
) -> None:
    for _ in range(2):
        ask_frigate("POST", "events/front_door/person/create", json={"duration": 1})
    # Frigate says yes before it lists them.
    wait_for(lambda: len(ask_frigate("GET", "events")) == 2, "Both in Frigate")
    phone.add_init_script(WATCH_PHOTOS)

    def kept() -> int:
        return phone.evaluate("photos.size")

    card = open_its_detections(phone)
    expect(card.locator(".day button")).to_have_count(2, timeout=OPENS)
    soon(lambda: kept() == 2, "Both photos")

    ask_frigate("DELETE", f"events/{ask_frigate('GET', 'events')[0]['id']}")
    back_to_the_controls(phone)
    card.get_by_role("tab", name="Detections").tap()
    # Before Frigate forgets its copy of the list, which it gives for 5 seconds.
    soon(lambda: kept() == 1, "One photo", 4)

    phone.locator("ha-icon-button-arrow-prev").tap()
    soon(lambda: kept() == 0, "No photo")

    # Back on it, the photo is there again.
    phone.get_by_text("Front door").first.tap()
    last_seen(card)


# How it moves


def test_held_arrow_should_stop_when_the_window_is_left(
    phone: Page, ready: None
) -> None:
    hold(phone, open_view(phone).get_by_role("button", name="Turn left"))
    soon(lambda: len(moves()) > 2, "Steps")

    phone.evaluate("window.dispatchEvent(new Event('blur'))")

    phone.wait_for_timeout(1500)
    stopped = moves()
    phone.wait_for_timeout(1500)
    assert moves() == stopped


def test_picture_should_stay_when_the_mouse_was_let_go_beside_it(
    phone: Page, ready: None
) -> None:
    card = open_view(phone)
    live_plays(card)
    stage, video = card.locator(".stage"), card.locator(".stage video")
    left, top, width, height = box(stage)
    x, y = left + width / 2, top + height / 2
    phone.mouse.move(x, y)
    phone.mouse.down()
    phone.mouse.move(x, top + height + 200, steps=5)
    phone.mouse.up()

    phone.mouse.move(x, y)
    phone.keyboard.down("Control")
    phone.mouse.wheel(0, -100)
    phone.keyboard.up("Control")
    soon(lambda: box(video)[2] > width, "The picture larger")
    before = box(video)
    phone.mouse.move(x + 40, y + 20, steps=5)

    assert box(video) == pytest.approx(before, abs=1)


def test_arrows_should_press_the_buttons_when_turn_names_them(
    home_assistant: HomeAssistant, phone: Page, ready: None
) -> None:
    asked: list[str] = []
    phone.on("websocket", lambda line: line.on("framesent", asked.append))
    hears_messages(home_assistant)
    ways = ("up", "left", "right")
    places = {way: f"homeassistant/button/bench_{way}/config" for way in ways}
    for way, place in places.items():
        button = {
            "name": f"Bench {way}",
            "unique_id": f"bench_{way}",
            "command_topic": f"bench/{way}",
        }
        announce(place, json.dumps(button).encode())

    def pressed() -> dict[str, str]:
        """Return when each button was last pressed."""
        return {
            state["entity_id"].removeprefix("button.bench_"): state["state"]
            for state in home_assistant.cameras(all_kinds=True)
            if state["entity_id"].startswith("button.bench_")
        }

    try:
        wait_for(lambda: len(pressed()) == len(ways), "The buttons")
        never = dict.fromkeys(ways, "unknown")
        assert pressed() == never

        card = on_my_dashboard(
            home_assistant,
            phone,
            {
                "entity": camera_of(home_assistant),
                "turn": {way: f"button.bench_{way}" for way in ways},
            },
        )
        arrow = card.get_by_role("button", name="Turn left")
        arrow.tap(timeout=OPENS)

        left = soon(lambda: (now := pressed()) != never and now, "The press")
        assert left == never | {"left": left["left"]}
        assert card.get_by_role("button", name=re.compile("Turn")).count() == len(ways)

        # Held, one press after the other. A button answers at once: half a second each.
        hold(phone, card.get_by_role("button", name="Turn right"))
        phone.wait_for_timeout(2000)
        touch(phone, "touchEnd")
        phone.wait_for_timeout(1500)
        presses = [question for question in asked if "button.bench_right" in question]
        assert 2 <= len(presses) <= 5
        last = pressed()
        assert last | {"right": "unknown"} == left
        phone.wait_for_timeout(1500)
        assert pressed() == last
        # The camera's own motor is left alone.
        assert moves() == []
    finally:
        for place in places.values():
            announce(place)
