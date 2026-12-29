"""Do what a notice offers, when the user agrees."""

import asyncio
from typing import Any, override

from homeassistant.components.repairs import (
    ConfirmRepairFlow,
    RepairsFlow,
    RepairsFlowResult,
)
from homeassistant.core import HomeAssistant

from .cameras import (
    RESTART_FRIGATE,
    async_describe_all,
    async_restart_frigate,
    is_restarting,
)
from .const import DOMAIN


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


class RestartFrigateFlow(ConfirmRepairFlow):
    """Restart Frigate, or follow the restart that is under way, until it is back."""

    _restart: asyncio.Task[str | None] | None = None

    @override
    async def async_step_confirm(
        self, user_input: dict[str, str] | None = None
    ) -> RepairsFlowResult:
        """Say what stops meanwhile, unless it already did."""
        if user_input is None and not is_restarting(self.hass):
            return await super().async_step_confirm()
        return await self.async_step_restarting()

    async def async_step_restarting(
        self, user_input: dict[str, str] | None = None
    ) -> RepairsFlowResult:
        """Wait for Frigate."""
        if self._restart is None:
            self._restart = self.hass.async_create_background_task(
                async_restart_frigate(self.hass), f"{DOMAIN} waits for Frigate"
            )
        if not self._restart.done():
            return self.async_show_progress(
                step_id="restarting",
                progress_action="restarting",
                progress_task=self._restart,
            )
        return self.async_show_progress_done(next_step_id="restarted")

    async def async_step_restarted(
        self, user_input: dict[str, str] | None = None
    ) -> RepairsFlowResult:
        """Say that it is done, or why not."""
        if reason := self._restart.result():
            return self.async_abort(reason=reason)
        return self.async_create_entry(data={})


async def async_create_fix_flow(
    hass: HomeAssistant, issue_id: str, data: dict[str, Any] | None
) -> RepairsFlow:
    """Return what the notice offers."""
    if issue_id.startswith(RESTART_FRIGATE):
        return RestartFrigateFlow()
    return AskCamerasFlow()
