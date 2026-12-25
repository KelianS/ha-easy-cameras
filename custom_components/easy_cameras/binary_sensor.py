"""Whether each camera answers: Home Assistant does not notice one that is off."""

from datetime import timedelta

from homeassistant.components.binary_sensor import (
    BinarySensorDeviceClass,
    BinarySensorEntity,
)
from homeassistant.config_entries import ConfigEntry, ConfigSubentry
from homeassistant.core import HomeAssistant
from homeassistant.helpers import device_registry as dr
from homeassistant.helpers.device_registry import DeviceInfo
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback

from .cameras import address
from .const import CONF_ONVIF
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
            [Answers(hass, camera)],
            update_before_add=True,
            config_subentry_id=camera.subentry_id,
        )


class Answers(BinarySensorEntity):
    """On while the camera answers on the network."""

    _attr_device_class = BinarySensorDeviceClass.CONNECTIVITY
    _attr_has_entity_name = True

    def __init__(self, hass: HomeAssistant, camera: ConfigSubentry) -> None:
        """Join the device the ONVIF integration made for the camera."""
        self._camera = camera
        self._attr_unique_id = camera.subentry_id
        devices = dr.async_entries_for_config_entry(
            dr.async_get(hass), camera.data[CONF_ONVIF]
        )
        if devices:
            self._attr_device_info = DeviceInfo(identifiers=devices[0].identifiers)
        else:
            self._attr_name = camera.title

    async def async_update(self) -> None:
        """Knock at the camera's door."""
        where = address(self.hass, self._camera.data)
        self._attr_is_on = where is not None and await async_is_open(*where)
