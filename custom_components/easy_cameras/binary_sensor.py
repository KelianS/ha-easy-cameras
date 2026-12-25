"""Whether each camera answers: Home Assistant does not notice one that is off."""

from datetime import timedelta

from homeassistant.components.binary_sensor import (
    BinarySensorDeviceClass,
    BinarySensorEntity,
)
from homeassistant.config_entries import ConfigEntry, ConfigSubentry
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback

from .cameras import address
from .discovery import async_is_open

SCAN_INTERVAL = timedelta(seconds=30)


async def async_setup_entry(
    hass: HomeAssistant,
    entry: ConfigEntry,
    async_add_entities: AddConfigEntryEntitiesCallback,
) -> None:
    """Watch every camera."""
    for camera in entry.subentries.values():
        async_add_entities(
            [Answers(camera)],
            update_before_add=True,
            config_subentry_id=camera.subentry_id,
        )


class Answers(BinarySensorEntity):
    """On while the camera answers on the network."""

    _attr_device_class = BinarySensorDeviceClass.CONNECTIVITY
    _attr_has_entity_name = True

    def __init__(self, camera: ConfigSubentry) -> None:
        """Carry the camera's name: Home Assistant keeps a device to one integration."""
        self._camera = camera
        self._attr_unique_id = camera.subentry_id
        self._attr_name = camera.title

    async def async_update(self) -> None:
        """Knock at the camera's door."""
        where = address(self.hass, self._camera.data)
        self._attr_is_on = where is not None and await async_is_open(*where)
