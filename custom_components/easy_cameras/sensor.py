"""When each camera last saw a person: by Frigate's clock, not by its photo's."""

from datetime import timedelta

from homeassistant.components.sensor import SensorDeviceClass, SensorEntity
from homeassistant.config_entries import ConfigEntry, ConfigSubentry
from homeassistant.core import HomeAssistant, callback
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback
from homeassistant.helpers.event import async_track_state_change_event

from . import frigate
from .const import CONF_FRIGATE, CannotAdd

SCAN_INTERVAL = timedelta(seconds=30)


async def async_setup_entry(
    hass: HomeAssistant,
    entry: ConfigEntry,
    async_add_entities: AddConfigEntryEntitiesCallback,
) -> None:
    """Offer it for every camera Frigate has."""
    for camera in entry.subentries.values():
        if camera.data[CONF_FRIGATE]:
            async_add_entities(
                [LastPerson(entry, camera)],
                update_before_add=True,
                config_subentry_id=camera.subentry_id,
            )


class LastPerson(SensorEntity):
    """The time Frigate gives to the last person it saw on the camera."""

    _attr_device_class = SensorDeviceClass.TIMESTAMP
    _attr_has_entity_name = True
    _attr_translation_key = "last_person"

    def __init__(self, entry: ConfigEntry, camera: ConfigSubentry) -> None:
        """Keep the camera, whose name tells the sensors apart, and its page."""
        self._camera = camera
        self._page = entry.runtime_data.page
        self._attr_unique_id = camera.subentry_id
        self._attr_translation_placeholders = {"name": camera.title}

    async def async_added_to_hass(self) -> None:
        """Come on the page, and ask Frigate again as soon as there is news."""
        self._page.async_refresh()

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
