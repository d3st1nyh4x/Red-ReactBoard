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
        # 1. DM guard
        if payload.guild_id is None:
            return
        # 2. Self-bot guard
        if payload.user_id == self.bot.user.id:
            return
        # 3. Resolve guild
        guild = self.bot.get_guild(payload.guild_id)
        if guild is None:
            return
        # 4. Load guild config
        gcfg = self.config.guild(guild)
        dest_id = await gcfg.destination_channel_id()
        # 5. Destination set guard
        if dest_id is None:
            return
        # 6. Self-exclusion guard
        if payload.channel_id == dest_id:
            return
        # 7. Resolve channel
        channel = guild.get_channel_or_thread(payload.channel_id)
        if channel is None:
            return

        # 8. Admin-test path (Task 10) — placeholder
        test_emoji_cfg = await gcfg.test_emoji()
        if test_emoji_cfg is not None and await self._try_admin_test(
            payload, gcfg, guild, channel, test_emoji_cfg
        ):
            return

        # 9. Enabled guard
        if not await gcfg.enabled():
            return
        # 10. Dedup pre-check
        posted = await gcfg.posted_message_ids()
        if payload.message_id in posted:
            return
        # 11. Poster-self-reaction guard
        if payload.user_id == payload.message_author_id:
            return

        # 12–20: filled by Task 9
        await self._do_repost(payload, gcfg, guild, channel)

    async def _try_admin_test(self, payload, gcfg, guild, channel, test_emoji_cfg) -> bool:
        # Filled by Task 10. Return False so the normal pipeline continues.
        return False

    async def _do_repost(self, payload, gcfg, guild, channel) -> None:
        # Filled by Task 9.
        return
