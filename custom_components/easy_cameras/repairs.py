"""Ask the cameras again what they did not say, when the user agrees."""

from typing import Any, override

from homeassistant.components.repairs import (
    ConfirmRepairFlow,
    RepairsFlow,
    RepairsFlowResult,
)
from homeassistant.core import HomeAssistant

from .cameras import async_describe_all


class AskCamerasFlow(ConfirmRepairFlow):
    """Ask once: the notice stays if a camera still does not say."""

    @override
    async def async_step_confirm(
        self, user_input: dict[str, str] | None = None
    ) -> RepairsFlowResult:
        """Say which cameras, then ask them."""
        if user_input is not None and (silent := await async_describe_all(self.hass)):
            return self.async_abort(
                reason="no_answer",
                description_placeholders={"names": ", ".join(silent)},
            )
        return await super().async_step_confirm(user_input)


async def async_create_fix_flow(
    hass: HomeAssistant, issue_id: str, data: dict[str, Any] | None
) -> RepairsFlow:
    """Return the only repair there is."""
    return AskCamerasFlow()
