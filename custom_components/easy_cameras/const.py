"""Constants for Easy Cameras."""

import logging

DOMAIN = "easy_cameras"
LOGGER = logging.getLogger(__package__)

# What a camera's subentry holds.
CONF_ONVIF = "onvif"
CONF_ONVIF_IS_OURS = "onvif_is_ours"
CONF_FRIGATE = "frigate"
CONF_FRIGATE_IS_OURS = "frigate_is_ours"
# What the camera said of itself: the addresses of its video, without the account
# that can stand before the @.
CONF_STREAMS = "streams"
CONF_CAN_TURN = "can_turn"

# What the user asks Frigate to look for, in Frigate's own names.
CONF_LOOKS_FOR = "looks_for"

# What Easy Cameras itself holds: how to sign in to a Frigate that asks for it.
CONF_FRIGATE_ACCOUNT = "frigate_account"


class CannotAdd(Exception):
    """The camera cannot be added, for a reason the translations explain."""

    def __init__(self, reason: str) -> None:
        """Keep the reason."""
        super().__init__(reason)
        self.reason = reason
