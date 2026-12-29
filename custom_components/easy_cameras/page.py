"""The Cameras page, made of Home Assistant's own cards."""

from hashlib import sha256
from pathlib import Path
from typing import Any
from urllib.parse import urlencode

from homeassistant.components import websocket_api
from homeassistant.components.frontend import add_extra_js_url, remove_extra_js_url
from homeassistant.components.http import StaticPathConfig
from homeassistant.config_entries import ConfigEntry, ConfigSubentry
from homeassistant.const import (
    STATE_OFF,
    STATE_ON,
    STATE_UNAVAILABLE,
    STATE_UNKNOWN,
)
from homeassistant.core import HomeAssistant, callback
from homeassistant.helpers import entity_registry as er
from homeassistant.helpers import issue_registry as ir
from homeassistant.helpers.dispatcher import async_dispatcher_send
from homeassistant.helpers.translation import async_get_translations
from homeassistant.util.hass_dict import HassKey
import probatio

from . import card, frigate, kinds, onvif
from .const import CONF_FRIGATE, CONF_ONVIF, DOMAIN

# What Home Assistant's pages load, and what each says of itself where Home Assistant
# lists it: this page among the dashboards, one camera among the cards.
SCRIPTS = {"page.js": "page", "card.js": "card", "kinds.js": None}

HERE = Path(__file__).parent

# In place of the picture of a camera that does not answer, as large as it: a crossed
# camera on grey.
SILENT = "data:image/svg+xml,%3Csvg xmlns='http://www.w3.org/2000/svg' viewBox='-68 -29 160 90'%3E%3Cpath fill='%235f6368' d='M-68-29H92V61H-68Z'/%3E%3Cpath fill='%23fff' d='M3.27,2L2,3.27L4.73,6H4A1,1 0 0,0 3,7V17A1,1 0 0,0 4,18H16C16.2,18 16.39,17.92 16.54,17.82L19.73,21L21,19.73M5,16V8H6.73L14.73,16M21,6.5L17,10.5V7A1,1 0 0,0 16,6H9.82L11.82,8H15V11.18L21,17.18V6.5Z'/%3E%3C/svg%3E"

CHANGED = f"{DOMAIN}_page_changed"

# The notice that is there until the page was opened once.
ADD_PAGE = "add_page"
# With a target, Home Assistant loads anew: a page already open lacks our script.
LINK = {
    "link": '<a href="/config/lovelace/dashboards" target="_top">',
    "end": "</a>",
}

# Frigate's own guides: nothing to keep up to date here.
FRIGATE_GUIDES = {
    "install": "https://docs.frigate.video/frigate/installation",
    "connect": "https://docs.frigate.video/integrations/home-assistant",
}


class CamerasPage:
    """Made again from the cameras each time it is shown, never stored."""

    def __init__(
        self, hass: HomeAssistant, entry: ConfigEntry, scripts: list[str]
    ) -> None:
        """Keep what the page is made from, and the addresses of our scripts."""
        self.hass = hass
        self.scripts = scripts
        self._entry = entry
        self._told: Any = None

    @property
    def changes(self) -> str | None:
        """Return the entity that tells the pages already open to ask again."""
        return er.async_get(self.hass).async_get_entity_id(
            "sensor", DOMAIN, self._entry.entry_id
        )

    async def async_load(self, is_admin: bool, language: str) -> dict[str, Any]:
        """Return the page as a dashboard: what who opens it may do, in their words."""
        texts = await _async_texts(self.hass, language)
        # Without it, the camera was only just added: the page is made again.
        cameras = [
            (camera, answers)
            for camera in self._entry.subentries.values()
            if (answers := self._entity("binary_sensor", camera))
        ]
        sections = [
            {"type": "grid", "cards": self._glance(camera, answers, texts)}
            for camera, answers in cameras
        ]
        if is_admin:
            # Under the cameras, never beside them.
            sections.append(
                {"type": "grid", "column_span": 3, "cards": self._set_up(texts)}
            )
        return {
            "title": texts["cameras"],
            "views": [
                {
                    "title": texts["cameras"],
                    "type": "sections",
                    "max_columns": 3,
                    "sections": sections,
                },
                *(self._view(camera, answers) for camera, answers in cameras),
            ],
        }

    def _entity(self, kind: str, camera: ConfigSubentry) -> str | None:
        """Return what Easy Cameras itself says of a camera."""
        return er.async_get(self.hass).async_get_entity_id(
            kind, DOMAIN, camera.subentry_id
        )

    def _glance(
        self, camera: ConfigSubentry, answers: str, texts: dict[str, str]
    ) -> list[dict]:
        """Show a camera: its name, one fact at most, and its live picture."""
        opens = _press({"action": "navigate", "navigation_path": _path(answers)})
        pictures: list[tuple[str, list[dict]]] = []
        facts = []
        if server := frigate.connected(self.hass):
            name = camera.data[CONF_FRIGATE]
            switch = self._entity("switch", camera)
            records = [_is(switch, STATE_ON)] if name and switch else []
            if name and (entity := frigate.camera_entity(self.hass, server, name)):
                # First: it spares the camera, which Frigate already reads.
                pictures.append((entity, records))
            if records and (seen := self._entity("sensor", camera)):
                facts.append(
                    {
                        "type": "entity",
                        "entity": seen,
                        "name": texts["seen"],
                        "state_content": ["name", "state"],
                        "show_icon": False,
                        "visibility": [_is_known(seen), *records],
                    }
                )
            if switch or not name:
                facts.append(
                    {
                        "type": "button",
                        "text": texts["not_recorded"],
                        # Frigate said so, or does not have it.
                        "visibility": [_is(switch, STATE_OFF)] if name else [],
                    }
                )
        if entity := onvif.camera_entity(self.hass, camera.data[CONF_ONVIF]):
            pictures.append((entity, []))
        cards = []
        shown: list[dict] = []
        for entity, needs in pictures:
            shows = _all([_not([_is(answers, STATE_OFF)]), _is_known(entity), *needs])
            cards.append(
                {
                    "entity": entity,
                    "camera_view": "live",
                    "show_name": False,
                    "visibility": [shows, *(_not([other]) for other in shown)],
                }
            )
            shown.append(shows)
        cards.append(
            {
                "entity": answers,
                "image": SILENT,
                "name": texts["silent"],
                "visibility": [_not([other]) for other in shown],
            }
        )
        for fact in facts:
            # Nothing is said of a camera that does not answer.
            fact["visibility"].append({"condition": "or", "conditions": shown})
        return [
            {
                "type": "heading",
                "heading": camera.title,
                "badges": [fact | opens for fact in facts],
                **opens,
            },
            *(
                {
                    "type": "picture-entity",
                    "show_state": False,
                    "aspect_ratio": "16:9",
                    "grid_options": {"columns": 12},
                    **card,
                    **opens,
                }
                for card in cards
            ),
        ]

    def _view(self, camera: ConfigSubentry, answers: str) -> dict:
        """Show a camera alone, on a page of its own, whatever pictures it has left."""
        entity = onvif.camera_entity(self.hass, camera.data[CONF_ONVIF]) or answers
        return {
            "title": camera.title,
            "path": _path(answers),
            "type": "panel",
            "subview": True,
            "cards": [{"type": "custom:easy-cameras-camera", "entity": entity}],
        }

    def _set_up(self, texts: dict[str, str]) -> list[dict]:
        """Offer what Home Assistant lets only an administrator do."""
        cameras = self._entry.subentries.values()
        add = _press(
            {
                "action": "navigate",
                "navigation_path": f"/config/integrations/integration/{DOMAIN}",
            }
        )
        cards = []
        if frigate.connected(self.hass) is None:
            about = texts["frigate_help"].format(**FRIGATE_GUIDES)
            cards.append(
                {
                    "type": "markdown",
                    "content": f"<details><summary><b>{texts['frigate']}</b></summary>"
                    f"\n\n{about}\n\n</details>",
                    "grid_options": {"columns": 12},
                }
            )
        elif not all(camera.data[CONF_FRIGATE] for camera in cameras):
            cards.append(
                {
                    "type": "button",
                    "name": texts["send_to_frigate"],
                    "show_icon": False,
                    "grid_options": {"columns": 12, "rows": 1},
                    # What kinds.js waits for.
                    **_press({"action": "fire-dom-event", DOMAIN: {}}),
                }
            )
        if cameras:
            cards.append(
                {
                    "type": "heading",
                    "heading": texts["add"],
                    "heading_style": "subtitle",
                    "icon": "mdi:plus",
                    **add,
                }
            )
        else:
            # Alone on the page, it is the thing to do.
            cards.insert(
                0,
                {
                    "type": "button",
                    "name": texts["add"],
                    "icon": "mdi:plus",
                    "grid_options": {"columns": 12, "rows": 2},
                    **add,
                },
            )
        return cards

    @callback
    def async_refresh(self) -> None:
        """Show what changed on the pages already open.

        Only then: Home Assistant makes the whole page again, whatever plays on it.
        """
        made_of = (
            frigate.connected(self.hass) is None,
            [
                (camera.title, card.about_camera(self.hass, camera))
                for camera in self._entry.subentries.values()
            ],
        )
        if made_of != self._told:
            self._told = made_of
            async_dispatcher_send(self.hass, CHANGED)


PAGE: HassKey[CamerasPage] = HassKey(f"{DOMAIN}_page")


async def async_setup(hass: HomeAssistant) -> None:
    """Serve our scripts, and answer them."""
    await hass.http.async_register_static_paths(
        [
            StaticPathConfig(f"/{DOMAIN}/{file}", str(HERE / file), True)
            for file in SCRIPTS
        ]
    )
    websocket_api.async_register_command(hass, _async_open)
    card.async_setup(hass)
    kinds.async_setup(hass)


@websocket_api.websocket_command(
    {
        probatio.Required("type"): f"{DOMAIN}/page",
        # Not said by a page open since before an update.
        probatio.Optional("language"): str,
    }
)
@websocket_api.async_response
async def _async_open(
    hass: HomeAssistant, connection: websocket_api.ActiveConnection, msg: dict[str, Any]
) -> None:
    """Return the page to who opens it, who then no longer needs to be told of it."""
    language = msg.get("language", hass.config.language)
    if (page := hass.data.get(PAGE)) is None:
        texts = await _async_texts(hass, language, "exceptions")
        card = {"type": "markdown", "content": texts["not_running.message"]}
        connection.send_result(msg["id"], {"page": {"views": [{"cards": [card]}]}})
        return
    # Only an administrator can add it.
    if connection.user.is_admin:
        ir.async_delete_issue(hass, DOMAIN, ADD_PAGE)
    connection.send_result(
        msg["id"],
        {
            "page": await page.async_load(connection.user.is_admin, language),
            "changes": page.changes,
        },
    )


async def async_offer(hass: HomeAssistant, entry: ConfigEntry) -> CamerasPage:
    """Offer the page among the dashboards that Home Assistant can add."""
    files = await hass.async_add_executor_job(
        lambda: sorted((HERE / "translations").glob("*.json"))
    )
    texts = {file.stem: await _async_texts(hass, file.stem) for file in files}
    addresses = []
    for script, description in SCRIPTS.items():
        content = await hass.async_add_executor_job((HERE / script).read_bytes)
        # Another address for another script: browsers keep the one they have.
        about = {"v": sha256(content).hexdigest()[:8]}
        if description:
            # In every language: only the browser knows who reads.
            for language, said in texts.items():
                about[f"title.{language}"] = said["cameras"]
                about[f"description.{language}"] = said[description]
        addresses.append(f"/{DOMAIN}/{script}?{urlencode(about)}")
    async_withdraw(hass)
    page = CamerasPage(hass, entry, addresses)
    hass.data[PAGE] = page
    for address in page.scripts:
        add_extra_js_url(hass, address)
    return page


@callback
def async_withdraw(hass: HomeAssistant) -> None:
    """Offer the page no longer. A dashboard already made of it is the user's."""
    if page := hass.data.pop(PAGE, None):
        for address in page.scripts:
            remove_extra_js_url(hass, address)


@callback
def async_tell(hass: HomeAssistant) -> None:
    """Tell how to add the page, until it was opened once."""
    ir.async_create_issue(
        hass,
        DOMAIN,
        ADD_PAGE,
        is_fixable=False,
        is_persistent=True,
        severity=ir.IssueSeverity.WARNING,
        translation_key=ADD_PAGE,
        translation_placeholders=LINK,
    )


@callback
def async_was_opened(hass: HomeAssistant) -> bool:
    """Whether the user already found the page."""
    return ir.async_get(hass).async_get_issue(DOMAIN, ADD_PAGE) is None


def _path(answers: str) -> str:
    """Return where the page shows a camera alone, from the page itself.

    Named after our own entity, which stays when its picture is another's.
    """
    return f"camera-{answers.partition('.')[2]}"


def _press(action: dict[str, Any]) -> dict[str, Any]:
    """Do the same however long it is pressed: nothing of Home Assistant opens."""
    none = {"action": "none"}
    return {"tap_action": action, "hold_action": none, "double_tap_action": none}


def _is(entity: str, state: str) -> dict[str, Any]:
    return {"condition": "state", "entity": entity, "state": state}


def _is_known(entity: str) -> dict[str, Any]:
    unknown = [STATE_UNKNOWN, STATE_UNAVAILABLE]
    return {"condition": "state", "entity": entity, "state_not": unknown}


def _all(conditions: list[dict]) -> dict[str, Any]:
    return {"condition": "and", "conditions": conditions}


def _not(conditions: list[dict]) -> dict[str, Any]:
    return {"condition": "not", "conditions": conditions}


async def _async_texts(
    hass: HomeAssistant, language: str, category: str = "common"
) -> dict[str, str]:
    texts = await async_get_translations(hass, language, category, {DOMAIN})
    place = f"component.{DOMAIN}.{category}."
    return {key.removeprefix(place): text for key, text in texts.items()}
