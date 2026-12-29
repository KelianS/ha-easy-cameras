"""Install Easy Cameras, then add cameras, in Home Assistant's own dialogs."""

import asyncio
from collections.abc import Mapping
from contextlib import suppress
from typing import Any

from homeassistant.config_entries import (
    SOURCE_REAUTH,
    SOURCE_USER,
    ConfigEntry,
    ConfigFlow,
    ConfigFlowResult,
    ConfigSubentryFlow,
    FlowType,
    SubentryFlowResult,
)
from homeassistant.const import (
    CONF_ADDRESS,
    CONF_NAME,
    CONF_PASSWORD,
    CONF_USERNAME,
    CONF_VERIFY_SSL,
)
from homeassistant.core import callback
from homeassistant.helpers.selector import (
    AreaSelector,
    BooleanSelector,
    SelectOptionDict,
    SelectSelector,
    SelectSelectorConfig,
    SelectSelectorMode,
    TextSelector,
    TextSelectorConfig,
    TextSelectorType,
)
import probatio

from . import cameras, frigate, onvif, page
from .const import (
    CONF_FRIGATE,
    CONF_FRIGATE_ACCOUNT,
    CONF_FRIGATE_IS_OURS,
    CONF_LEFT,
    CONF_ONVIF,
    CONF_ONVIF_IS_OURS,
    CONF_STREAMS,
    DOMAIN,
    CannotAdd,
)
from .discovery import (
    FoundCamera,
    async_describe,
    async_find_cameras,
    async_recognise_typed,
)

CONF_AREA_ID = "area_id"
CONF_CAMERA = "camera"
CONF_EVERYDAY = "everyday"
CONF_OTHERS = "others"
CONF_WITHOUT_FRIGATE = "without_frigate"
NOT_LISTED = "not_listed"

SIGN_IN = {
    probatio.Optional(CONF_USERNAME, default=""): TextSelector(
        TextSelectorConfig(autocomplete="off")
    ),
    probatio.Optional(CONF_PASSWORD, default=""): TextSelector(
        TextSelectorConfig(type=TextSelectorType.PASSWORD, autocomplete="new-password")
    ),
}
ACCOUNT = probatio.Schema(
    {
        probatio.Required(CONF_NAME): TextSelector(),
        probatio.Optional(CONF_AREA_ID): AreaSelector(),
    }
    | SIGN_IN
)
FRIGATE_ACCOUNT = SIGN_IN | {
    probatio.Required(CONF_VERIFY_SSL, default=True): BooleanSelector()
}
WITHOUT_FRIGATE = {
    probatio.Required(CONF_WITHOUT_FRIGATE, default=False): BooleanSelector()
}


async def _async_sign_in_to_frigate(
    flow: EasyCamerasConfigFlow | CameraFlow,
    entry: ConfigEntry,
    typed: dict[str, Any] | None,
    way_out: Mapping[Any, Any],
) -> Any:
    """Keep the account once Frigate takes it. Until then, return what asks for it."""
    if typed is not None:
        hass = flow.hass
        try:
            await frigate.async_check(hass, frigate.running(hass), typed)
        except CannotAdd as err:
            flow.kept_out = err.reason
        else:
            hass.config_entries.async_update_entry(
                entry, data=entry.data | {CONF_FRIGATE_ACCOUNT: typed}
            )
            return None
    # What is known before anything is typed is no mistake of the user's: it is said
    # in the words of a step of its own.
    is_refused = typed is not None or flow.kept_out == "frigate_refused"
    # With all but the password of the last one.
    known = dict(typed or entry.data.get(CONF_FRIGATE_ACCOUNT, {}))
    known.pop(CONF_PASSWORD, None)
    return flow.async_show_form(
        step_id="frigate_account" if is_refused else flow.kept_out,
        data_schema=flow.add_suggested_values_to_schema(
            probatio.Schema(FRIGATE_ACCOUNT | way_out), known
        ),
        errors={"base": flow.kept_out} if is_refused else None,
    )


class EasyCamerasConfigFlow(ConfigFlow, domain=DOMAIN):
    """Set up Easy Cameras itself, before any camera."""

    MINOR_VERSION = 2
    kept_out = "frigate_account"

    @classmethod
    @callback
    def async_get_supported_subentry_types(
        cls, config_entry: ConfigEntry
    ) -> dict[str, type[ConfigSubentryFlow]]:
        """Let the user add cameras."""
        return {CONF_CAMERA: CameraFlow}

    async def async_step_user(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Ask for a confirmation, nothing else."""
        if user_input is None:
            return self.async_show_form(step_id="user")
        return self.async_create_entry(title="Easy Cameras", data={})

    async def async_step_reauth(self, kept: Mapping[str, Any]) -> ConfigFlowResult:
        """Ask for Frigate's account, with why Frigate kept Easy Cameras out."""
        self.kept_out = kept.get("reason", self.kept_out)
        return await self.async_step_frigate_account()

    async def async_step_frigate_account(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Sign in to Frigate: what waits for it asks again by itself."""
        entry = self._get_reauth_entry()
        if asks := await _async_sign_in_to_frigate(self, entry, user_input, {}):
            return asks
        return self.async_abort(reason="reauth_successful")

    async_step_frigate_certificate = async_step_frigate_account

    async def async_on_create_entry(self, result: ConfigFlowResult) -> ConfigFlowResult:
        """Go on with the first camera, and tell of the page."""
        page.async_tell(self.hass)
        search = await self.hass.config_entries.subentries.async_init(
            (result["result"].entry_id, CONF_CAMERA), context={"source": SOURCE_USER}
        )
        result["next_flow"] = (FlowType.CONFIG_SUBENTRIES_FLOW, search["flow_id"])
        return result


class CameraFlow(ConfigSubentryFlow):
    """Find a camera, sign in, check its picture."""

    _search: asyncio.Task[list[FoundCamera]] | None = None
    _camera: FoundCamera
    _answers: dict[str, Any]
    _described: dict[str, Any]
    _entry: ConfigEntry
    _streams: list[str]
    _entry_is_ours = False
    _closed = False
    kept_out = "frigate_account"

    def __init__(self) -> None:
        """Start with nothing found, and nothing to look for."""
        self._found: list[FoundCamera] = []
        self._chosen: dict[str, list[str]] = {}

    async def async_step_user(
        self, user_input: dict[str, Any] | None = None
    ) -> SubentryFlowResult:
        """Search the network."""
        if self._search is None:
            self._search = self.hass.async_create_task(
                async_find_cameras(self.hass, self.async_update_progress)
            )
        if not self._search.done():
            return self.async_show_progress(
                step_id="user", progress_action="search", progress_task=self._search
            )
        return self.async_show_progress_done(next_step_id="found")

    async def async_step_found(
        self, user_input: dict[str, Any] | None = None
    ) -> SubentryFlowResult:
        """List what was found, or say that nothing was."""
        if self.hass.config_entries.async_get_entry(self._entry_id) is None:
            return self.async_abort(reason="uninstalled")
        self._found = self._search.result()
        if self._found:
            return await self.async_step_pick()
        return self._ask_address("nothing_found")

    async def async_step_pick(
        self, user_input: dict[str, Any] | None = None
    ) -> SubentryFlowResult:
        """List every camera found, even the ones we cannot add yet."""
        errors = {}
        if user_input is not None:
            if user_input[CONF_CAMERA] == NOT_LISTED:
                return self._ask_address()
            self._camera = next(
                camera
                for camera in self._found
                if camera.host == user_input[CONF_CAMERA]
            )
            if self._camera.host in self._added_hosts():
                return self.async_abort(reason="already_added")
            if self._camera.port:
                return self._ask_account()
            errors["base"] = "not_supported"
        options = [
            SelectOptionDict(value=camera.host, label=camera.label)
            for camera in self._found
        ]
        options.append(SelectOptionDict(value=NOT_LISTED, label=NOT_LISTED))
        return self.async_show_form(
            step_id="pick",
            data_schema=probatio.Schema(
                {
                    probatio.Required(CONF_CAMERA): SelectSelector(
                        SelectSelectorConfig(
                            options=options,
                            mode=SelectSelectorMode.LIST,
                            translation_key=CONF_CAMERA,
                        )
                    )
                }
            ),
            errors=errors,
            last_step=False,
        )

    async def async_step_address(
        self, user_input: dict[str, Any] | None = None
    ) -> SubentryFlowResult:
        """Look for a camera where the user says."""
        if user_input is None:
            return self._ask_address()
        address = user_input[CONF_ADDRESS].strip()
        camera = await async_recognise_typed(self.hass, address)
        if camera is None:
            return self._ask_address("no_camera", address)
        if camera.port is None:
            return self._ask_address("not_supported", address)
        self._camera = camera
        return self._ask_account()

    async def async_step_account(
        self, user_input: dict[str, Any] | None = None
    ) -> SubentryFlowResult:
        """Add the camera to Home Assistant, and get its picture."""
        if user_input is None:
            return self._ask_account()
        self._answers = user_input
        try:
            self._entry, self._entry_is_ours = await onvif.async_add(
                self.hass,
                self._camera,
                user_input[CONF_NAME],
                user_input[CONF_USERNAME],
                user_input[CONF_PASSWORD],
            )
            if self._closed:
                await self._async_undo()
                return self._ask_account()
            if self._entry.entry_id in self._added_entries():
                return self.async_abort(reason="already_added")
            await onvif.async_check_picture(self.hass, self._entry)
        except CannotAdd as err:
            await self._async_undo()
            return self._ask_account(err.reason)
        self._described = {}
        # A camera that gives its picture is added, whatever else it does not say.
        with suppress(CannotAdd):
            # What was typed was tried only on a camera we added: for one that
            # Home Assistant already had, the account it reads it with.
            account = (
                (user_input[CONF_USERNAME], user_input[CONF_PASSWORD])
                if self._entry_is_ours
                else await onvif.async_account(self.hass, self._entry.entry_id)
            )
            self._described = await async_describe(
                self._entry.data["host"], self._entry.data["port"], *account
            )
        return await self.async_step_check()

    async def async_step_check(
        self, user_input: dict[str, Any] | None = None
    ) -> SubentryFlowResult:
        """Ask whether it is the right camera."""
        entity = onvif.camera_entity(self.hass, self._entry.entry_id)
        state = self.hass.states.get(entity) if entity else None
        return self.async_show_menu(
            step_id="check",
            menu_options=["finish", "other"],
            description_placeholders={
                "picture": state.attributes["entity_picture"] if state else ""
            },
        )

    async def async_step_other(
        self, user_input: dict[str, Any] | None = None
    ) -> SubentryFlowResult:
        """Go back to the list."""
        await self._async_undo()
        if self._found:
            return await self.async_step_pick()
        return self._ask_address()

    async def async_step_finish(
        self, user_input: dict[str, Any] | None = None
    ) -> SubentryFlowResult:
        """Ask what Frigate should look for, when there is one."""
        if (server := frigate.connected(self.hass)) is None:
            return self._finish()
        try:
            await cameras.async_take_back(self.hass, self._get_entry())
            self._streams = await onvif.async_streams(
                self.hass, self._entry.entry_id, self._described.get(CONF_STREAMS)
            )
            kinds = await frigate.async_kinds(self.hass, server, self._streams[0])
        except CannotAdd as err:
            return await self._async_not_taken(err)
        if kinds is None:
            return self.async_show_form(step_id="frigate_had_it")
        everyday = [kind for kind in kinds if kind in frigate.EVERYDAY]
        others = [kind for kind in kinds if kind not in everyday]
        choices = probatio.Schema(
            {
                probatio.Optional(field, default=[]): SelectSelector(
                    SelectSelectorConfig(
                        options=options,
                        multiple=True,
                        mode=mode,
                        translation_key="kind",
                    )
                )
                for field, options, mode in (
                    (CONF_EVERYDAY, everyday, SelectSelectorMode.LIST),
                    (CONF_OTHERS, others, SelectSelectorMode.DROPDOWN),
                )
            }
        )
        return self.async_show_form(
            step_id="looks_for",
            data_schema=self.add_suggested_values_to_schema(choices, self._chosen),
            description_placeholders={"name": self._answers[CONF_NAME]},
        )

    async def async_step_frigate_had_it(
        self, user_input: dict[str, Any] | None = None
    ) -> SubentryFlowResult:
        """Say that what Frigate already does with the camera stays."""
        return await self._async_give({})

    async def async_step_looks_for(
        self, user_input: dict[str, Any] | None = None
    ) -> SubentryFlowResult:
        """Give the camera to Frigate, with what to look for."""
        return await self._async_give(user_input or {})

    async def _async_give(self, chosen: dict[str, list[str]]) -> SubentryFlowResult:
        self._chosen = chosen
        looks_for = [kind for kinds in chosen.values() for kind in kinds]
        try:
            server = frigate.running(self.hass)
            camera, is_ours = await frigate.async_add(
                self.hass, server, self._answers[CONF_NAME], self._streams, looks_for
            )
            if is_ours:
                await frigate.async_show_change(self.hass)
        except CannotAdd as err:
            return await self._async_not_taken(err)
        if self._closed:
            if is_ours:
                try:
                    await frigate.async_remove(self.hass, server, camera)
                except CannotAdd:
                    self._remember_left(camera)
            return await self.async_step_frigate_failed()
        return self._finish(camera, is_ours, looks_for)

    def _remember_left(self, camera: str) -> None:
        name = self._answers[CONF_NAME]
        entry = self._get_entry()
        cameras.remember_left(self.hass, entry, camera, name, self._streams[0])

    async def _async_not_taken(self, err: CannotAdd) -> SubentryFlowResult:
        if err.left:
            self._remember_left(err.left)
        if err.reason in (*frigate.KEPT_OUT, frigate.BEHIND_ANOTHER):
            self.kept_out = err.reason
            return await self.async_step_frigate_account()
        return await self.async_step_frigate_failed()

    async def async_step_frigate_account(
        self, user_input: dict[str, Any] | None = None
    ) -> SubentryFlowResult:
        """Sign in to Frigate, then give it the camera, unless the user gives up."""
        if user_input is not None and user_input.pop(CONF_WITHOUT_FRIGATE):
            self._forget_frigates_account()
            return self._finish()
        if asks := await _async_sign_in_to_frigate(
            self, self._get_entry(), user_input, WITHOUT_FRIGATE
        ):
            return asks
        self._forget_frigates_account()
        return await self.async_step_finish()

    async_step_frigate_certificate = async_step_frigate_account
    async_step_frigate_behind_another = async_step_frigate_account

    def _forget_frigates_account(self) -> None:
        """Answered here: nothing is left to ask on Home Assistant's own pages."""
        flows = self.hass.config_entries.flow
        for asked in flows.async_progress_by_handler(
            DOMAIN, match_context={"source": SOURCE_REAUTH}
        ):
            flows.async_abort(asked["flow_id"])

    async def async_step_frigate_failed(
        self, user_input: dict[str, Any] | None = None
    ) -> SubentryFlowResult:
        """Let the user try again, or go on without Frigate."""
        left = self._get_entry().data.get(CONF_LEFT, {}).values()
        may_have_it = self._answers[CONF_NAME] in [camera["name"] for camera in left]
        return self.async_show_menu(
            step_id="frigate_left" if may_have_it else "frigate_failed",
            menu_options=["finish", "without_frigate"],
        )

    async_step_frigate_left = async_step_frigate_failed

    async def async_step_without_frigate(
        self, user_input: dict[str, Any] | None = None
    ) -> SubentryFlowResult:
        """Leave Frigate aside."""
        return self._finish()

    def _finish(
        self,
        frigate_camera: str | None = None,
        frigate_is_ours: bool = False,
        looks_for: list[str] | None = None,
    ) -> SubentryFlowResult:
        data = (
            {
                CONF_ONVIF: self._entry.entry_id,
                CONF_ONVIF_IS_OURS: self._entry_is_ours,
                CONF_FRIGATE: frigate_camera,
                CONF_FRIGATE_IS_OURS: frigate_is_ours,
            }
            | self._described
            | dict(self._camera.proven)
        )
        name = self._answers[CONF_NAME]
        area = self._answers.get(CONF_AREA_ID)
        cameras.label(self.hass, data, name, looks_for or [], area_id=area)
        self._entry_is_ours = False  # Confirmed: closing the dialog keeps it.
        opened = page.async_was_opened(self.hass)
        return self.async_create_entry(
            title=name,
            data=data,
            description=None if opened else page.ADD_PAGE,
            description_placeholders=page.LINK,
        )

    @callback
    def async_remove(self) -> None:
        """Leave nothing behind when the dialog closes before the end."""
        self._closed = True
        if self._search:
            self._search.cancel()
        self.hass.async_create_task(self._async_undo())

    async def _async_undo(self) -> None:
        if self._entry_is_ours:
            self._entry_is_ours = False
            await cameras.async_remove_entry(self.hass, self._entry.entry_id)

    def _ask_address(
        self, error: str | None = None, address: str = ""
    ) -> SubentryFlowResult:
        return self.async_show_form(
            step_id="address",
            data_schema=probatio.Schema(
                {probatio.Required(CONF_ADDRESS, default=address): TextSelector()}
            ),
            errors={"base": error} if error else None,
            last_step=False,
        )

    def _ask_account(self, error: str | None = None) -> SubentryFlowResult:
        known = dict(self._answers) if error else {}
        known.pop(CONF_PASSWORD, None)
        return self.async_show_form(
            step_id="account",
            data_schema=self.add_suggested_values_to_schema(ACCOUNT, known),
            description_placeholders={"camera": self._camera.label},
            errors={"base": error} if error else None,
            last_step=False,
        )

    def _added_entries(self) -> set[str]:
        return {
            camera.data[CONF_ONVIF] for camera in self._get_entry().subentries.values()
        }

    def _added_hosts(self) -> set[str]:
        entries = map(self.hass.config_entries.async_get_entry, self._added_entries())
        return {entry.data["host"] for entry in entries if entry}
