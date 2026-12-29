"""Add a camera to Home Assistant by setting up the integrations it needs."""

import asyncio
from contextlib import suppress
from dataclasses import dataclass

from homeassistant.config_entries import (
    SIGNAL_CONFIG_ENTRY_CHANGED,
    ConfigEntry,
    ConfigEntryChange,
    ConfigSubentry,
)
from homeassistant.const import Platform
from homeassistant.core import HomeAssistant, ServiceCall, callback
from homeassistant.exceptions import ServiceValidationError
from homeassistant.helpers import config_validation as cv
from homeassistant.helpers.dispatcher import async_dispatcher_connect
from homeassistant.helpers.issue_registry import async_delete_issue
from homeassistant.helpers.service import async_register_admin_service
from homeassistant.helpers.typing import ConfigType

from . import page
from .cameras import async_completed, async_remove, async_send_to_frigate
from .const import CONF_STREAMS, DOMAIN, CannotAdd

CONFIG_SCHEMA = cv.config_entry_only_config_schema(DOMAIN)
PLATFORMS = [Platform.BINARY_SENSOR, Platform.SENSOR, Platform.SWITCH]

# How long a camera that did not answer is left alone.
ASK_AGAIN_SECONDS = 60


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
        await async_send_to_frigate(hass, entries[0])

    async_register_admin_service(hass, DOMAIN, "send_to_frigate", send_to_frigate)
    return True


async def async_migrate_entry(
    hass: HomeAssistant, entry: EasyCamerasConfigEntry
) -> bool:
    """Tell who had the page in the menu by itself how to add it."""
    if entry.minor_version < 2:
        page.async_tell(hass)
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

    entry.async_on_unload(
        async_dispatcher_connect(hass, SIGNAL_CONFIG_ENTRY_CHANGED, other_changed)
    )
    entry.async_on_unload(entry.add_update_listener(_async_updated))
    await hass.config_entries.async_forward_entry_setups(entry, PLATFORMS)
    # The page is made of these.
    running.page.async_refresh()
    # Once the rest is there, and without it waiting for a camera that is off.
    entry.async_create_background_task(
        hass, _async_complete(hass, entry), "Complete the cameras"
    )
    return True


async def _async_complete(hass: HomeAssistant, entry: EasyCamerasConfigEntry) -> None:
    """Ask the cameras an earlier version added what it did not keep of them."""
    while missing := [
        camera
        for camera in entry.subentries.values()
        if CONF_STREAMS not in camera.data
    ]:
        for camera in missing:
            with suppress(CannotAdd):
                hass.config_entries.async_update_subentry(
                    entry, camera, data=await async_completed(hass, camera.data)
                )
        await asyncio.sleep(ASK_AGAIN_SECONDS)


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
    """Take back the page, and the notices that only Easy Cameras would have."""
    page.async_withdraw(hass)
    async_delete_issue(hass, DOMAIN, page.ADD_PAGE)
    for camera in entry.subentries:
        async_delete_issue(hass, DOMAIN, f"restart_frigate_{camera}")


async def _async_updated(hass: HomeAssistant, entry: EasyCamerasConfigEntry) -> None:
    """Follow the user, who added, changed or removed a camera."""
    known = entry.runtime_data.cameras
    for camera in [known[key] for key in known.keys() - entry.subentries.keys()]:
        await async_remove(hass, camera)
    await hass.config_entries.async_reload(entry.entry_id)
