"""Fill in another integration's dialog, as the user would."""

from collections.abc import Mapping
from contextlib import suppress
from typing import Any

from homeassistant.config_entries import SOURCE_USER, ConfigFlowResult
from homeassistant.core import HomeAssistant
from homeassistant.data_entry_flow import FlowResultType, InvalidData, UnknownFlow

from .const import LOGGER, CannotAdd


async def async_fill_in(
    hass: HomeAssistant, integration: str, steps: tuple[str, ...], known: dict[str, Any]
) -> ConfigFlowResult:
    """Answer these steps with what is known, and return the screen that follows."""
    flows = hass.config_entries.flow
    screen = await flows.async_init(integration, context={"source": SOURCE_USER})
    try:
        for step in steps:
            if (screen["type"], screen.get("step_id")) != (FlowResultType.FORM, step):
                raise CannotAdd("unexpected")
            # The form changes from one version to the next: answer what it asks, and
            # stop if it asks something we do not know.
            asked = {_name(field) for field in screen["data_schema"].schema}
            if not asked <= known.keys():
                LOGGER.warning(
                    "The integration %s asks for %s", integration, asked - known.keys()
                )
                raise CannotAdd("unexpected")
            screen = await flows.async_configure(
                screen["flow_id"], {field: known[field] for field in asked}
            )
    except InvalidData as err:
        LOGGER.warning("The integration %s refused our answers: %s", integration, err)
        raise CannotAdd("unexpected") from err
    finally:
        with suppress(UnknownFlow):  # It went to its end.
            flows.async_abort(screen["flow_id"])
    return screen


def errors(screen: Mapping[str, Any]) -> set[str]:
    """Return what a screen says is wrong."""
    return set((screen.get("errors") or {}).values())


def _name(field: Any) -> str:
    """Return the name of a form's field, under its markers."""
    while not isinstance(field, str):
        field = field.schema
    return field
