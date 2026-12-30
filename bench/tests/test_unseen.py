"""What no scenario tells: a mistake the user would only see if it came back."""

from concurrent.futures import ThreadPoolExecutor
import json
import re
from threading import Event
import time
from typing import Any

from camera_view import OPENS, choice, open_view, recording, switch_recording
from conftest import (
    DASHBOARD,
    FRIGATE_ACCOUNT,
    HOME_ASSISTANT,
    STORED,
    FrigateLine,
    HomeAssistant,
    announce,
    ask_camera,
    ask_frigate,
    frigate_cameras,
    wait_for,
)
from playwright.sync_api import Page, expect
import pytest
from test_specs import (
    NAME,
    add_another_camera,
    add_the_camera,
    add_the_page,
    add_the_v380,
    address,
    an_older_one_added_it,
    change_frigate,
    choose,
    frigate_already_has_it,
    frigate_is_connected,
    frigate_said_it_sees_nothing,
    frigates_file,
    glance,
    goes_back_to_no_recording,
    have_v380_local,
    heard_of_the_camera,
    home_assistant_already_has_it,
    installed,
    is_about_to_switch,
    leave,
    nothing_left_to_ask,
    open_restart,
    page,
    readers_of_the_small_picture,
    refused_only_once,
    remove_it,
    restarts,
    rewrite,
    switch_off,
    turns_left_one_step,
    uninstall,
    v380_local_already_has_it,
    v380_local_does_not_get_it_back,
    v380_local_has_it,
    v380_local_is_installed,
    why_no_arrows,
)


def test_account_should_stay_accepted_when_frigate_fails_after_its_pass_ended(
    home_assistant: HomeAssistant, frigate_line: FrigateLine, phone: Page
) -> None:
    ask_frigate("POST", "users", json=FRIGATE_ACCOUNT | {"role": "admin"})
    passes: set[str] = set()

    def asks_for_an_account(asked: str) -> str | None:
        passes.update(re.findall(r"Bearer (\S+)", asked))
        signs_in = "/api/login" in asked or "Bearer" in asked
        return None if signs_in else "401 Unauthorized"

    def ends_the_pass_then_fails(asked: str) -> str | None:
        if "/api/login" in asked:
            return None
        ended = any(known in asked for known in passes)
        return "401 Unauthorized" if ended else "503 Service Unavailable"

    installed(home_assistant)
    add_the_page(home_assistant)
    frigate_line.refuse(asks_for_an_account)
    frigate_is_connected(home_assistant, frigate_line, **FRIGATE_ACCOUNT)
    dialog = add_the_camera(home_assistant)
    dialog.answer(**FRIGATE_ACCOUNT)
    choose(dialog, "people")
    assert dialog.screen["type"] == "create_entry", dialog.screen
    assert recording(home_assistant)["state"] == "on"

    is_about_to_switch(home_assistant, phone)
    # Frigate dates its pass to the second: signing in again gives another one.
    time.sleep(1)
    frigate_line.refuse(ends_the_pass_then_fails)
    refusal = switch_recording(phone, home_assistant, "off")

    assert refusal.startswith("Frigate did not change the recording")
    nothing_left_to_ask(home_assistant)


def test_page_notice_should_stay_when_the_page_opens_for_someone_else(
    home_assistant: HomeAssistant, someone_else: HomeAssistant
) -> None:
    installed(home_assistant)
    add_the_camera(home_assistant)
    add_the_page(home_assistant)

    glance(someone_else)

    assert home_assistant.notices("add_page") != []
    page(home_assistant)
    assert home_assistant.notices("add_page") == []


def test_camera_should_be_read_when_one_of_its_name_was_at_rest(
    home_assistant: HomeAssistant, frigate_line: FrigateLine
) -> None:
    installed(home_assistant)
    frigate_is_connected(home_assistant, frigate_line)
    add_the_camera(home_assistant)
    remove_it(home_assistant)
    wait_for(
        lambda: "front_door" not in frigate_cameras(), "Frigate without the camera"
    )

    add_the_camera(home_assistant, "people")

    wait_for(readers_of_the_small_picture, "Frigate reading the small picture")


def test_frigate_should_restart_once_when_several_ask_for_it(
    home_assistant: HomeAssistant, frigate_line: FrigateLine
) -> None:
    installed(home_assistant)
    frigate_is_connected(home_assistant, frigate_line)
    add_the_camera(home_assistant, "people")
    add_another_camera(home_assistant)
    for camera, name in (("front_door", NAME), ("garden", "Garden")):
        goes_back_to_no_recording(camera)
        wait_for(
            lambda name=name: recording(home_assistant, name)["state"] != "unavailable",
            "The switch answering",
        )
        switch = {"entity_id": recording(home_assistant, name)["entity_id"]}
        home_assistant.post("services/switch/turn_on", switch)

    for refusal, reason in (
        ("500 Internal Server Error", "no_answer"),
        ("403 Forbidden", "frigate_not_allowed"),
    ):
        frigate_line.refuse(
            lambda asked, how=refusal: how if "/api/restart" in asked else None
        )
        refused = open_restart(home_assistant)
        refused.answer()
        assert refused.screen["reason"] == reason
    nothing_left_to_ask(home_assistant)
    assert len(home_assistant.notices("restart_frigate")) == 2

    restarts_asked: list[str] = []
    frigate_line.refuse(
        lambda asked: restarts_asked.append(asked) if "/api/restart" in asked else None
    )
    left, late = open_restart(home_assistant), open_restart(home_assistant)
    left.press()
    left.close()
    # It says so at once, and asks nothing.
    follows = open_restart(home_assistant)
    late.answer()

    assert "confirm" not in follows.shown
    for dialog in (follows, late):
        assert dialog.screen["type"] == "create_entry", dialog.screen
    assert home_assistant.notices("restart_frigate") == []
    assert len(restarts_asked) == 1


def fails_at(frigate_line: FrigateLine, *paths: str) -> None:
    """Have Frigate fail what it is asked at these addresses."""
    frigate_line.refuse(
        lambda asked: (
            "500 Internal Server Error"
            if any(f"{path} HTTP" in asked for path in paths)
            else None
        )
    )


def does_what_was_chosen(kinds: list[str]) -> None:
    """Make sure Frigate looks for this and nothing else, or leaves the camera."""
    camera = frigate_cameras()["front_door"]
    assert camera["objects"]["track"] == kinds
    assert camera["enabled"] is bool(kinds)
    if kinds:
        wait_for(readers_of_the_small_picture, "Frigate reading the small picture")
    else:
        assert not readers_of_the_small_picture()


def pictures_from(home_assistant: HomeAssistant) -> list[str]:
    """Return who gives the pictures Home Assistant shows."""
    return [
        known["platform"]
        for known in home_assistant.ask("config/entity_registry/list")
        if known["entity_id"].startswith("camera.")
        and not known["hidden_by"]
        and not known["disabled_by"]
    ]


def test_choice_should_hold_when_it_is_saved_again_after_a_failure(
    home_assistant: HomeAssistant, frigate_line: FrigateLine
) -> None:
    installed(home_assistant)
    frigate_is_connected(home_assistant, frigate_line)
    add_the_camera(home_assistant)
    switch = recording(home_assistant)["entity_id"]

    def save(kinds: list[str]) -> dict[str, Any]:
        return home_assistant.answer(
            "easy_cameras/look_for", entity=switch, kinds=kinds
        )

    for before, chosen in (([], ["person"]), (["person"], [])):
        for path in ("config/set", "set/enabled", "set/recordings"):
            if path == "set/recordings" and not chosen:
                continue
            assert save(before)["success"]

            fails_at(frigate_line, path)
            refused = save(chosen)["error"]
            # Written before the rest, but for the switch that comes first.
            is_kept = path != "config/set" and not (chosen and path == "set/enabled")
            told = "choice_not_followed" if is_kept else "choice_not_changed"
            assert refused["translation_key"] == told, path
            has = chosen if is_kept else before
            assert frigate_cameras()["front_door"]["objects"]["track"] == has
            assert pictures_from(home_assistant) == ["frigate" if has else "onvif"]

            frigate_line.mend()
            assert save(chosen)["success"]
            does_what_was_chosen(chosen)


def test_choice_should_reach_frigate_when_its_switch_is_disabled(
    home_assistant: HomeAssistant, frigate_line: FrigateLine
) -> None:
    installed(home_assistant)
    frigate_is_connected(home_assistant, frigate_line)
    add_the_camera(home_assistant)
    switch = recording(home_assistant)["entity_id"]
    home_assistant.ask(
        "config/entity_registry/update", entity_id=switch, disabled_by="user"
    )

    for kinds in (["person"], []):
        home_assistant.ask("easy_cameras/look_for", entity=switch, kinds=kinds)
        does_what_was_chosen(kinds)


def test_pause_should_last_when_a_choice_saved_before_still_waits(
    home_assistant: HomeAssistant, frigate_line: FrigateLine
) -> None:
    installed(home_assistant)
    frigate_is_connected(home_assistant, frigate_line)
    add_the_camera(home_assistant)
    heard_of_the_camera(home_assistant)
    switch = recording(home_assistant)["entity_id"]
    # Frigate then has nothing to read: it is asked again to begin, and again.
    switch_off()

    with ThreadPoolExecutor() as other:
        saved = other.submit(
            home_assistant.answer,
            "easy_cameras/look_for",
            entity=switch,
            kinds=["person"],
        )
        wait_for(
            lambda: frigate_cameras()["front_door"]["objects"]["track"],
            "Frigate knowing what to look for",
        )
        home_assistant.post("services/switch/turn_off", {"entity_id": switch})
        assert saved.result()["success"]

    camera = frigate_cameras()["front_door"]
    assert (camera["enabled"], camera["objects"]["track"]) == (False, ["person"])


def test_choice_should_be_the_last_when_two_are_saved_together(
    home_assistant: HomeAssistant, frigate_line: FrigateLine
) -> None:
    installed(home_assistant)
    frigate_is_connected(home_assistant, frigate_line)
    add_the_camera(home_assistant, "people")
    wait_for(readers_of_the_small_picture, "Frigate reading the small picture")
    switch = recording(home_assistant)["entity_id"]

    def save(kinds: list[str]) -> dict[str, Any]:
        return home_assistant.answer(
            "easy_cameras/look_for", entity=switch, kinds=kinds
        )

    with ThreadPoolExecutor() as other:
        first = other.submit(save, [])
        wait_for(
            lambda: not frigate_cameras()["front_door"]["objects"]["track"],
            "Frigate with nothing to look for",
        )
        assert save(["car"])["success"]
        assert first.result()["success"]

    does_what_was_chosen(["car"])
    assert pictures_from(home_assistant) == ["frigate"]


def saved_while_switched(
    home_assistant: HomeAssistant,
    frigate_line: FrigateLine,
    kinds: list[str],
    service: str,
    writes: str | None,
) -> dict[str, Any]:
    """Save, press the switch before Frigate has written it: return what is told."""
    switch = recording(home_assistant)["entity_id"]
    going, goes_on = Event(), Event()

    def hold(asked: str) -> str | None:
        if "config/set HTTP" not in asked:
            return None
        going.set()
        goes_on.wait(30)
        return writes

    frigate_line.refuse(hold)
    with ThreadPoolExecutor() as other:
        saved = other.submit(
            home_assistant.answer, "easy_cameras/look_for", entity=switch, kinds=kinds
        )
        assert going.wait(30)
        pressed = other.submit(
            home_assistant.answer,
            "call_service",
            domain="switch",
            service=service,
            target={"entity_id": switch},
        )
        time.sleep(1)
        goes_on.set()
        pressed.result()
        return saved.result()


def test_failure_should_be_told_when_a_pause_comes_before_it(
    home_assistant: HomeAssistant, frigate_line: FrigateLine
) -> None:
    installed(home_assistant)
    frigate_is_connected(home_assistant, frigate_line)
    add_the_camera(home_assistant, "people")
    heard_of_the_camera(home_assistant)

    told = saved_while_switched(
        home_assistant,
        frigate_line,
        ["car"],
        "turn_off",
        writes="500 Internal Server Error",
    )

    assert not told["success"]
    assert told["error"]["translation_key"] == "choice_not_changed"
    camera = frigate_cameras()["front_door"]
    assert (camera["enabled"], camera["objects"]["track"]) == (False, ["person"])


def test_camera_should_rest_when_its_switch_is_pressed_as_nothing_is_chosen(
    home_assistant: HomeAssistant, frigate_line: FrigateLine
) -> None:
    installed(home_assistant)
    frigate_is_connected(home_assistant, frigate_line)
    add_the_camera(home_assistant, "people")
    heard_of_the_camera(home_assistant)
    wait_for(readers_of_the_small_picture, "Frigate reading the small picture")

    told = saved_while_switched(home_assistant, frigate_line, [], "turn_on", None)

    assert told["success"]
    assert not frigate_cameras()["front_door"]["enabled"]
    wait_for(lambda: not readers_of_the_small_picture(), "Frigate leaving the camera")


def test_question_should_stay_when_frigate_has_not_answered(
    home_assistant: HomeAssistant, frigate_line: FrigateLine, phone: Page
) -> None:
    installed(home_assistant)
    add_the_page(home_assistant)
    frigate_is_connected(home_assistant, frigate_line)
    add_the_camera(home_assistant)
    line = open_view(phone).get_by_role("button", name=re.compile("Frigate looks for"))
    line.tap(timeout=OPENS)
    dialog = choice(phone)
    dialog.get_by_label("Cars").check()
    answers = Event()

    def fails_late(asked: str) -> str | None:
        if "config/set HTTP" not in asked:
            return None
        answers.wait(30)
        return "500 Internal Server Error"

    frigate_line.refuse(fails_late)
    dialog.get_by_role("button", name="Save").tap()

    expect(dialog.get_by_role("status")).to_have_text(
        "Frigate is applying your choice. It can take a few seconds."
    )
    expect(dialog.get_by_role("button", name="Cancel")).to_be_disabled()
    # More than one: a browser may let go at the second.
    for _ in range(3):
        phone.keyboard.press("Escape")
    expect(dialog).to_be_visible()
    answers.set()
    expect(dialog.get_by_role("alert")).to_contain_text(
        "Frigate did not change what it looks for", timeout=OPENS
    )
    frigate_line.mend()
    dialog.get_by_role("button", name="Save").tap()
    expect(dialog).to_have_count(0, timeout=60_000)
    does_what_was_chosen(["car"])


def stops_answering_after_it_took_it(frigate_line: FrigateLine) -> None:
    """Have Frigate take a camera, then answer nothing more."""
    has_it = Event()

    def then_fails(asked: str) -> str | None:
        if has_it.is_set():
            return "503 Service Unavailable"
        if "config/set HTTP" in asked:
            has_it.set()
        return None

    frigate_line.refuse(then_fails)


def test_camera_should_leave_frigate_when_it_stopped_answering_as_it_took_it(
    home_assistant: HomeAssistant, frigate_line: FrigateLine
) -> None:
    installed(home_assistant)
    frigate_is_connected(home_assistant, frigate_line)
    stops_answering_after_it_took_it(frigate_line)

    dialog = add_the_camera(home_assistant, "people")

    assert dialog.screen["step_id"] == "frigate_left"
    assert frigate_cameras()["front_door"]["record"]["enabled"]
    dialog.choose("without_frigate")
    [notice] = wait_for(lambda: home_assistant.notices("left_in_frigate"), "The notice")
    assert notice["translation_placeholders"] == {"name": NAME, "camera": "front_door"}
    restarts(home_assistant)
    assert home_assistant.notices("left_in_frigate") != []

    frigate_line.mend()

    wait_for(lambda: not frigate_cameras(), "Frigate without the camera")
    wait_for(lambda: not home_assistant.notices("left_in_frigate"), "No more notice")


@pytest.mark.parametrize("is_back", [True, False])
def test_notice_should_be_true_when_easy_cameras_leaves_before_frigate_is_back(
    home_assistant: HomeAssistant, frigate_line: FrigateLine, is_back: bool
) -> None:
    installed(home_assistant)
    frigate_is_connected(home_assistant, frigate_line)
    stops_answering_after_it_took_it(frigate_line)
    add_the_camera(home_assistant, "people").choose("without_frigate")
    wait_for(lambda: home_assistant.notices("left_in_frigate"), "The notice")

    if is_back:
        frigate_line.mend()
    uninstall(home_assistant)

    assert home_assistant.notices("left_in_frigate") == []
    still = [
        notice["translation_placeholders"]
        for notice in home_assistant.notices("still_in_frigate")
        # Not those of the scenarios before, that Home Assistant shows until it stops.
        if notice["issue_id"] == "still_in_frigate_front_door"
    ]
    assert still == ([] if is_back else [{"name": NAME, "camera": "front_door"}])
    assert list(frigate_cameras()) == ([] if is_back else ["front_door"])


def test_camera_should_be_ours_when_it_is_added_again_after_frigate_kept_it(
    home_assistant: HomeAssistant, frigate_line: FrigateLine
) -> None:
    installed(home_assistant)
    frigate_is_connected(home_assistant, frigate_line)
    stops_answering_after_it_took_it(frigate_line)
    dialog = add_the_camera(home_assistant, "people")
    dialog.choose("finish")
    # It still does not answer.
    assert dialog.screen["step_id"] == "frigate_left"

    frigate_line.mend()
    dialog.choose("finish")
    assert dialog.screen["step_id"] == "looks_for"
    choose(dialog, "cars")

    assert dialog.screen["type"] == "create_entry", dialog.screen
    does_what_was_chosen(["car"])
    assert home_assistant.notices("left_in_frigate") == []
    remove_it(home_assistant)
    wait_for(lambda: not frigate_cameras(), "Frigate without the camera")


def test_home_should_say_so_when_frigate_may_have_kept_a_camera(
    home_assistant: HomeAssistant, frigate_line: FrigateLine
) -> None:
    installed(home_assistant)
    add_the_camera(home_assistant)
    frigate_is_connected(home_assistant, frigate_line)
    stops_answering_after_it_took_it(frigate_line)

    [told] = home_assistant.ask("easy_cameras/look_for", kinds=["person"])["told"]

    assert told["translation_key"] == "not_sent_left"
    wait_for(lambda: home_assistant.notices("left_in_frigate"), "The notice")
    frigate_line.mend()
    assert home_assistant.ask("easy_cameras/look_for", kinds=["car"]) == {"told": []}
    does_what_was_chosen(["car"])


def test_automation_should_start_once_when_another_kind_joins(
    home_assistant: HomeAssistant, frigate_line: FrigateLine
) -> None:
    installed(home_assistant)
    frigate_is_connected(home_assistant, frigate_line)
    add_the_camera(home_assistant, "people and cars")
    [camera] = [
        known["entity_id"]
        for known in home_assistant.ask("config/entity_registry/list")
        if (known["platform"], known["entity_id"].split(".")[0])
        == ("frigate", "camera")
    ]
    counts = {
        kind: f"states/sensor.front_door_{kind}_count" for kind in ("person", "car")
    }

    def is_counted(kind: str, number: int) -> bool:
        return home_assistant.get(counts[kind]).json()["state"] == str(number)

    def sees(kind: str, number: int) -> None:
        announce(f"frigate/front_door/{kind}", str(number).encode(), kept=False)
        wait_for(lambda: is_counted(kind, number), f"{number} {kind}")

    def last() -> list[str | None]:
        return [
            state["attributes"]["last_triggered"]
            for state in home_assistant.cameras(all_kinds=True)
            if state["attributes"].get("id") == "seen_any"
        ]

    def starts() -> bool:
        """Whether it started since it was last asked."""
        nonlocal before
        time.sleep(1)
        before, since = last(), before
        return before != since

    frigate_said_it_sees_nothing()
    wait_for(lambda: all(is_counted(kind, 0) for kind in counts), "Nothing seen")
    home_assistant.post(
        "config/automation/config/seen_any",
        {
            "alias": "seen_any",
            "triggers": [
                {
                    "trigger": "easy_cameras.something_seen",
                    "target": {"entity_id": [camera]},
                    "options": {"kinds": ["person", "car"]},
                }
            ],
            "actions": [],
        },
    )
    try:
        before = wait_for(last, "The automation")
        sees("person", 1)
        assert starts()
        sees("car", 1)
        assert not starts()
        sees("person", 0)
        sees("person", 1)
        assert not starts()
        sees("person", 0)
        sees("car", 0)
        assert not starts()
        # One that says nothing counts for nothing.
        for unknown in ("unavailable", "unknown"):
            home_assistant.post(counts["person"], {"state": unknown})
            sees("car", 1)
            assert starts()
            sees("car", 0)
    finally:
        home_assistant.delete("config/automation/config/seen_any")
    assert "something_seen" not in str(home_assistant.ask("system_log/list"))


def test_camera_should_not_stay_in_frigate_when_it_cannot_be_left_alone(
    home_assistant: HomeAssistant, frigate_line: FrigateLine
) -> None:
    installed(home_assistant)
    frigate_is_connected(home_assistant, frigate_line)
    fails_at(frigate_line, "set/enabled")

    dialog = add_the_camera(home_assistant)

    assert dialog.screen["step_id"] == "frigate_failed"
    assert frigate_cameras() == {}


def test_camera_should_leave_frigate_when_it_is_removed_on_its_way(
    home_assistant: HomeAssistant, frigate_line: FrigateLine
) -> None:
    installed(home_assistant)
    add_the_camera(home_assistant)
    frigate_is_connected(home_assistant, frigate_line)
    going, goes_on = Event(), Event()

    def hold(asked: str) -> None:
        if "config/set HTTP" in asked:
            going.set()
            goes_on.wait(30)

    frigate_line.refuse(hold)
    with ThreadPoolExecutor() as other:
        sent = other.submit(home_assistant.answer, "easy_cameras/look_for", kinds=[])
        assert going.wait(30)
        again = home_assistant.answer("easy_cameras/look_for", kinds=["car"])
        leave(home_assistant, NAME)
        goes_on.set()
        told = sent.result()

    assert again["error"]["translation_key"] == "already_sending"
    assert told["result"] == {"told": []}
    assert frigate_cameras() == {}


def test_camera_should_be_ours_when_home_assistant_stops_on_its_way(
    home_assistant: HomeAssistant, frigate_line: FrigateLine
) -> None:
    installed(home_assistant)
    add_the_camera(home_assistant)
    frigate_is_connected(home_assistant, frigate_line)
    # Easy Cameras then waits, before it has Frigate's integration start again.
    frigate_line.refuse(
        lambda asked: (
            "500 Internal Server Error"
            if "GET /api/stats" in asked and "X-Cache-Bypass" in asked
            else None
        )
    )
    with ThreadPoolExecutor() as other:
        other.submit(home_assistant.answer, "easy_cameras/look_for", kinds=["person"])
        wait_for(frigate_cameras, "Frigate taking the camera")
        restarts(home_assistant)
    frigate_line.mend()
    heard_of_the_camera(home_assistant)

    remove_it(home_assistant)

    wait_for(lambda: not frigate_cameras(), "Frigate without the camera")


def test_home_should_say_so_when_frigate_had_the_camera(
    home_assistant: HomeAssistant, frigate_line: FrigateLine, phone: Page
) -> None:
    installed(home_assistant)
    add_the_page(home_assistant)
    add_the_camera(home_assistant)
    frigate_is_connected(home_assistant, frigate_line)
    frigate_already_has_it()
    mine = frigates_file()

    phone.goto(f"{HOME_ASSISTANT}/{DASHBOARD}")
    phone.get_by_role("button", name="Record my cameras with Frigate").tap(
        timeout=OPENS
    )
    dialog = choice(phone)
    dialog.get_by_label("Cars").check()
    dialog.get_by_role("button", name="Save").tap()

    expect(dialog.get_by_role("alert")).to_have_text(
        f"Frigate already had the camera {NAME}: change what it looks for in Frigate.",
        timeout=OPENS,
    )
    dialog.get_by_role("button", name="Close").tap()
    expect(dialog).to_have_count(0)
    assert frigates_file() == mine


def test_kind_should_stay_when_only_frigate_knew_it(
    home_assistant: HomeAssistant, frigate_line: FrigateLine
) -> None:
    installed(home_assistant)
    frigate_is_connected(home_assistant, frigate_line)
    add_the_camera(home_assistant, "people")
    switch = recording(home_assistant)["entity_id"]
    # As with the models that see faces: a detail, looked for by itself.
    details = {"model": {"attributes_map": {"person": ["horse"]}}}
    ask_frigate(
        "PUT", "config/set", json={"requires_restart": 0, "config_data": details}
    )
    change_frigate("front_door", "objects", {"objects": {"track": ["person", "horse"]}})

    known = home_assistant.ask("easy_cameras/kinds", entity=switch)
    home_assistant.ask(
        "easy_cameras/look_for", entity=switch, kinds=[*known["chosen"], "car"]
    )

    # Shown, and ticked.
    assert "horse" in known["others"]
    assert known["chosen"] == ["person", "horse"]
    does_what_was_chosen(["person", "horse", "car"])


def test_switch_should_name_frigate_when_a_camera_it_had_looks_for_nothing(
    home_assistant: HomeAssistant, frigate_line: FrigateLine, phone: Page
) -> None:
    installed(home_assistant)
    add_the_page(home_assistant)
    frigate_is_connected(home_assistant, frigate_line)
    frigate_already_has_it(objects={"track": []})
    add_the_camera(home_assistant)

    refusal = switch_recording(phone, home_assistant, "on")

    assert refusal.endswith("do it there, in Settings, Camera configuration, Objects.")


def counted() -> list[str]:
    """Return the cameras in Frigate's figures."""
    return list(ask_frigate("GET", "stats")["cameras"])


def watch_reloads(frigate_line: FrigateLine, failures: int = 0) -> list[list[str]]:
    """List the cameras Frigate counts each time its integration starts.

    Fail the first answers to Easy Cameras, which asks for figures that are new.
    """
    reloads: list[list[str]] = []
    left = [None] * failures

    def watch(asked: str) -> str | None:
        if "GET /api/version" in asked:
            reloads.append(counted())
        if "GET /api/stats" in asked and "X-Cache-Bypass" in asked and left:
            left.pop()
            return "500 Internal Server Error"
        return None

    frigate_line.refuse(watch)
    return reloads


def test_reload_should_wait_for_frigate_when_an_answer_fails(
    home_assistant: HomeAssistant, frigate_line: FrigateLine
) -> None:
    installed(home_assistant)
    frigate_is_connected(home_assistant, frigate_line)
    add_the_camera(home_assistant)
    wait_for(counted, "Frigate counting the camera")

    reloads = watch_reloads(frigate_line, failures=2)
    remove_it(home_assistant)

    assert wait_for(lambda: reloads, "The reload") == [[]]


def test_reload_should_be_one_when_a_second_camera_leaves_before_it(
    home_assistant: HomeAssistant, frigate_line: FrigateLine
) -> None:
    installed(home_assistant)
    frigate_is_connected(home_assistant, frigate_line)
    add_the_camera(home_assistant)
    add_another_camera(home_assistant)
    wait_for(lambda: len(counted()) == 2, "Frigate counting both")

    reloads = watch_reloads(frigate_line)
    leave(home_assistant, NAME)
    wait_for(lambda: counted() == ["garden"], "Frigate forgetting the first")
    leave(home_assistant, "Garden")

    wait_for(lambda: reloads, "The reload")
    # As long as a second one would take.
    wait_for(lambda: counted() == [], "Frigate forgetting the second")
    time.sleep(10)
    assert reloads == [[]]


def turned_by(home_assistant: HomeAssistant) -> Any:
    """Return what the arrows of the only camera press."""
    [camera] = [
        known["entity_id"]
        for known in home_assistant.ask("config/entity_registry/list")
        if known["platform"] == "onvif"
        and known["entity_id"].startswith("camera.")
        and not known["disabled_by"]
    ]
    return home_assistant.ask("easy_cameras/camera", entity=camera)["turn"]


def presses_left(home_assistant: HomeAssistant) -> None:
    """Press what the left arrow presses, and make sure the V380 turned."""
    buttons = wait_for(
        lambda: isinstance(now := turned_by(home_assistant), dict) and now,
        "The arrows of V380 Local",
    )
    assert set(buttons) == {"left", "up", "down", "right"}
    home_assistant.post("services/button/press", {"entity_id": buttons["left"]})
    turns_left_one_step()


def kept_by_v380_local() -> list[dict[str, Any]]:
    """Return what V380 Local keeps of its cameras."""
    entries = json.loads(STORED.read_text())["data"]["entries"]
    return [entry["data"] for entry in entries if entry["domain"] == "v380_local"]


def questions() -> int:
    """Return how many times the V380 was asked whether it is one."""
    return int(ask_camera("v380", "v380-questions"))


def test_account_should_not_be_tried_again_when_home_assistant_restarts(
    home_assistant: HomeAssistant,
) -> None:
    installed(home_assistant)
    v380_local_is_installed(home_assistant)
    add_the_v380(home_assistant, v380_local=True, password="wrong")
    why_no_arrows(home_assistant, "invalid_auth")

    restarts(home_assistant)

    # Longer than a try takes.
    time.sleep(5)
    refused_only_once()
    why_no_arrows(home_assistant, "invalid_auth")
    # As the notice says.
    v380_local_already_has_it(home_assistant)
    presses_left(home_assistant)
    assert home_assistant.notices("no_arrows_invalid_auth") == []


def test_notice_should_say_so_when_v380_local_asks_what_is_not_known(
    home_assistant: HomeAssistant,
) -> None:
    installed(home_assistant)
    v380_local_is_installed(home_assistant)

    add_the_v380(home_assistant, v380_local=True, how="numberless")

    why_no_arrows(home_assistant, "unexpected")
    assert home_assistant.entries("v380_local") == []
    assert home_assistant.ask("config_entries/flow/progress") == []
    assert turned_by(home_assistant) is None


def test_camera_should_be_asked_once_when_an_older_version_added_it(
    home_assistant: HomeAssistant,
) -> None:
    installed(home_assistant)
    v380_local_already_has_it(home_assistant)
    an_older_one_added_it(home_assistant, v380_local=True)
    presses_left(home_assistant)
    asked = questions()

    restarts(home_assistant)

    wait_for(lambda: turned_by(home_assistant), "The arrows")
    assert questions() == asked


@pytest.mark.parametrize("how", ["silent", "closed"])
def test_v380_should_be_asked_again_when_it_did_not_answer(
    home_assistant: HomeAssistant, how: str
) -> None:
    installed(home_assistant)
    v380_local_is_installed(home_assistant)
    ask_camera("v380", how)
    add_the_v380(home_assistant, v380_local=True)
    # Nobody knows what it is: it keeps the arrows ONVIF gives it.
    assert turned_by(home_assistant).startswith("camera.")
    # Longer than it is given to answer.
    time.sleep(6)
    ask_camera("v380", "on")
    ask_camera("v380", "whole")

    # Not before the next start, whatever changes.
    asked = questions()
    home_assistant_already_has_it(home_assistant)
    time.sleep(3)
    assert questions() == asked
    restarts(home_assistant)

    v380_local_has_it(home_assistant)
    assert questions() == asked + 1


def test_v380_local_should_keep_its_address_when_it_is_a_name(
    home_assistant: HomeAssistant,
) -> None:
    installed(home_assistant)
    v380_local_already_has_it(home_assistant, "v380")

    add_the_v380(home_assistant, v380_local=True)

    presses_left(home_assistant)
    # Home Assistant writes it a moment later.
    time.sleep(3)
    assert [kept["host"] for kept in kept_by_v380_local()] == ["v380"]


def test_arrows_should_follow_when_the_v380_changes_address(
    home_assistant: HomeAssistant,
) -> None:
    installed(home_assistant)
    v380_local_is_installed(home_assistant)
    add_the_v380(home_assistant, v380_local=True)
    v380_local_has_it(home_assistant)
    here, before = address("v380"), address("mosquitto")

    rewrite(
        home_assistant, lambda entries: change_v380_local(entries, "host", here, before)
    )

    wait_for(
        lambda: [kept["host"] for kept in kept_by_v380_local()] == [here],
        "V380 Local knowing the address",
    )
    presses_left(home_assistant)
    # It is still the one that Easy Cameras takes back.
    remove_it(home_assistant)
    wait_for(lambda: not home_assistant.entries("v380_local"), "V380 Local without it")


def change_v380_local(
    entries: list[dict[str, Any]], what: str, before: Any, after: Any
) -> bool:
    """Change what V380 Local keeps, once it does."""
    for entry in entries:
        if entry["domain"] == "v380_local" and entry["data"].get(what) == before:
            entry["data"][what] = after
            return True
    return False


def test_notice_should_say_so_when_v380_local_has_the_camera_switched_off(
    home_assistant: HomeAssistant,
) -> None:
    installed(home_assistant)
    v380_local_already_has_it(home_assistant)
    [entry] = home_assistant.entries("v380_local")

    def disable(by: str | None) -> None:
        home_assistant.ask(
            "config_entries/disable", entry_id=entry["entry_id"], disabled_by=by
        )

    disable("user")
    add_the_v380(home_assistant, v380_local=True)

    _, told = why_no_arrows(home_assistant, "switched_off")
    assert "(/config/integrations/integration/v380_local)" in told
    assert turned_by(home_assistant) is None
    disable(None)
    presses_left(home_assistant)
    assert home_assistant.notices("no_arrows_switched_off") == []

    # Or it is taken out rather than switched on.
    disable("user")
    why_no_arrows(home_assistant, "switched_off")
    home_assistant.remove(entry)
    wait_for(
        lambda: not home_assistant.notices("no_arrows_switched_off"),
        "The notice leaving",
    )
    assert turned_by(home_assistant) is None
    v380_local_does_not_get_it_back(home_assistant)


def test_notice_should_say_so_when_v380_local_could_not_start(
    home_assistant: HomeAssistant,
) -> None:
    installed(home_assistant)
    v380_local_already_has_it(home_assistant)
    add_the_v380(home_assistant, v380_local=True)
    presses_left(home_assistant)
    account = kept_by_v380_local()[0]

    def break_it(entries: list[dict[str, Any]]) -> bool:
        for entry in entries:
            if entry["domain"] == "v380_local":
                del entry["data"]["number"]
                return True
        return False

    def mend_it(entries: list[dict[str, Any]]) -> bool:
        for entry in entries:
            if entry["domain"] == "v380_local":
                entry["data"] = account
                return True
        return False

    rewrite(home_assistant, break_it)
    why_no_arrows(home_assistant, "not_started")
    assert turned_by(home_assistant) is None

    rewrite(home_assistant, mend_it)
    wait_for(lambda: turned_by(home_assistant), "The arrows")
    assert home_assistant.notices("no_arrows_not_started") == []


def test_notice_should_say_so_when_home_assistant_gives_no_account(
    home_assistant: HomeAssistant,
) -> None:
    installed(home_assistant)
    add_the_v380(home_assistant, v380_local=False)
    why_no_arrows(home_assistant, "missing")

    ask_camera("v380", "shy")
    have_v380_local(home_assistant)

    why_no_arrows(home_assistant, "no_account")
    assert ask_camera("v380", "v380-refusals") == "0"
    ask_camera("v380", "on")
    ask_camera("v380", "whole")
    restarts(home_assistant)
    presses_left(home_assistant)
    assert home_assistant.notices("no_arrows_no_account") == []
