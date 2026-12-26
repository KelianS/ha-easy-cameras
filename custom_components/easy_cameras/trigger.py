"""Start an automation when a camera sees a person, in everyday words."""

from typing import override

from homeassistant.const import STATE_ON
from homeassistant.core import HomeAssistant
from homeassistant.helpers.automation import DomainSpec
from homeassistant.helpers.trigger import (
    EntityTargetStateTriggerBase,
    Trigger,
    TriggerConfig,
)

from . import frigate
from .const import LOGGER


class PersonSeen(EntityTargetStateTriggerBase):
    """Fires when Frigate starts seeing a person on a camera the user picked."""

    _domain_specs = {"binary_sensor": DomainSpec()}
    _to_states = {STATE_ON}

    def __init__(self, hass: HomeAssistant, config: TriggerConfig) -> None:
        """Keep the pictures already said to wait for nobody."""
        super().__init__(hass, config)
        self._waits_for_nobody: set[str] = set()

    @override
    def entity_filter(self, entities: set[str]) -> set[str]:
        """Follow what Frigate says of each camera picked, not its picture."""
        sensors = set()
        for picture in entities:
            try:
                sensors.add(frigate.person_sensor(self._hass, picture))
            except LookupError:
                # Home Assistant asks again each time anything is added or renamed.
                if picture not in self._waits_for_nobody:
                    self._waits_for_nobody.add(picture)
                    LOGGER.warning(
                        "Frigate looks for no person on %s: "
                        "an automation that waits for one there never starts",
                        picture,
                    )
        return sensors - {None}


async def async_get_triggers(hass: HomeAssistant) -> dict[str, type[Trigger]]:
    """Return what the automation editor offers."""
    return {"person_seen": PersonSeen}
