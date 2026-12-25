"""What Easy Cameras knows of a camera, and how it leaves."""

from collections.abc import Mapping
from contextlib import suppress
from typing import Any

from homeassistant.config_entries import (
    ConfigEntry,
    ConfigEntryState,
    ConfigSubentry,
    UnknownEntry,
)
from homeassistant.const import STATE_UNAVAILABLE
from homeassistant.core import HomeAssistant
from homeassistant.exceptions import HomeAssistantError, ServiceValidationError
from homeassistant.helpers import device_registry as dr
from homeassistant.helpers import entity_registry as er
from homeassistant.helpers.issue_registry import IssueSeverity, async_create_issue
from homeassistant.helpers.typing import Undefined

from . import frigate, onvif
from .const import (
    CONF_FRIGATE,
    CONF_FRIGATE_IS_OURS,
    CONF_ONVIF,
    CONF_ONVIF_IS_OURS,
    DOMAIN,
    CannotAdd,
)


def address(hass: HomeAssistant, data: Mapping[str, Any]) -> tuple[str, int] | None:
    """Return where the camera answers."""
    if entry := hass.config_entries.async_get_entry(data[CONF_ONVIF]):
        return entry.data["host"], entry.data["port"]
    return None


def best_picture(hass: HomeAssistant, data: Mapping[str, Any]) -> str | None:
    """Return the entity to show: Frigate's when it works, it spares the camera."""
    if (camera := data[CONF_FRIGATE]) and (entry := frigate.connected(hass)):
        entity = frigate.camera_entity(hass, entry, camera)
        state = hass.states.get(entity) if entity else None
        if state and state.state != STATE_UNAVAILABLE:
            return entity
    return onvif.camera_entity(hass, data[CONF_ONVIF])


def label(
    hass: HomeAssistant,
    data: Mapping[str, Any],
    name: str,
    area: str | Undefined | None = Undefined,
) -> None:
    """Give our devices the user's name and room, and keep a single picture."""
    devices, entities = dr.async_get(hass), er.async_get(hass)
    ours = []
    if data[CONF_ONVIF_IS_OURS]:
        ours += [
            device.id
            for device in dr.async_entries_for_config_entry(devices, data[CONF_ONVIF])
        ]
        if entity := onvif.camera_entity(hass, data[CONF_ONVIF]):
            entities.async_update_entity(
                entity,
                name=name,
                hidden_by=er.RegistryEntryHider.INTEGRATION
                if data[CONF_FRIGATE]
                else None,
            )
    if data[CONF_FRIGATE_IS_OURS] and (entry := frigate.connected(hass)):
        ours.append(frigate.device_id(hass, entry, data[CONF_FRIGATE]))
    for device in filter(None, ours):
        devices.async_update_device(device, name_by_user=name, area_id=area)


async def async_remove(hass: HomeAssistant, camera: ConfigSubentry) -> None:
    """Remove what we added for a camera, and nothing else."""
    if camera.data[CONF_FRIGATE_IS_OURS] and (entry := frigate.connected(hass)):
        try:
            await frigate.async_remove(hass, entry, camera.data[CONF_FRIGATE])
        except CannotAdd:
            async_create_issue(
                hass,
                DOMAIN,
                f"still_in_frigate_{camera.subentry_id}",
                is_fixable=False,
                is_persistent=True,
                severity=IssueSeverity.WARNING,
                translation_key="still_in_frigate",
                translation_placeholders={
                    "name": camera.title,
                    "camera": camera.data[CONF_FRIGATE],
                },
            )
    if camera.data[CONF_ONVIF_IS_OURS]:
        await async_remove_entry(hass, camera.data[CONF_ONVIF])


async def async_remove_entry(hass: HomeAssistant, entry_id: str) -> None:
    """Remove a camera from Home Assistant, unless the user already did."""
    with suppress(UnknownEntry):
        await hass.config_entries.async_remove(entry_id)


async def async_send_to_frigate(hass: HomeAssistant, entry: ConfigEntry) -> None:
    """Give Frigate the cameras it does not have yet."""
    if (server := frigate.connected(hass)) is None:
        raise ServiceValidationError(
            translation_domain=DOMAIN, translation_key="no_frigate"
        )
    for camera in list(entry.subentries.values()):
        if camera.data[CONF_FRIGATE]:
            continue
        try:
            source = hass.config_entries.async_get_entry(camera.data[CONF_ONVIF])
            if source is None or source.state is not ConfigEntryState.LOADED:
                raise CannotAdd("cannot_connect")
            name, is_ours = await frigate.async_add(
                hass, server, camera.title, await onvif.async_streams(source)
            )
        except CannotAdd as err:
            raise HomeAssistantError(
                translation_domain=DOMAIN,
                translation_key=f"not_sent_{err.reason}",
                translation_placeholders={"name": camera.title},
            ) from err
        data = camera.data | {CONF_FRIGATE: name, CONF_FRIGATE_IS_OURS: is_ours}
        hass.config_entries.async_update_subentry(entry, camera, data=data)
        label(hass, data, camera.title)
