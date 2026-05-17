import asyncio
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
        self._message_locks: dict[int, asyncio.Lock] = {}
        self._lock_refcounts: dict[int, int] = {}

    @commands.Cog.listener()
    async def on_raw_reaction_add(self, payload: discord.RawReactionActionEvent):
        try:
            await self._handle_reaction(payload)
        except Exception:
            log.exception("Unhandled error in on_raw_reaction_add")

    async def _handle_reaction(self, payload: discord.RawReactionActionEvent) -> None:
        # Filled in by Task 8 and Task 9.
        return
