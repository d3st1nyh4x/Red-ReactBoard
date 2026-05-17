import logging
from typing import Optional

import discord
from redbot.core import Config, commands

log = logging.getLogger("red.reactionboard")

_CONFIG_IDENTIFIER = 0x52454143_54424F41  # "REACTBOA" loosely; arbitrary stable int


class ReactionBoard(commands.Cog):
    """Repost messages that gather many unique reactions."""

    def __init__(self, bot: commands.Bot):
        self.bot = bot
        self.config = Config.get_conf(
            self, identifier=_CONFIG_IDENTIFIER, force_registration=True
        )
        self.config.register_guild(
            enabled=False,
            destination_channel_id=None,
            threshold=5,
            posted_message_ids=[],
            test_emoji=None,
        )
