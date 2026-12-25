"""Install Easy Cameras from Home Assistant's own dialogs."""

from typing import Any

from homeassistant.config_entries import ConfigFlow, ConfigFlowResult

from .const import DOMAIN


class EasyCamerasConfigFlow(ConfigFlow, domain=DOMAIN):
    """Set up Easy Cameras itself, before any camera."""

    async def async_step_user(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Ask for a confirmation, nothing else."""
        if user_input is None:
            return self.async_show_form(step_id="user")
        return self.async_create_entry(title="Easy Cameras", data={})
