import asyncio
import logging
import re
from typing import Optional

import discord
from redbot.core import Config, commands

from ._helpers import build_repost_embed, count_unique_reactors, format_filtered_emoji, matches_test_emoji, trim_dedup_list

log = logging.getLogger("red.reactionboard")

_CONFIG_IDENTIFIER = 0x52454143_54424F41  # "REACTBOA" loosely; arbitrary stable int

_SHORTCODE_RE = re.compile(r"^:[A-Za-z0-9_]+:$")
_MAX_TEST_EMOJI_BYTES = 32
_MAX_FILTERED_EMOJI = 100


async def _parse_test_emoji_arg(ctx, arg: str, _convert=None):
    """Return (stored_dict, error_msg). One will be None.

    Tries EmojiConverter first; on failure treats arg as a unicode emoji
    candidate. `_convert` is a test seam.
    """
    if _convert is None:
        async def _convert(c, a):
            return await commands.EmojiConverter().convert(c, a)

    # Try custom emoji
    try:
        emoji_obj = await _convert(ctx, arg)
    except Exception:
        emoji_obj = None

    if isinstance(emoji_obj, discord.Emoji):
        emoji_guild_id = getattr(emoji_obj, "guild_id", None)
        if emoji_guild_id != ctx.guild.id:
            return None, "❌ Custom test emoji must be from this server."
        return {"id": emoji_obj.id}, None

    # Unicode fallback
    if not arg:
        return None, "❌ Provide an emoji or omit the argument to disable."
    if len(arg.encode("utf-8")) > _MAX_TEST_EMOJI_BYTES:
        return None, "❌ Emoji argument is too long."
    if _SHORTCODE_RE.match(arg):
        return None, "❌ Couldn't resolve that emoji. Use a unicode emoji or a custom emoji from this server."
    if all(ord(c) < 128 for c in arg):
        return None, "❌ That doesn't look like an emoji. Use a unicode emoji or a custom emoji from this server."
    return {"unicode": arg}, None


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
            filtered_emoji=[],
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

        # 8. Admin-test path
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

            embed = build_repost_embed(message)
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

            filtered = await gcfg.filtered_emoji()
            reactor_count = await count_unique_reactors(message, filtered)
            threshold = await gcfg.threshold()
            if reactor_count < threshold:
                return

            embed = build_repost_embed(message)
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

    @commands.group(name="reactionboard", aliases=["rb"], invoke_without_command=True)
    @commands.guild_only()
    @commands.admin_or_permissions(administrator=True)
    async def reactionboard_group(self, ctx: commands.Context):
        """ReactionBoard configuration."""
        await ctx.invoke(self.reactionboard_status)

    @reactionboard_group.command(name="threshold")
    async def reactionboard_threshold(self, ctx: commands.Context, n: int):
        """Set the unique-reactor threshold (2-100)."""
        if not 2 <= n <= 100:
            await ctx.send("❌ Threshold must be between 2 and 100.")
            return
        await self.config.guild(ctx.guild).threshold.set(n)
        await ctx.send(f"✅ Threshold set to {n} unique reactions.")
        log.info("Threshold set to %s in guild %s", n, ctx.guild.id)

    @reactionboard_group.command(name="toggle")
    async def reactionboard_toggle(self, ctx: commands.Context):
        """Enable or disable monitoring for this guild."""
        gcfg = self.config.guild(ctx.guild)
        enabled = await gcfg.enabled()
        if not enabled:
            dest_id = await gcfg.destination_channel_id()
            if dest_id is None:
                await ctx.send(
                    "❌ Set a destination channel first by running `[p]reactionboard channel` "
                    "in the target channel."
                )
                return
            dest_channel = ctx.guild.get_channel_or_thread(dest_id)
            if dest_channel is None:
                await ctx.send(
                    "❌ The configured destination channel no longer exists. "
                    "Run `[p]reactionboard channel` in a valid channel."
                )
                return
            await gcfg.enabled.set(True)
            await ctx.send("✅ Monitoring enabled.")
            log.info("Enabled in guild %s", ctx.guild.id)
        else:
            await gcfg.enabled.set(False)
            await ctx.send("🛑 Monitoring disabled.")
            log.info("Disabled in guild %s", ctx.guild.id)

    @reactionboard_group.command(name="channel")
    async def reactionboard_channel(self, ctx: commands.Context):
        """Set the current channel as the repost destination."""
        chan = ctx.channel
        me = getattr(ctx.guild, "me", None)
        perms = chan.permissions_for(me) if me is not None else None
        missing = []
        if perms is not None:
            if not getattr(perms, "send_messages", True):
                missing.append("send_messages")
            if not getattr(perms, "embed_links", True):
                missing.append("embed_links")
        if missing:
            await ctx.send(
                f"❌ I'm missing required permission(s) here: {', '.join(missing)}. "
                "Grant them in this channel's permission settings and try again."
            )
            return
        await self.config.guild(ctx.guild).destination_channel_id.set(chan.id)
        await ctx.send("✅ Reaction reposts will be sent to this channel.")
        log.info("Destination channel set to %s in guild %s", chan.id, ctx.guild.id)

    @reactionboard_group.command(name="status")
    async def reactionboard_status(self, ctx: commands.Context):
        """Show current ReactionBoard configuration."""
        gcfg = self.config.guild(ctx.guild)
        enabled = await gcfg.enabled()
        dest_id = await gcfg.destination_channel_id()
        threshold = await gcfg.threshold()
        test_emoji_cfg = await gcfg.test_emoji()
        filtered = await gcfg.filtered_emoji()
        posted = await gcfg.posted_message_ids()

        embed = discord.Embed(
            title="ReactionBoard status",
            color=discord.Color.gold(),
        )
        embed.add_field(name="Enabled", value="✅" if enabled else "🛑", inline=True)

        if dest_id is None:
            dest_display = "not set"
        else:
            getter = getattr(ctx.guild, "get_channel_or_thread", None) or getattr(ctx.guild, "get_channel", None)
            dest_channel = getter(dest_id) if getter else None
            if dest_channel is None:
                dest_display = f"⚠ deleted (id {dest_id})"
            else:
                dest_display = f"<#{dest_id}>"
                me = getattr(ctx.guild, "me", None)
                if me is not None:
                    perms = dest_channel.permissions_for(me)
                    missing = []
                    if not getattr(perms, "send_messages", True):
                        missing.append("send_messages")
                    if not getattr(perms, "embed_links", True):
                        missing.append("embed_links")
                    if missing:
                        dest_display += f"\n⚠ missing: {', '.join(missing)}"
        embed.add_field(name="Destination channel", value=dest_display, inline=False)

        embed.add_field(name="Threshold", value=str(threshold), inline=True)

        if test_emoji_cfg is None:
            te_display = "not set"
        elif test_emoji_cfg.get("id"):
            test_emoji = discord.utils.get(ctx.guild.emojis, id=test_emoji_cfg["id"])
            te_display = (
                str(test_emoji)
                if test_emoji is not None
                else f"(unknown emoji {test_emoji_cfg['id']})"
            )
        else:
            te_display = test_emoji_cfg.get("unicode", "not set")
        embed.add_field(name="Admin test emoji", value=te_display, inline=True)

        embed.add_field(
            name="Filtered emoji",
            value=format_filtered_emoji(filtered, ctx.guild),
            inline=False,
        )

        embed.add_field(name="Reposted so far", value=str(len(posted)), inline=True)

        await ctx.send(embed=embed)

    @reactionboard_group.command(name="test")
    async def reactionboard_test(self, ctx: commands.Context, emoji: str = None):
        """Set or clear the admin-test trigger emoji.

        With no argument, disables the trigger.
        """
        gcfg = self.config.guild(ctx.guild)
        if emoji is None:
            await gcfg.test_emoji.set(None)
            await ctx.send("🛑 Admin test trigger disabled.")
            log.info("Test emoji cleared in guild %s", ctx.guild.id)
            return

        parsed, err = await _parse_test_emoji_arg(ctx, emoji)
        if err is not None:
            await ctx.send(err)
            return
        await gcfg.test_emoji.set(parsed)
        await ctx.send(
            f"✅ Admin test emoji set to {emoji}. "
            "Admins reacting with this on any message will trigger an instant repost."
        )
        log.info("Test emoji set in guild %s: %s", ctx.guild.id, parsed)

    @reactionboard_group.command(name="filter")
    async def reactionboard_filter(self, ctx: commands.Context, emoji: str = None):
        """Toggle an emoji in the reaction-count filter list.

        Reactions with a filtered emoji don't count toward the threshold.
        Run again with the same emoji to remove it. Omit the emoji to just
        list the current filters.
        """
        gcfg = self.config.guild(ctx.guild)
        filtered = list(await gcfg.filtered_emoji())

        if emoji is None:
            await ctx.send(f"Currently filtered: {format_filtered_emoji(filtered, ctx.guild)}")
            return

        parsed, err = await _parse_test_emoji_arg(ctx, emoji)
        if err is not None:
            await ctx.send(err)
            return

        if parsed in filtered:
            filtered.remove(parsed)
            verb = "Removed"
        else:
            if len(filtered) >= _MAX_FILTERED_EMOJI:
                await ctx.send(
                    f"❌ Filter list is full ({_MAX_FILTERED_EMOJI} max). "
                    "Remove an emoji before adding another."
                )
                return
            filtered.append(parsed)
            verb = "Added"

        await gcfg.filtered_emoji.set(filtered)
        await ctx.send(
            f"✅ {verb} {emoji}. Currently filtered: {format_filtered_emoji(filtered, ctx.guild)}"
        )
        log.info("Filter %s in guild %s: %s", verb.lower(), ctx.guild.id, parsed)
