"""Photograph the product in a real browser, as a new user meets it."""

from collections.abc import Iterator
import io
import json
from pathlib import Path
import re
import time
from typing import Any

from conftest import (
    CAMERAS,
    CLIENT_ID,
    HOME_ASSISTANT,
    FrigateLine,
    HomeAssistant,
    announce,
    ask_frigate,
    frigate_cameras,
    wait_for,
)
from PIL import Image, ImageDraw
from playwright.sync_api import Browser, Page, sync_playwright
import pytest
from test_specs import ACCOUNT, frigate_is_connected, installed, people_seen

SCREENS = Path("/screens")
PHONE = {"viewport": {"width": 390, "height": 600}, "device_scale_factor": 2}

# What moves between two runs of the same code. Beside each picture, the same without them
# tells whether the screen changed: `<screen>.still.png`.
MOVES = "video, ha-markdown-element img, hui-timestamp-display { visibility: hidden }"
ADDRESS = r"\d+(\.\d+){3}"
FORGET = """(all, moves) => all.forEach(one => {
    one.textContent = one.textContent.replace(RegExp(moves), "")
})"""

# A video plays, a picture is loaded, anything else is there.
SHOWS = """all => all.length > 0 && all.every(
    one => (one.currentTime ?? one.naturalWidth ?? 1) > 0
)"""

# How much of a dialog is out of sight: it scrolls inside itself.
CUT = """all => Math.max(0, ...all.map(one =>
    getComputedStyle(one).overflowY == "auto" ? one.scrollHeight - one.clientHeight : 0
))"""


def still(page: Page, **kept: Any) -> bytes:
    """Photograph the screen without what moves."""
    return page.screenshot(full_page=True, animations="disabled", style=MOVES, **kept)


def shoot(page: Page, screen: str, *there: str) -> None:
    """Photograph a screen once it shows `there` and stands still."""
    page.mouse.move(0, 0)
    page.set_viewport_size(PHONE["viewport"])
    wait_for(
        lambda: all(page.locator(one).evaluate_all(SHOWS) for one in there), screen
    )

    def stands_still() -> bool:
        cut = page.locator("ha-dialog *").evaluate_all(CUT)
        height = page.viewport_size["height"] + cut
        page.set_viewport_size(PHONE["viewport"] | {"height": height})
        before = still(page)
        time.sleep(1)
        return before == still(page)

    wait_for(stands_still, f"{screen} standing still")
    page.screenshot(full_page=True, path=SCREENS / f"{screen}.png")
    page.get_by_text(re.compile(ADDRESS)).evaluate_all(FORGET, ADDRESS)
    still(page, path=SCREENS / f"{screen}.still.png")


def person() -> bytes:
    """Draw the photo Frigate cuts around a person: nobody walks by a test pattern."""
    photo = Image.new("RGB", (120, 270), "#cfd8dc")
    draw = ImageDraw.Draw(photo)
    draw.ellipse((40, 40, 80, 80), fill="#455a64")
    draw.rounded_rectangle((25, 90, 95, 300), 30, fill="#455a64")
    jpeg = io.BytesIO()
    photo.save(jpeg, "JPEG")
    return jpeg.getvalue()


@pytest.fixture(scope="module")
def browser(home_assistant: HomeAssistant) -> Iterator[Browser]:
    """Answer the questions of a new Home Assistant, and open a browser."""
    for question in ("core_config", "analytics", "integration"):
        home_assistant.post(
            f"onboarding/{question}",
            {"client_id": CLIENT_ID, "redirect_uri": CLIENT_ID},
        )
    for old in SCREENS.rglob("*.png"):
        old.unlink()
    with sync_playwright() as playwright:
        yield playwright.chromium.launch()


@pytest.mark.parametrize(("language", "name"), [("en", "Front door"), ("fr", "Entrée")])
def test_product_should_be_photographed_when_a_new_user_sets_it_up(
    home_assistant: HomeAssistant,
    frigate_line: FrigateLine,
    browser: Browser,
    language: str,
    name: str,
) -> None:
    """Take every screen, in the order the user meets them: one `shoot` each."""
    home_assistant.ask("config/core/update", language=language)
    installed(home_assistant)
    texts = {
        key: text
        for category in ("common", "config_subentries")
        for key, text in home_assistant.ask(
            "frontend/get_translations",
            language=language,
            category=category,
            integration=["easy_cameras"],
        )["resources"].items()
    }
    dialog = "component.easy_cameras.config_subentries.camera"
    signed_in = {
        "hassUrl": HOME_ASSISTANT,
        "access_token": home_assistant.ask(
            "auth/long_lived_access_token", client_name=language, lifespan=1
        ),
        "expires": (time.time() + 3600) * 1000,
    }
    page = browser.new_page(
        **PHONE,
        locale=language,
        storage_state={
            "origins": [
                {
                    "origin": HOME_ASSISTANT,
                    "localStorage": [
                        {"name": "hassTokens", "value": json.dumps(signed_in)}
                    ],
                }
            ]
        },
    )

    page.goto(f"{HOME_ASSISTANT}/easy-cameras")
    shoot(page, f"{language}/no-camera", "hui-markdown-card")

    page.goto(f"{HOME_ASSISTANT}/config/integrations/integration/easy_cameras")
    page.get_by_role("button", name=texts[f"{dialog}.initiate_flow.user"]).click()
    # Every camera of the bench, then "not in the list".
    shoot(page, f"{language}/add", f"ha-radio-option >> nth={len(CAMERAS)}")

    page.get_by_text("Tapo C200").click()
    page.keyboard.press("Enter")
    shoot(page, f"{language}/account", "input[name=password]")

    for field, value in ({"name": name} | ACCOUNT).items():
        page.locator(f"input[name={field}]").fill(value)
    page.keyboard.press("Enter")
    shoot(page, f"{language}/check", "ha-markdown-element img")

    page.get_by_text(texts[f"{dialog}.step.check.menu_options.finish"]).click()
    page.locator("step-flow-create-entry").wait_for()
    page.goto(f"{HOME_ASSISTANT}/easy-cameras")
    shoot(page, f"{language}/no-frigate", "video")

    frigate_is_connected(home_assistant, frigate_line)
    offer = texts["component.easy_cameras.common.send_to_frigate"]
    shoot(page, f"{language}/frigate", "video", f"text={offer}")

    home_assistant.post("services/easy_cameras/send_to_frigate", {})
    [camera] = frigate_cameras()
    # No person walks by a test pattern: Frigate is told that it saw one.
    ask_frigate(
        "POST",
        f"events/{camera}/person/create",
        json={"duration": 1, "pre_capture": 0},
    )
    wait_for(people_seen, "The person in Frigate")
    announce(f"frigate/{camera}/person/snapshot", person())
    shoot(page, f"{language}/cameras", "video", "hui-timestamp-display")

    page.close()
