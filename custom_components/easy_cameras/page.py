"""The Cameras page, made of Home Assistant's own cards."""

from hashlib import sha256
from pathlib import Path
from typing import Any
from urllib.parse import quote, urlencode

from homeassistant.components import websocket_api
from homeassistant.components.frontend import add_extra_js_url, remove_extra_js_url
from homeassistant.components.http import StaticPathConfig
from homeassistant.config_entries import ConfigEntry, ConfigSubentry
from homeassistant.const import STATE_ON, STATE_UNAVAILABLE, STATE_UNKNOWN
from homeassistant.core import HomeAssistant, callback
from homeassistant.helpers import entity_registry as er
from homeassistant.helpers import issue_registry as ir
from homeassistant.helpers.dispatcher import async_dispatcher_send
from homeassistant.helpers.translation import async_get_translations
from homeassistant.util.hass_dict import HassKey

from . import card, frigate, onvif
from .cameras import best_picture
from .const import CONF_FRIGATE, CONF_ONVIF, DOMAIN

# What Home Assistant's pages load, and what each says of itself where Home Assistant
# lists it: this page among the dashboards, one camera among the cards.
SCRIPTS = {"page.js": "page", "card.js": "card"}

HERE = Path(__file__).parent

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


# The arrows under a picture, in the words of the ONVIF integration's action.
TURNS = (("pan", "LEFT"), ("tilt", "UP"), ("tilt", "DOWN"), ("pan", "RIGHT"))


class CamerasPage:
    """Made again from the cameras each time it is shown, never stored."""

    def __init__(
        self, hass: HomeAssistant, entry: ConfigEntry, scripts: list[str]
    ) -> None:
        """Keep what the page is made from, and the addresses of our scripts."""
        self.hass = hass
        self.scripts = scripts
        self._entry = entry
        self._unwatched: set[str] = set()

    @property
    def changes(self) -> str | None:
        """Return the entity that tells the pages already open to ask again."""
        return er.async_get(self.hass).async_get_entity_id(
            "sensor", DOMAIN, self._entry.entry_id
        )

    async def async_load(self, is_admin: bool) -> dict[str, Any]:
        """Return the page as a dashboard, with only what who opens it may do."""
        texts = await _async_texts(self.hass)
        sections = [
            self._cards(camera, texts) for camera in self._entry.subentries.values()
        ]
        if is_admin:
            sections += self._set_up(texts)
        return {
            "title": texts["cameras"],
            "views": [
                {
                    "title": texts["cameras"],
                    "type": "sections",
                    "max_columns": 3,
                    "sections": [
                        {"type": "grid", "cards": cards} for cards in sections if cards
                    ],
                }
            ],
        }

    def _set_up(self, texts: dict[str, str]) -> list[list[dict]]:
        """Offer what Home Assistant lets only an administrator do."""
        sections = []
        if frigate.connected(self.hass) is None:
            sections.append(
                [
                    {
                        "type": "markdown",
                        "content": texts["frigate"].format(**FRIGATE_GUIDES),
                    }
                ]
            )
        elif not all(
            camera.data[CONF_FRIGATE] for camera in self._entry.subentries.values()
        ):
            sections.append(
                [
                    _button(
                        texts["send_to_frigate"],
                        "mdi:record-rec",
                        {
                            "action": "perform-action",
                            "perform_action": f"{DOMAIN}.send_to_frigate",
                        },
                    )
                ]
            )
        sections.append(
            [
                _button(
                    texts["add"],
                    "mdi:plus",
                    {
                        "action": "navigate",
                        "navigation_path": f"/config/integrations/integration/{DOMAIN}",
                    },
                )
            ]
        )
        return sections

    def _cards(self, camera: ConfigSubentry, texts: dict[str, str]) -> list[dict]:
        """Show the camera, or say that it does not answer: never an old picture."""
        picture = {
            "type": "picture-entity",
            "entity": best_picture(
                self.hass, camera.data, camera.subentry_id not in self._unwatched
            ),
            "name": camera.title,
            "camera_view": "live",
            "show_state": False,
            "aspect_ratio": "16:9",
            "grid_options": {"columns": 12},
        }
        shown = [picture, *self._arrows(camera), *self._recording(camera, texts)]
        answers = er.async_get(self.hass).async_get_entity_id(
            "binary_sensor", DOMAIN, camera.subentry_id
        )
        kept = self._kept(camera, texts)
        if answers is None:
            return [*shown, *kept] if picture["entity"] else []
        is_on = {"condition": "state", "entity": answers}
        off = {
            "type": "markdown",
            "title": camera.title,
            "content": texts["off"],
            "grid_options": {"columns": 12},
        }
        return [
            *(
                {
                    "type": "conditional",
                    "conditions": [is_on | {"state": STATE_ON}],
                    "card": card,
                }
                for card in shown
            ),
            {
                "type": "conditional",
                "conditions": [is_on | {"state_not": STATE_ON}],
                "card": off,
            },
            *kept,
        ]

    def _arrows(self, camera: ConfigSubentry) -> list[dict]:
        """Let the ONVIF integration turn the camera, when it can turn."""
        if not onvif.can_turn(self.hass, camera.data):
            return []
        target = onvif.camera_entity(self.hass, camera.data[CONF_ONVIF])
        return [
            {
                "type": "horizontal-stack",
                "cards": [
                    {
                        "type": "button",
                        "icon": f"mdi:arrow-{way.lower()}",
                        "show_name": False,
                        "tap_action": {
                            "action": "perform-action",
                            "perform_action": f"{onvif.ONVIF}.ptz",
                            "target": {"entity_id": target},
                            "data": {
                                "move_mode": "ContinuousMove",
                                "continuous_duration": 0.5,
                                axis: way,
                            },
                        },
                        # A long press turns too, and opens nothing.
                        "hold_action": {"action": "none"},
                    }
                    for axis, way in TURNS
                ],
                "grid_options": {"columns": 12},
            }
        ]

    def _recording(self, camera: ConfigSubentry, texts: dict[str, str]) -> list[dict]:
        """Let the user stop Frigate's recording of a camera, and start it again."""
        switch = er.async_get(self.hass).async_get_entity_id(
            "switch", DOMAIN, camera.subentry_id
        )
        if switch is None:
            return []
        return [
            {
                "type": "tile",
                "entity": switch,
                "name": texts["recording"],
                "icon": "mdi:record-rec",
                "features": [{"type": "toggle"}],
                "features_position": "inline",
                "grid_options": {"columns": 12},
            }
        ]

    def _kept(self, camera: ConfigSubentry, texts: dict[str, str]) -> list[dict]:
        """Show what Frigate keeps of a camera, even when the camera is off."""
        server = frigate.connected(self.hass)
        name = camera.data[CONF_FRIGATE]
        if not name or server is None:
            return []
        kept = []
        # Above the photo it captions, which Frigate's integration dates from when
        # it last received it.
        if seen := er.async_get(self.hass).async_get_entity_id(
            "sensor", DOMAIN, camera.subentry_id
        ):
            kept.append(
                _once_known(
                    seen,
                    {"type": "tile", "name": texts["last_person"], "icon": "mdi:walk"},
                )
            )
        if person := frigate.person_entity(self.hass, server, name):
            kept.append(
                _once_known(
                    person,
                    {
                        "type": "picture-entity",
                        "show_name": False,
                        "show_state": False,
                        "aspect_ratio": "16:9",
                        # Frigate cuts the picture around the person: it is narrow.
                        "fit_mode": "contain",
                    },
                )
            )
        if clips := frigate.clips(self.hass, server, name):
            kept.append(
                _button(
                    texts["clips"],
                    "mdi:filmstrip",
                    {
                        "action": "navigate",
                        "navigation_path": "/media-browser/browser/"
                        + quote(f"video,{clips}", safe=""),
                    },
                )
            )
        return kept

    @callback
    def async_watched(self, camera: ConfigSubentry, watched: bool) -> None:
        """Learn whether Frigate looks at a camera: its picture there stops if not."""
        if watched == (camera.subentry_id in self._unwatched):
            self._unwatched ^= {camera.subentry_id}
            self.async_refresh()

    @callback
    def async_refresh(self) -> None:
        """Show the change on the pages already open."""
        async_dispatcher_send(self.hass, CHANGED)


PAGE: HassKey[CamerasPage] = HassKey(f"{DOMAIN}_page")


async def async_setup(hass: HomeAssistant) -> None:
    """Serve our scripts, and answer them."""
    await hass.http.async_register_static_paths(
        [
            StaticPathConfig(f"/{DOMAIN}/{script}", str(HERE / script), True)
            for script in SCRIPTS
        ]
    )
    websocket_api.async_register_command(hass, _async_open)
    card.async_setup(hass)


@websocket_api.websocket_command({"type": f"{DOMAIN}/page"})
@websocket_api.async_response
async def _async_open(
    hass: HomeAssistant, connection: websocket_api.ActiveConnection, msg: dict[str, Any]
) -> None:
    """Return the page to who opens it, who then no longer needs to be told of it."""
    if (page := hass.data.get(PAGE)) is None:
        why = (await _async_texts(hass, "exceptions"))["not_running.message"]
        card = {"type": "markdown", "content": why}
        connection.send_result(msg["id"], {"page": {"views": [{"cards": [card]}]}})
        return
    # Only an administrator can add it.
    if connection.user.is_admin:
        ir.async_delete_issue(hass, DOMAIN, ADD_PAGE)
    connection.send_result(
        msg["id"],
        {
            "page": await page.async_load(connection.user.is_admin),
            "changes": page.changes,
        },
    )


async def async_offer(hass: HomeAssistant, entry: ConfigEntry) -> CamerasPage:
    """Offer the page among the dashboards that Home Assistant can add."""
    texts = await _async_texts(hass)
    addresses = []
    for script, description in SCRIPTS.items():
        content = await hass.async_add_executor_job((HERE / script).read_bytes)
        # Another address for another script: browsers keep the one they have.
        about = {
            "title": texts["cameras"],
            "description": texts[description],
            "v": sha256(content).hexdigest()[:8],
        }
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


def _once_known(entity: str, card: dict[str, Any]) -> dict[str, Any]:
    """Show a card of an entity only while that entity has something to show."""
    return {
        "type": "conditional",
        "conditions": [
            {
                "condition": "state",
                "entity": entity,
                "state_not": [STATE_UNKNOWN, STATE_UNAVAILABLE],
            }
        ],
        "card": card | {"entity": entity, "grid_options": {"columns": 12}},
    }


def _button(name: str, icon: str, action: dict[str, str]) -> dict[str, Any]:
    return {
        "type": "button",
        "name": name,
        "icon": icon,
        "tap_action": action,
        "grid_options": {"columns": 12, "rows": 2},
    }


async def _async_texts(hass: HomeAssistant, category: str = "common") -> dict[str, str]:
    texts = await async_get_translations(hass, hass.config.language, category, {DOMAIN})
    place = f"component.{DOMAIN}.{category}."
    return {key.removeprefix(place): text for key, text in texts.items()}
