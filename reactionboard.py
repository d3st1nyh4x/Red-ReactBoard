import asyncio
import logging
from typing import Optional

import discord
from redbot.core import Config, commands

from ._helpers import build_repost_embed, count_unique_reactors, matches_test_emoji, trim_dedup_list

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
        # 2. Self-bot guard (bot.user is None before READY)
        if self.bot.user is None or payload.user_id == self.bot.user.id:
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
        """Returns True iff the admin-test path matched and was executed."""
        if not matches_test_emoji(payload.emoji, test_emoji_cfg):
            return False
        member = payload.member
        if member is None or not member.guild_permissions.administrator:
            return False

        message_id = payload.message_id
        lock = await self._acquire_lock(message_id)
        try:
            try:
                message = await channel.fetch_message(message_id)
            except (discord.NotFound, discord.Forbidden) as e:
                log.debug("admin-test fetch failed for %s: %s", message_id, e)
                return True
            except discord.HTTPException:
                log.exception("HTTP error in admin-test fetch %s", message_id)
                return True

            embed = build_repost_embed(
                message,
                source_channel_mention=channel.mention,
                reactor_count=await count_unique_reactors(message),
            )
            dest_id = await gcfg.destination_channel_id()
            dest_channel = guild.get_channel_or_thread(dest_id)
            if dest_channel is None:
                log.warning("Admin-test: destination %s missing", dest_id)
                return True
            try:
                await dest_channel.send(
                    embed=embed,
                    allowed_mentions=discord.AllowedMentions.none(),
                )
            except (discord.Forbidden, discord.HTTPException):
                log.warning("Admin-test could not send repost in guild %s", guild.id)

            posted = list(await gcfg.posted_message_ids())
            posted.append(message_id)
            posted = trim_dedup_list(posted)
            await gcfg.posted_message_ids.set(posted)
            log.info("Admin-test reposted message %s", message_id)
            return True
        finally:
            self._release_lock(message_id)

    async def _do_repost(self, payload, gcfg, guild, channel) -> None:
        message_id = payload.message_id
        lock = await self._acquire_lock(message_id)
        try:
            # Re-check dedup inside the lock
            posted = await gcfg.posted_message_ids()
            if message_id in posted:
                return

            try:
                message = await channel.fetch_message(message_id)
            except (discord.NotFound, discord.Forbidden) as e:
                log.debug("fetch_message failed for %s: %s", message_id, e)
                return
            except discord.HTTPException:
                log.exception("HTTP error fetching message %s", message_id)
                return

            # Bot-author guard
            if message.author.bot:
                return

            reactor_count = await count_unique_reactors(message)
            threshold = await gcfg.threshold()
            if reactor_count < threshold:
                return

            embed = build_repost_embed(
                message,
                source_channel_mention=channel.mention,
                reactor_count=reactor_count,
            )
            dest_id = await gcfg.destination_channel_id()
            dest_channel = guild.get_channel_or_thread(dest_id)
            if dest_channel is None:
                log.warning("Destination channel %s missing for guild %s", dest_id, guild.id)
                return
            try:
                await dest_channel.send(
                    embed=embed,
                    allowed_mentions=discord.AllowedMentions.none(),
                )
            except (discord.Forbidden, discord.HTTPException):
                log.warning(
                    "Could not send repost to channel %s in guild %s", dest_id, guild.id
                )
                # Still record dedup so we don't retry endlessly.

            posted = list(await gcfg.posted_message_ids())
            posted.append(message_id)
            posted = trim_dedup_list(posted)
            await gcfg.posted_message_ids.set(posted)
            log.info("Reposted message %s to channel %s", message_id, dest_id)
        finally:
            self._release_lock(message_id)

    async def _acquire_lock(self, message_id: int) -> asyncio.Lock:
        lock = self._message_locks.get(message_id)
        if lock is None:
            lock = asyncio.Lock()
            self._message_locks[message_id] = lock
        self._lock_refcounts[message_id] = self._lock_refcounts.get(message_id, 0) + 1
        try:
            await lock.acquire()
        except BaseException:
            # Roll back the refcount we just took so the lock dict doesn't leak.
            self._lock_refcounts[message_id] -= 1
            if self._lock_refcounts[message_id] <= 0:
                self._message_locks.pop(message_id, None)
                self._lock_refcounts.pop(message_id, None)
            raise
        return lock

    def _release_lock(self, message_id: int) -> None:
        lock = self._message_locks.get(message_id)
        if lock is None:
            # No lock to release. This shouldn't happen in correct usage.
            log.warning("_release_lock called for unknown message_id %s", message_id)
            return
        lock.release()
        self._lock_refcounts[message_id] = self._lock_refcounts.get(message_id, 1) - 1
        if self._lock_refcounts[message_id] <= 0:
            self._message_locks.pop(message_id, None)
            self._lock_refcounts.pop(message_id, None)
