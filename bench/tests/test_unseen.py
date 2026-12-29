"""What no scenario tells: a mistake the user would only see if it came back."""

import re
import time

from camera_view import open_view, recording, switch_recording
from conftest import (
    FRIGATE_ACCOUNT,
    FrigateLine,
    HomeAssistant,
    ask_frigate,
    frigate_cameras,
    wait_for,
)
from playwright.sync_api import Page, expect
from test_specs import (
    add_the_camera,
    add_the_page,
    choose,
    frigate_is_connected,
    glance,
    installed,
    nothing_left_to_ask,
    page,
    readers_of_the_small_picture,
    remove_it,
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


def test_choice_should_have_no_button_when_who_looks_is_not_an_administrator(
    home_assistant: HomeAssistant,
    frigate_line: FrigateLine,
    someone_else: HomeAssistant,
    their_phone: Page,
) -> None:
    installed(home_assistant)
    add_the_page(home_assistant)
    frigate_is_connected(home_assistant, frigate_line)
    add_the_camera(home_assistant, "cars")
    switch = recording(home_assistant)["entity_id"]

    view = open_view(their_phone)

    expect(view.get_by_text("Frigate looks for")).to_be_visible()
    expect(view.get_by_text("Cars")).to_be_visible()
    expect(view.get_by_role("button", name="Frigate looks for")).to_have_count(0)
    refused = someone_else.answer("easy_cameras/look_for", entity=switch, kinds=[])
    assert refused["error"]["code"] == "unauthorized"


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
