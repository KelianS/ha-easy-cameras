"""The Cameras page, made of Home Assistant's own cards."""

from typing import Any, override

from homeassistant.components.frontend import (
    async_register_built_in_panel,
    async_remove_panel,
)
from homeassistant.components.lovelace import LOVELACE_DATA
from homeassistant.components.lovelace.dashboard import LovelaceConfig
from homeassistant.config_entries import ConfigEntry, ConfigSubentry
from homeassistant.const import STATE_ON, STATE_UNAVAILABLE, STATE_UNKNOWN
from homeassistant.core import HomeAssistant, callback
from homeassistant.helpers import entity_registry as er
from homeassistant.helpers.json import cached_json_fragment, json_fragment
from homeassistant.helpers.translation import async_get_translations

from . import frigate, onvif
from .cameras import best_picture
from .const import CONF_FRIGATE, CONF_ONVIF, DOMAIN

PATH = "easy-cameras"

# Frigate's own guides: nothing to keep up to date here.
FRIGATE_GUIDES = {
    "install": "https://docs.frigate.video/frigate/installation",
    "connect": "https://docs.frigate.video/integrations/home-assistant",
}


# The arrows under a picture, in the words of the ONVIF integration's action.
TURNS = (("pan", "LEFT"), ("tilt", "UP"), ("tilt", "DOWN"), ("pan", "RIGHT"))


class CamerasPage(LovelaceConfig):
    """Made again from the cameras each time it opens, never stored."""

    mode = "yaml"

    def __init__(self, hass: HomeAssistant, entry: ConfigEntry, title: str) -> None:
        """Keep what the page is made from."""
        super().__init__(hass, PATH, {"title": title})
        self._entry = entry
        self._title = title
        self._unwatched: set[str] = set()

    @override
    async def async_get_info(self) -> dict[str, Any]:
        return {"mode": self.mode, "views": 1}

    @override
    async def async_load(self, force: bool) -> dict[str, Any]:
        texts = await _async_texts(self.hass)
        cameras = list(self._entry.subentries.values())
        sections = [self._cards(camera, texts) for camera in cameras]
        if frigate.connected(self.hass) is None:
            sections.append(
                [
                    {
                        "type": "markdown",
                        "content": texts["frigate"].format(**FRIGATE_GUIDES),
                    }
                ]
            )
        elif not all(camera.data[CONF_FRIGATE] for camera in cameras):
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
        return {
            "title": self._title,
            "views": [
                {
                    "title": self._title,
                    "type": "sections",
                    "max_columns": 3,
                    "sections": [
                        {"type": "grid", "cards": cards} for cards in sections if cards
                    ],
                }
            ],
        }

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
                    {"action": "navigate", "navigation_path": clips},
                )
            )
        return kept

    @override
    async def async_json(self, force: bool) -> json_fragment:
        return cached_json_fragment(await self.async_load(force))

    @callback
    def async_watched(self, camera: ConfigSubentry, watched: bool) -> None:
        """Learn whether Frigate looks at a camera: its picture there stops if not."""
        if watched == (camera.subentry_id in self._unwatched):
            self._unwatched ^= {camera.subentry_id}
            self.async_refresh()

    @callback
    def async_refresh(self) -> None:
        """Show the change on the pages already open."""
        self._config_updated()


async def async_show(hass: HomeAssistant, entry: ConfigEntry) -> CamerasPage:
    """Put the page in the menu."""
    title = (await _async_texts(hass))["cameras"]
    page = CamerasPage(hass, entry, title)
    hass.data[LOVELACE_DATA].dashboards[PATH] = page
    async_register_built_in_panel(
        hass,
        "lovelace",
        title,
        "mdi:cctv",
        frontend_url_path=PATH,
        config={"mode": page.mode},
        update=True,
    )
    page.async_refresh()
    return page


@callback
def async_hide(hass: HomeAssistant) -> None:
    """Take the page out of the menu."""
    hass.data[LOVELACE_DATA].dashboards.pop(PATH, None)
    async_remove_panel(hass, PATH, warn_if_unknown=False)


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


async def _async_texts(hass: HomeAssistant) -> dict[str, str]:
    texts = await async_get_translations(hass, hass.config.language, "common", {DOMAIN})
    return {key.rpartition(".")[2]: text for key, text in texts.items()}
