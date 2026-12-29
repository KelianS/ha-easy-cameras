"""Do what a notice offers, when the user agrees."""

import asyncio
from contextlib import suppress
from typing import Any, override

from homeassistant.components.repairs import (
    ConfirmRepairFlow,
    RepairsFlow,
    RepairsFlowResult,
)
from homeassistant.core import HomeAssistant
from homeassistant.helpers import issue_registry as ir

from . import frigate
from .cameras import RESTART_FRIGATE, async_describe_all, async_see_restart
from .const import CannotAdd

# How long Frigate has to come back before we tell to look at it: a slow computer takes
# a minute.
BACK_SECONDS = 120

# One asked as it stops may never answer: then it is asked again.
LOOK_SECONDS = 5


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
    """Restart Frigate once, and wait for it: the notice stays until it is back."""

    _return: asyncio.Task[bool] | None = None

    @override
    async def async_step_confirm(
        self, user_input: dict[str, str] | None = None
    ) -> RepairsFlowResult:
        """Say what stops meanwhile, then restart it."""
        if user_input is None:
            return await super().async_step_confirm()
        try:
            await frigate.async_restart(self.hass, frigate.running(self.hass))
        except CannotAdd as err:
            return self.async_abort(reason=frigate.told(err.reason, "no_answer"))
        return await self.async_step_restarting()

    async def async_step_restarting(
        self, user_input: dict[str, str] | None = None
    ) -> RepairsFlowResult:
        """Wait for Frigate."""
        if self._return is None:
            self._return = self.hass.async_create_task(self._async_is_back())
        if not self._return.done():
            return self.async_show_progress(
                step_id="restarting",
                progress_action="restarting",
                progress_task=self._return,
            )
        return self.async_show_progress_done(
            next_step_id="back" if self._return.result() else "not_back"
        )

    async def _async_is_back(self) -> bool:
        """Whether Frigate came back in time, which takes the notice away."""
        with suppress(TimeoutError):
            async with asyncio.timeout(BACK_SECONDS):
                while ir.async_get(self.hass).async_get_issue(
                    self.handler, self.issue_id
                ):
                    await asyncio.sleep(1)
                    with suppress(CannotAdd, TimeoutError):
                        async with asyncio.timeout(LOOK_SECONDS):
                            await async_see_restart(self.hass)
                return True
        return False

    async def async_step_back(
        self, user_input: dict[str, str] | None = None
    ) -> RepairsFlowResult:
        """Say that it is done."""
        return self.async_create_entry(data={})

    async def async_step_not_back(
        self, user_input: dict[str, str] | None = None
    ) -> RepairsFlowResult:
        """Say what to do."""
        return self.async_abort(reason="not_back")


async def async_create_fix_flow(
    hass: HomeAssistant, issue_id: str, data: dict[str, Any] | None
) -> RepairsFlow:
    """Return what the notice offers."""
    if issue_id.startswith(RESTART_FRIGATE):
        return RestartFrigateFlow()
    return AskCamerasFlow()
