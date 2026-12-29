"""Whether Frigate records each camera: what Frigate answers, not what we asked."""

from collections.abc import Awaitable, Callable
from datetime import timedelta
from typing import Any

from homeassistant.components.switch import SwitchEntity
from homeassistant.config_entries import ConfigEntry, ConfigSubentry
from homeassistant.core import HomeAssistant
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers import issue_registry as ir
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback

from . import frigate
from .const import CONF_FRIGATE, CONF_LOOKS_FOR, DOMAIN, CannotAdd

SCAN_INTERVAL = timedelta(seconds=30)

# Frigate's clock gives its start to the second, and a restart takes longer.
RESTART_SECONDS = 5


async def async_setup_entry(
    hass: HomeAssistant,
    entry: ConfigEntry,
    async_add_entities: AddConfigEntryEntitiesCallback,
) -> None:
    """Offer it for every camera Frigate has."""
    for camera in entry.subentries.values():
        if camera.data[CONF_FRIGATE]:
            async_add_entities(
                [Recording(entry, camera)],
                update_before_add=True,
                config_subentry_id=camera.subentry_id,
            )


class Recording(SwitchEntity):
    """On while Frigate looks at the camera and records it."""

    _attr_has_entity_name = True
    _attr_translation_key = "recording"

    def __init__(self, entry: ConfigEntry, camera: ConfigSubentry) -> None:
        """Keep the camera, whose name tells the switches apart, and its page."""
        self._camera = camera
        self._page = entry.runtime_data.page
        self._restart = f"restart_frigate_{camera.subentry_id}"
        self._attr_unique_id = camera.subentry_id
        self._attr_translation_placeholders = {"name": camera.title}

    async def async_added_to_hass(self) -> None:
        """Ask Frigate again as soon as it is there."""
        self.async_on_remove(
            frigate.async_when_started(
                self.hass, lambda: self.async_schedule_update_ha_state(True)
            )
        )

    async def async_turn_on(self, **kwargs: Any) -> None:
        """Record what the user chose, and say when Frigate must restart for all of it."""
        # Said before the rest: what was written stays, even if the rest fails.
        if started := await self._async_ask(
            frigate.async_keep, is_admin=await self._async_by_an_administrator()
        ):
            ir.async_create_issue(
                self.hass,
                DOMAIN,
                self._restart,
                data={"started": started},
                is_fixable=False,
                is_persistent=True,
                severity=ir.IssueSeverity.WARNING,
                translation_key="restart_frigate",
                translation_placeholders={"name": self._camera.title},
            )
        await self._async_ask(frigate.async_record, on=True)

    async def _async_by_an_administrator(self) -> bool:
        """Whether who pressed may change Frigate's settings: an automation may."""
        if self._context is None or self._context.user_id is None:
            return True
        user = await self.hass.auth.async_get_user(self._context.user_id)
        return user is not None and user.is_admin

    async def async_turn_off(self, **kwargs: Any) -> None:
        """Stop Frigate from looking at the camera: nothing of it is kept."""
        await self._async_ask(frigate.async_record, on=False)

    async def async_update(self) -> None:
        """Ask Frigate, where the user may have changed it, and which may restart."""
        try:
            server = frigate.running(self.hass)
            watch = await frigate.async_watches(
                self.hass, server, self._camera.data[CONF_FRIGATE]
            )
            self._attr_is_on = watch.records
            self._attr_extra_state_attributes = {CONF_LOOKS_FOR: watch.looks_for}
            issue = ir.async_get(self.hass).async_get_issue(DOMAIN, self._restart)
            if issue and (
                await frigate.async_started(self.hass, server) - issue.data["started"]
                > RESTART_SECONDS
            ):
                ir.async_delete_issue(self.hass, DOMAIN, self._restart)
        except CannotAdd:
            self._attr_available = False
            return
        if not self._attr_available:
            # Frigate is back, and so is its picture.
            self._page.async_refresh()
        self._attr_available = True
        self._page.async_watched(self._camera, watch.looks)

    async def _async_ask[T](self, ask: Callable[..., Awaitable[T]], **how: bool) -> T:
        try:
            return await ask(
                self.hass,
                frigate.running(self.hass),
                self._camera.data[CONF_FRIGATE],
                **how,
            )
        except CannotAdd as err:
            # A page leaves its switch where it was pressed until the state changes.
            self._attr_is_on = None
            self.async_write_ha_state()
            self.async_schedule_update_ha_state(force_refresh=True)
            raise HomeAssistantError(
                translation_domain=DOMAIN,
                translation_key=frigate.told(err.reason, "recording_not_changed"),
                translation_placeholders={"name": self._camera.title},
            ) from err
