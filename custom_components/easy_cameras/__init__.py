"""Add a camera to Home Assistant by setting up the integrations it needs."""

from contextlib import suppress
from dataclasses import dataclass
from datetime import datetime, timedelta

from homeassistant.config_entries import (
    SIGNAL_CONFIG_ENTRY_CHANGED,
    ConfigEntry,
    ConfigEntryChange,
    ConfigEntryState,
    ConfigSubentry,
)
from homeassistant.const import Platform
from homeassistant.core import HomeAssistant, ServiceCall, callback
from homeassistant.exceptions import ServiceValidationError
from homeassistant.helpers import config_validation as cv
from homeassistant.helpers.dispatcher import async_dispatcher_connect
from homeassistant.helpers.event import async_track_time_interval
from homeassistant.helpers.issue_registry import (
    IssueSeverity,
    async_create_issue,
    async_delete_issue,
)
from homeassistant.helpers.service import async_register_admin_service
from homeassistant.helpers.typing import ConfigType
import probatio

from . import page, turning
from .cameras import (
    async_leave,
    async_remove,
    async_send_to_frigate,
    async_take_back,
    name_once,
    show_again,
    undescribed,
)
from .const import CONF_LEFT, CONF_LOOKS_FOR, DOMAIN, CannotAdd

CONFIG_SCHEMA = cv.config_entry_only_config_schema(DOMAIN)
PLATFORMS = [Platform.BINARY_SENSOR, Platform.SENSOR, Platform.SWITCH]

# The notice that is there while a camera did not say what it shows.
ASK_CAMERAS = "ask_cameras"

# How often Frigate is asked to give back a camera it was not to keep.
TAKES_BACK = timedelta(seconds=30)


@dataclass
class Running:
    """What a running Easy Cameras remembers."""

    page: page.CamerasPage
    cameras: dict[str, ConfigSubentry]


type EasyCamerasConfigEntry = ConfigEntry[Running]


async def async_setup(hass: HomeAssistant, config: ConfigType) -> bool:
    """Serve the page, and offer the action behind its Frigate button."""
    await page.async_setup(hass)

    async def send_to_frigate(call: ServiceCall) -> None:
        entries = hass.config_entries.async_loaded_entries(DOMAIN)
        if not entries:
            raise ServiceValidationError(
                translation_domain=DOMAIN, translation_key="not_running"
            )
        looks_for = call.data[CONF_LOOKS_FOR]
        _, failed = await async_send_to_frigate(hass, entries[0], looks_for)
        if failed:
            raise failed[0]

    async_register_admin_service(
        hass,
        DOMAIN,
        "send_to_frigate",
        send_to_frigate,
        probatio.Schema(
            {
                probatio.Optional(CONF_LOOKS_FOR, default=[]): probatio.All(
                    cv.ensure_list, [cv.string]
                )
            }
        ),
    )
    return True


async def async_migrate_entry(
    hass: HomeAssistant, entry: EasyCamerasConfigEntry
) -> bool:
    """Tell who had the page in the menu by itself how to add it, and name once."""
    if entry.minor_version < 2:
        page.async_tell(hass)
        name_once(hass, entry)
        hass.config_entries.async_update_entry(entry, minor_version=2)
    return True


async def async_setup_entry(hass: HomeAssistant, entry: EasyCamerasConfigEntry) -> bool:
    """Set up Easy Cameras."""
    running = Running(await page.async_offer(hass, entry), dict(entry.subentries))
    entry.runtime_data = running

    @callback
    def other_changed(change: ConfigEntryChange, other: ConfigEntry) -> None:
        # Frigate or a camera came or went: the page is no longer true.
        if other is not entry:
            running.page.async_refresh()
        if (
            change is not ConfigEntryChange.REMOVED
            and other.state is ConfigEntryState.LOADED
            and other.domain in turning.FOLLOWED
        ):
            hass.async_create_task(turning.async_complete(hass, entry))

    entry.async_on_unload(
        async_dispatcher_connect(hass, SIGNAL_CONFIG_ENTRY_CHANGED, other_changed)
    )
    entry.async_on_unload(entry.add_update_listener(_async_updated))
    await hass.config_entries.async_forward_entry_setups(entry, PLATFORMS)
    # The page is made of these.
    running.page.async_refresh()
    _tell_what_is_missing(hass, entry)
    _take_back(hass, entry)
    hass.async_create_task(turning.async_complete(hass, entry))
    return True


@callback
def _take_back(hass: HomeAssistant, entry: EasyCamerasConfigEntry) -> None:
    """Tell what Frigate may record though it was not to, until it is out of it."""
    for camera, about in (left := entry.data.get(CONF_LEFT, {})).items():
        async_create_issue(
            hass,
            DOMAIN,
            f"left_in_frigate_{camera}",
            is_fixable=False,
            severity=IssueSeverity.WARNING,
            translation_key="left_in_frigate",
            translation_placeholders={"name": about["name"], "camera": camera},
        )

    async def take_back(_: datetime) -> None:
        with suppress(CannotAdd):
            await async_take_back(hass, entry)

    if left:
        entry.async_on_unload(async_track_time_interval(hass, take_back, TAKES_BACK))


@callback
def _tell_what_is_missing(hass: HomeAssistant, entry: EasyCamerasConfigEntry) -> None:
    """Offer to ask the cameras that did not say what they show: never by ourselves."""
    if missing := undescribed(entry):
        async_create_issue(
            hass,
            DOMAIN,
            ASK_CAMERAS,
            is_fixable=True,
            severity=IssueSeverity.WARNING,
            translation_key=ASK_CAMERAS,
            translation_placeholders={
                "names": ", ".join(camera.title for camera in missing)
            },
        )
    else:
        async_delete_issue(hass, DOMAIN, ASK_CAMERAS)


async def async_unload_entry(
    hass: HomeAssistant, entry: EasyCamerasConfigEntry
) -> bool:
    """Unload Easy Cameras. The cameras stay: they work without it."""
    if entry.disabled_by:
        page.async_withdraw(hass)
    return await hass.config_entries.async_unload_platforms(entry, PLATFORMS)


async def async_remove_entry(
    hass: HomeAssistant, entry: EasyCamerasConfigEntry
) -> None:
    """Take back the page, our notices, and what we hid."""
    page.async_withdraw(hass)
    show_again(hass, entry)
    async_delete_issue(hass, DOMAIN, page.ADD_PAGE)
    async_delete_issue(hass, DOMAIN, ASK_CAMERAS)
    for camera in entry.subentries:
        async_delete_issue(hass, DOMAIN, f"restart_frigate_{camera}")
        async_delete_issue(hass, DOMAIN, f"no_arrows_{camera}")
    await async_leave(hass, entry)


async def _async_updated(hass: HomeAssistant, entry: EasyCamerasConfigEntry) -> None:
    """Follow the user, who added, changed or removed a camera."""
    known = entry.runtime_data.cameras
    # Before anything else: one may change, then leave, while the last leaves.
    entry.runtime_data.cameras = dict(entry.subentries)
    for camera in [known[key] for key in known.keys() - entry.subentries.keys()]:
        await async_remove(hass, camera)
    await hass.config_entries.async_reload(entry.entry_id)
