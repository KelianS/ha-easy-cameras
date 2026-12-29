"""Start an automation when a camera sees something, in everyday words."""

from itertools import product
from typing import override

from homeassistant.const import CONF_OPTIONS
from homeassistant.core import HomeAssistant, State
from homeassistant.helpers import config_validation as cv
from homeassistant.helpers.automation import DomainSpec
from homeassistant.helpers.trigger import (
    ENTITY_STATE_TRIGGER_SCHEMA_WITH_BEHAVIOR,
    EntityTriggerBase,
    Trigger,
    TriggerConfig,
)
import probatio

from . import frigate
from .const import LOGGER

CONF_KINDS = "kinds"

# How Frigate calls all it sees, whatever it is.
ANYTHING = "all"


class SomethingSeen(EntityTriggerBase):
    """Fires when Frigate sees one thing more on a camera the user picked.

    Not when it starts to see some: a car that stays parked would hide the next one.
    """

    _domain_specs = {"sensor": DomainSpec()}
    _schema = ENTITY_STATE_TRIGGER_SCHEMA_WITH_BEHAVIOR.extend(
        {
            probatio.Required(CONF_OPTIONS, default={}): {
                probatio.Optional(CONF_KINDS, default=[]): probatio.All(
                    probatio.EnsureList(), [cv.string]
                )
            }
        }
    )

    def __init__(self, hass: HomeAssistant, config: TriggerConfig) -> None:
        """Keep the pictures already said to wait for nothing."""
        super().__init__(hass, config)
        self._kinds = self._options[CONF_KINDS] or [ANYTHING]
        self._never_seen: set[tuple[str, str]] = set()

    @override
    def is_valid_transition(self, from_state: State, to_state: State) -> bool:
        return int(from_state.state) < int(to_state.state)

    @override
    def entity_filter(self, entities: set[str]) -> set[str]:
        """Follow what Frigate counts on each camera picked, not its picture."""
        counters = set()
        for picture, kind in product(entities, self._kinds):
            try:
                counters.add(frigate.counter(self._hass, picture, kind))
            except LookupError:
                # Home Assistant asks again each time anything is added or renamed.
                if (picture, kind) not in self._never_seen:
                    self._never_seen.add((picture, kind))
                    LOGGER.warning(
                        "Frigate does not look for %s on %s: "
                        "an automation that waits for one there never starts",
                        kind,
                        picture,
                    )
        return counters - {None}


async def async_get_triggers(hass: HomeAssistant) -> dict[str, type[Trigger]]:
    """Return what the automation editor offers."""
    return {"something_seen": SomethingSeen}
