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
# What it proved to speak besides ONVIF, None for nothing we know. Missing while it did
# not say: it is asked at each start until it does.
CONF_PROTOCOL = "protocol"
# What turns it when ONVIF does not: an entry of the integration made for its protocol.
CONF_TURNED_BY = "turned_by"
CONF_TURNED_BY_IS_OURS = "turned_by_is_ours"

# What the user asks Frigate to look for, in Frigate's own names.
CONF_LOOKS_FOR = "looks_for"

# What Easy Cameras itself holds: how to sign in to a Frigate that asks for it.
CONF_FRIGATE_ACCOUNT = "frigate_account"
# And the cameras Frigate may have kept when it stopped answering as it took them.
CONF_LEFT = "left_in_frigate"


class CannotAdd(Exception):
    """The camera cannot be added, for a reason the translations explain."""

    def __init__(self, reason: str, left: str | None = None) -> None:
        """Keep the reason, and the camera Frigate may have all the same."""
        super().__init__(reason)
        self.reason = reason
        self.left = left
