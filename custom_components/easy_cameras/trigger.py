"""Start an automation when a camera sees a person, in everyday words."""

from typing import override

from homeassistant.const import STATE_ON
from homeassistant.core import HomeAssistant
from homeassistant.helpers.automation import DomainSpec
from homeassistant.helpers.trigger import EntityTargetStateTriggerBase, Trigger

from . import frigate


class PersonSeen(EntityTargetStateTriggerBase):
    """Fires when Frigate starts seeing a person on a camera the user picked."""

    _domain_specs = {"binary_sensor": DomainSpec()}
    _to_states = {STATE_ON}

    @override
    def entity_filter(self, entities: set[str]) -> set[str]:
        """Follow what Frigate says of each camera picked, not its picture."""
        return {
            sensor
            for picture in entities
            if (sensor := frigate.person_sensor(self._hass, picture))
        }


async def async_get_triggers(hass: HomeAssistant) -> dict[str, type[Trigger]]:
    """Return what the automation editor offers."""
    return {"person_seen": PersonSeen}
