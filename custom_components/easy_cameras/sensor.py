"""When each camera last saw a person, and that the Cameras page changed."""

from datetime import timedelta

from homeassistant.components.sensor import SensorDeviceClass, SensorEntity
from homeassistant.config_entries import ConfigEntry, ConfigSubentry
from homeassistant.const import EntityCategory
from homeassistant.core import HomeAssistant, callback
from homeassistant.helpers.dispatcher import async_dispatcher_connect
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback
from homeassistant.helpers.event import async_track_state_change_event

from . import frigate, page
from .const import CONF_FRIGATE, CannotAdd

SCAN_INTERVAL = timedelta(seconds=30)


async def async_setup_entry(
    hass: HomeAssistant,
    entry: ConfigEntry,
    async_add_entities: AddConfigEntryEntitiesCallback,
) -> None:
    """Watch the page, and every camera Frigate has."""
    async_add_entities([PageChanges(entry)])
    for camera in entry.subentries.values():
        if camera.data[CONF_FRIGATE]:
            async_add_entities(
                [LastPerson(camera)],
                update_before_add=True,
                config_subentry_id=camera.subentry_id,
            )


class PageChanges(SensorEntity):
    """What the Cameras pages already open watch, to show the new cards."""

    _attr_entity_category = EntityCategory.DIAGNOSTIC
    _attr_entity_registry_visible_default = False
    _attr_has_entity_name = True
    _attr_native_value = 0
    _attr_should_poll = False
    _attr_translation_key = "page_changes"

    def __init__(self, entry: ConfigEntry) -> None:
        """Be the only one of Easy Cameras itself."""
        self._attr_unique_id = entry.entry_id

    async def async_added_to_hass(self) -> None:
        """Count the changes."""

        @callback
        def count() -> None:
            self._attr_native_value += 1
            self.async_write_ha_state()

        self.async_on_remove(async_dispatcher_connect(self.hass, page.CHANGED, count))


class LastPerson(SensorEntity):
    """When a camera last saw a person: by Frigate's clock, not by its photo's."""

    _attr_device_class = SensorDeviceClass.TIMESTAMP
    _attr_has_entity_name = True
    _attr_translation_key = "last_person"

    def __init__(self, camera: ConfigSubentry) -> None:
        """Keep the camera, whose name tells the sensors apart."""
        self._camera = camera
        self._attr_unique_id = camera.subentry_id
        self._attr_translation_placeholders = {"name": camera.title}

    async def async_added_to_hass(self) -> None:
        """Ask Frigate again as soon as there is news."""

        @callback
        def ask_again(*_: object) -> None:
            self.async_schedule_update_ha_state(True)

        self.async_on_remove(frigate.async_when_started(self.hass, ask_again))
        # Frigate's integration receives its photo of that person again and again.
        if (server := frigate.connected(self.hass)) and (
            photo := frigate.person_entity(
                self.hass, server, self._camera.data[CONF_FRIGATE]
            )
        ):
            self.async_on_remove(
                async_track_state_change_event(self.hass, photo, ask_again)
            )

    async def async_update(self) -> None:
        """Ask Frigate."""
        try:
            self._attr_native_value = await frigate.async_last_person(
                self.hass, frigate.running(self.hass), self._camera.data[CONF_FRIGATE]
            )
        except CannotAdd:
            self._attr_available = False
            return
        self._attr_available = True
