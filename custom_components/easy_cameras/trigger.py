"""Start an automation when a camera sees something, in everyday words."""

from collections import Counter
from collections.abc import Mapping
from datetime import datetime
from itertools import product
from typing import override

from homeassistant.const import ATTR_ENTITY_ID, CONF_FOR, CONF_OPTIONS
from homeassistant.core import CALLBACK_TYPE, HomeAssistant, State, callback
from homeassistant.helpers import config_validation as cv
from homeassistant.helpers.automation import DomainSpec
from homeassistant.helpers.event import async_call_later
from homeassistant.helpers.target import (
    TargetStateChangedData,
    async_track_target_selector_state_change_event,
)
from homeassistant.helpers.trigger import (
    ATTR_BEHAVIOR,
    BEHAVIOR_ALL,
    BEHAVIOR_EACH,
    BEHAVIOR_FIRST,
    ENTITY_STATE_TRIGGER_SCHEMA_WITH_BEHAVIOR,
    EntityTriggerBase,
    Trigger,
    TriggerActionRunner,
    TriggerConfig,
    TriggerNotTriggeredReporter,
)
import probatio

from . import frigate
from .const import LOGGER

CONF_KINDS = "kinds"

# How Frigate calls all it sees, whatever it is.
ANYTHING = "all"


class SomethingSeen(EntityTriggerBase):
    """Fires when Frigate starts to see something on a camera the user picked.

    Not again for each thing that joins it: only once Frigate saw none of the kinds
    chosen. Home Assistant would look at each kind by itself.
    """

    _domain_specs = {"sensor": DomainSpec()}
    _schema = ENTITY_STATE_TRIGGER_SCHEMA_WITH_BEHAVIOR.extend(
        {
            probatio.Required(CONF_OPTIONS, default={}): {
                **ENTITY_STATE_TRIGGER_SCHEMA_WITH_BEHAVIOR.schema[CONF_OPTIONS],
                probatio.Optional(CONF_KINDS, default=[]): probatio.All(
                    probatio.EnsureList(), [cv.string]
                ),
            }
        }
    )

    def __init__(self, hass: HomeAssistant, config: TriggerConfig) -> None:
        """Keep the pictures already said to wait for nothing."""
        super().__init__(hass, config)
        self._kinds = self._options[CONF_KINDS] or [ANYTHING]
        self._never_seen: set[tuple[str, str]] = set()
        # The picture each count is about.
        self._pictures: dict[str, str] = {}

    @override
    async def async_attach_runner(
        self,
        run_action: TriggerActionRunner,
        did_not_trigger: TriggerNotTriggeredReporter | None = None,
    ) -> CALLBACK_TYPE:
        """Follow the counts, and wait as long as the user asked."""
        behavior, duration = self._options[ATTR_BEHAVIOR], self._options.get(CONF_FOR)
        waiting: dict[str, CALLBACK_TYPE] = {}

        @callback
        def stop_waiting(
            _: set[str], __: set[str], states: Mapping[str, State | None]
        ) -> None:
            for about in [one for one in waiting if not self._is_seen(one, states)]:
                waiting.pop(about)()

        @callback
        def counted(change: TargetStateChangedData) -> None:
            event, states = change.state_change_event, change.targeted_entity_states
            stop_waiting(set(), set(), states)
            count, before = event.data["entity_id"], event.data["old_state"]
            about = self._pictures[count] if behavior == BEHAVIOR_EACH else behavior
            # Nothing begins when Frigate's integration comes back: it was there.
            if (
                not (_is_known(before) and _is_known(states[count]))
                or not self._is_seen(about, states)
                or self._is_seen(about, {**states, count: before})
            ):
                return

            @callback
            def start(_: datetime | None = None) -> None:
                waiting.pop(about, None)
                run_action(
                    {
                        ATTR_ENTITY_ID: count,
                        "from_state": before,
                        "to_state": event.data["new_state"],
                        "for": duration,
                    },
                    f"state of {count}",
                    event.context,
                )

            if duration:
                waiting[about] = async_call_later(self._hass, duration, start)
            else:
                start()

        stop = await async_track_target_selector_state_change_event(
            self._hass, self._target, counted, self.entity_filter, stop_waiting
        )

        @callback
        def detach() -> None:
            stop()
            for cancel in waiting.values():
                cancel()
            waiting.clear()

        return detach

    def _is_seen(self, about: str, states: Mapping[str, State | None]) -> bool:
        """Whether a camera sees any of the kinds, or the first or all of them do."""
        seen: Counter[str] = Counter()
        for count, state in states.items():
            if _is_known(state):
                seen[self._pictures[count]] += int(state.state)
        if about == BEHAVIOR_ALL:
            return bool(seen) and all(seen.values())
        return any(seen.values()) if about == BEHAVIOR_FIRST else seen[about] > 0

    @override
    def entity_filter(self, entities: set[str]) -> set[str]:
        """Follow what Frigate counts on each camera picked, not its picture."""
        pictures = {}
        for picture, kind in product(entities, self._kinds):
            try:
                count = frigate.counter(self._hass, picture, kind)
            except LookupError:
                # Home Assistant asks again each time anything is added or renamed.
                if (picture, kind) not in self._never_seen:
                    self._never_seen.add((picture, kind))
                    LOGGER.warning(
                        "Frigate does not look for %s on %s: "
                        "an automation that waits for that there never starts",
                        "anything" if kind == ANYTHING else kind,
                        picture,
                    )
                continue
            if count:
                pictures[count] = picture
        self._pictures = pictures
        return set(pictures)


def _is_known(state: State | None) -> bool:
    """Whether Frigate said how many it sees."""
    return state is not None and state.state.isdecimal()


async def async_get_triggers(hass: HomeAssistant) -> dict[str, type[Trigger]]:
    """Return what the automation editor offers."""
    return {"something_seen": SomethingSeen}
