"""Tests for ReactionBoard._handle_reaction decision logic."""
from __future__ import annotations

from unittest.mock import AsyncMock, MagicMock

import pytest

from tests.conftest import (
    FakeAttachment,
    FakeAuthor,
    FakeBot,
    FakeChannel,
    FakeConfig,
    FakeEmoji,
    FakeGuild,
    FakeGuildPerms,
    FakeMember,
    FakeMessage,
    FakePayload,
    FakeReaction,
)


def _make_cog(bot, config):
    """Construct a ReactionBoard with the real class but injected fakes."""
    from reactionboard.reactionboard import ReactionBoard

    cog = ReactionBoard.__new__(ReactionBoard)  # bypass __init__ (which calls Config.get_conf)
    cog.bot = bot
    cog.config = config
    cog._message_locks = {}
    cog._lock_refcounts = {}
    return cog


def _setup_basic(config, bot, *, enabled=True, destination_id=200, threshold=2):
    """Set up a guild 100 with channel 200 as destination."""
    g = FakeGuild(100)
    dest = FakeChannel(id=destination_id)
    src = FakeChannel(id=300)
    g._channels[destination_id] = dest
    g._channels[300] = src
    bot.add_guild(g)
    gcfg = config._ensure(100)
    gcfg["enabled"] = enabled
    gcfg["destination_channel_id"] = destination_id
    gcfg["threshold"] = threshold
    return g, dest, src


def MagicMockResponse(status: int):
    """Build a fake aiohttp.ClientResponse for raising discord exceptions in tests."""
    m = MagicMock()
    m.status = status
    m.reason = "test"
    return m


class TestListenerGuards:
    """Each test asserts a specific guard short-circuits before any repost."""

    @pytest.mark.asyncio
    async def test_dm_reaction_ignored(self, bot, config):
        cog = _make_cog(bot, config)
        # Guard: guild_id is None
        payload = FakePayload(
            guild_id=None, channel_id=1, message_id=1, user_id=2,
            message_author_id=3, emoji=FakeEmoji(name="👍"),
        )
        await cog._handle_reaction(payload)
        # No destination channel was ever resolved; the call simply returns.

    @pytest.mark.asyncio
    async def test_bots_own_reaction_ignored(self, bot, config):
        cog = _make_cog(bot, config)
        g, dest, src = _setup_basic(config, bot)
        payload = FakePayload(
            guild_id=100, channel_id=300, message_id=10,
            user_id=bot.user.id,  # the bot itself
            message_author_id=5, emoji=FakeEmoji(name="👍"),
            member=FakeMember(id=bot.user.id),
        )
        await cog._handle_reaction(payload)
        assert src._fetch_message.await_count == 0

    @pytest.mark.asyncio
    async def test_no_destination_channel_set_returns_early(self, bot, config):
        cog = _make_cog(bot, config)
        g = FakeGuild(100)
        src = FakeChannel(id=300)
        g._channels[300] = src
        bot.add_guild(g)
        # destination_channel_id stays None
        payload = FakePayload(
            guild_id=100, channel_id=300, message_id=10, user_id=2,
            message_author_id=3, emoji=FakeEmoji(name="👍"),
            member=FakeMember(id=2),
        )
        await cog._handle_reaction(payload)
        assert src._fetch_message.await_count == 0

    @pytest.mark.asyncio
    async def test_reaction_inside_destination_channel_ignored(self, bot, config):
        cog = _make_cog(bot, config)
        g, dest, src = _setup_basic(config, bot)
        payload = FakePayload(
            guild_id=100, channel_id=dest.id,  # reaction in destination itself
            message_id=10, user_id=2, message_author_id=3,
            emoji=FakeEmoji(name="👍"),
            member=FakeMember(id=2),
        )
        await cog._handle_reaction(payload)
        assert dest._fetch_message.await_count == 0

    @pytest.mark.asyncio
    async def test_disabled_cog_does_not_repost(self, bot, config):
        cog = _make_cog(bot, config)
        g, dest, src = _setup_basic(config, bot, enabled=False)
        payload = FakePayload(
            guild_id=100, channel_id=300, message_id=10, user_id=2,
            message_author_id=3, emoji=FakeEmoji(name="👍"),
            member=FakeMember(id=2),
        )
        await cog._handle_reaction(payload)
        assert dest._send.await_count == 0

    @pytest.mark.asyncio
    async def test_dedup_pre_check_skips_already_posted(self, bot, config):
        cog = _make_cog(bot, config)
        g, dest, src = _setup_basic(config, bot)
        config._ensure(100)["posted_message_ids"] = [10]
        payload = FakePayload(
            guild_id=100, channel_id=300, message_id=10, user_id=2,
            message_author_id=3, emoji=FakeEmoji(name="👍"),
            member=FakeMember(id=2),
        )
        await cog._handle_reaction(payload)
        assert src._fetch_message.await_count == 0

    @pytest.mark.asyncio
    async def test_poster_self_reaction_ignored(self, bot, config):
        cog = _make_cog(bot, config)
        g, dest, src = _setup_basic(config, bot)
        payload = FakePayload(
            guild_id=100, channel_id=300, message_id=10,
            user_id=3, message_author_id=3,  # same user
            emoji=FakeEmoji(name="👍"),
            member=FakeMember(id=3),
        )
        await cog._handle_reaction(payload)
        assert src._fetch_message.await_count == 0

    @pytest.mark.asyncio
    async def test_unknown_guild_returns_early(self, bot, config):
        cog = _make_cog(bot, config)
        # No guild added to bot
        payload = FakePayload(
            guild_id=999, channel_id=1, message_id=1, user_id=2,
            message_author_id=3, emoji=FakeEmoji(name="👍"),
        )
        await cog._handle_reaction(payload)

    @pytest.mark.asyncio
    async def test_unknown_channel_returns_early(self, bot, config):
        cog = _make_cog(bot, config)
        g = FakeGuild(100)
        bot.add_guild(g)
        config._ensure(100)["destination_channel_id"] = 200  # destination exists in cfg only
        payload = FakePayload(
            guild_id=100, channel_id=300, message_id=10, user_id=2,
            message_author_id=3, emoji=FakeEmoji(name="👍"),
            member=FakeMember(id=2),
        )
        await cog._handle_reaction(payload)


class TestListenerRepost:
    @pytest.mark.asyncio
    async def test_reposts_when_threshold_met(self, bot, config):
        cog = _make_cog(bot, config)
        g, dest, src = _setup_basic(config, bot, threshold=2)
        msg = FakeMessage(
            id=10,
            author=FakeAuthor(id=3, display_name="bob"),
            content="howdy",
            reactions=[FakeReaction("👍", user_ids=[2, 4])],
        )
        src._fetch_message = AsyncMock(return_value=msg)
        payload = FakePayload(
            guild_id=100, channel_id=300, message_id=10,
            user_id=4, message_author_id=3,
            emoji=FakeEmoji(name="👍"),
            member=FakeMember(id=4),
        )

        await cog._handle_reaction(payload)

        assert dest._send.await_count == 1
        kwargs = dest._send.await_args.kwargs
        assert "embed" in kwargs
        assert 10 in config._ensure(100)["posted_message_ids"]

    @pytest.mark.asyncio
    async def test_does_not_repost_below_threshold(self, bot, config):
        cog = _make_cog(bot, config)
        g, dest, src = _setup_basic(config, bot, threshold=3)
        msg = FakeMessage(
            id=10,
            author=FakeAuthor(id=3),
            reactions=[FakeReaction("👍", user_ids=[2, 4])],
        )
        src._fetch_message = AsyncMock(return_value=msg)
        payload = FakePayload(
            guild_id=100, channel_id=300, message_id=10,
            user_id=4, message_author_id=3,
            emoji=FakeEmoji(name="👍"),
            member=FakeMember(id=4),
        )

        await cog._handle_reaction(payload)

        assert dest._send.await_count == 0
        assert 10 not in config._ensure(100)["posted_message_ids"]

    @pytest.mark.asyncio
    async def test_bot_authored_message_not_reposted(self, bot, config):
        cog = _make_cog(bot, config)
        g, dest, src = _setup_basic(config, bot, threshold=2)
        msg = FakeMessage(
            id=10,
            author=FakeAuthor(id=42, bot=True),
            reactions=[FakeReaction("👍", user_ids=[2, 4])],
        )
        src._fetch_message = AsyncMock(return_value=msg)
        payload = FakePayload(
            guild_id=100, channel_id=300, message_id=10,
            user_id=4, message_author_id=42,
            emoji=FakeEmoji(name="👍"),
            member=FakeMember(id=4),
        )

        await cog._handle_reaction(payload)

        assert dest._send.await_count == 0

    @pytest.mark.asyncio
    async def test_fetch_not_found_does_not_crash(self, bot, config):
        import discord
        cog = _make_cog(bot, config)
        g, dest, src = _setup_basic(config, bot, threshold=2)
        src._fetch_message = AsyncMock(
            side_effect=discord.NotFound(MagicMockResponse(404), "gone")
        )
        payload = FakePayload(
            guild_id=100, channel_id=300, message_id=10,
            user_id=4, message_author_id=3,
            emoji=FakeEmoji(name="👍"),
            member=FakeMember(id=4),
        )

        # Should not raise.
        await cog._handle_reaction(payload)
        assert dest._send.await_count == 0

    @pytest.mark.asyncio
    async def test_dedup_appended_and_trimmed(self, bot, config):
        cog = _make_cog(bot, config)
        g, dest, src = _setup_basic(config, bot, threshold=1)
        from reactionboard._helpers import DEDUP_CAP
        existing = list(range(DEDUP_CAP))  # exactly at cap
        config._ensure(100)["posted_message_ids"] = existing

        msg = FakeMessage(
            id=99999,
            author=FakeAuthor(id=3),
            reactions=[FakeReaction("👍", user_ids=[2])],
        )
        src._fetch_message = AsyncMock(return_value=msg)
        payload = FakePayload(
            guild_id=100, channel_id=300, message_id=99999,
            user_id=2, message_author_id=3,
            emoji=FakeEmoji(name="👍"),
            member=FakeMember(id=2),
        )

        await cog._handle_reaction(payload)

        stored = config._ensure(100)["posted_message_ids"]
        assert len(stored) == DEDUP_CAP
        assert stored[-1] == 99999
        assert stored[0] == 1  # the first id (0) got trimmed


class TestAdminTestPath:
    @pytest.mark.asyncio
    async def test_admin_with_matching_unicode_emoji_triggers_repost(self, bot, config):
        cog = _make_cog(bot, config)
        g, dest, src = _setup_basic(config, bot, enabled=False)  # disabled — admin-test bypasses
        config._ensure(100)["test_emoji"] = {"unicode": "🧪"}

        msg = FakeMessage(
            id=10,
            author=FakeAuthor(id=3),
            content="test message",
            reactions=[],
        )
        src._fetch_message = AsyncMock(return_value=msg)

        admin = FakeMember(id=2, guild_permissions=FakeGuildPerms(administrator=True))
        payload = FakePayload(
            guild_id=100, channel_id=300, message_id=10,
            user_id=2, message_author_id=3,
            emoji=FakeEmoji(name="🧪", id=None),
            member=admin,
        )

        await cog._handle_reaction(payload)

        assert dest._send.await_count == 1
        assert 10 in config._ensure(100)["posted_message_ids"]

    @pytest.mark.asyncio
    async def test_non_admin_with_test_emoji_does_not_bypass(self, bot, config):
        cog = _make_cog(bot, config)
        g, dest, src = _setup_basic(config, bot, enabled=False)
        config._ensure(100)["test_emoji"] = {"unicode": "🧪"}

        msg = FakeMessage(id=10, author=FakeAuthor(id=3))
        src._fetch_message = AsyncMock(return_value=msg)

        non_admin = FakeMember(id=2, guild_permissions=FakeGuildPerms(administrator=False))
        payload = FakePayload(
            guild_id=100, channel_id=300, message_id=10,
            user_id=2, message_author_id=3,
            emoji=FakeEmoji(name="🧪", id=None),
            member=non_admin,
        )

        await cog._handle_reaction(payload)
        # No bypass; falls through to enabled-guard which short-circuits since enabled=False.
        assert dest._send.await_count == 0

    @pytest.mark.asyncio
    async def test_admin_with_wrong_emoji_falls_through_to_normal_path(self, bot, config):
        cog = _make_cog(bot, config)
        g, dest, src = _setup_basic(config, bot, threshold=1)  # enabled, threshold 1
        config._ensure(100)["test_emoji"] = {"unicode": "🧪"}

        msg = FakeMessage(
            id=10,
            author=FakeAuthor(id=3),
            reactions=[FakeReaction("👍", user_ids=[2])],
        )
        src._fetch_message = AsyncMock(return_value=msg)

        admin = FakeMember(id=2, guild_permissions=FakeGuildPerms(administrator=True))
        payload = FakePayload(
            guild_id=100, channel_id=300, message_id=10,
            user_id=2, message_author_id=3,
            emoji=FakeEmoji(name="👍", id=None),  # not the test emoji
            member=admin,
        )

        await cog._handle_reaction(payload)
        # Normal path: 1 reactor >= threshold 1 → repost.
        assert dest._send.await_count == 1

    @pytest.mark.asyncio
    async def test_admin_test_bypasses_poster_self(self, bot, config):
        cog = _make_cog(bot, config)
        g, dest, src = _setup_basic(config, bot)
        config._ensure(100)["test_emoji"] = {"unicode": "🧪"}

        msg = FakeMessage(id=10, author=FakeAuthor(id=2))  # admin == poster
        src._fetch_message = AsyncMock(return_value=msg)

        admin = FakeMember(id=2, guild_permissions=FakeGuildPerms(administrator=True))
        payload = FakePayload(
            guild_id=100, channel_id=300, message_id=10,
            user_id=2, message_author_id=2,  # reacting to own message
            emoji=FakeEmoji(name="🧪", id=None),
            member=admin,
        )

        await cog._handle_reaction(payload)
        assert dest._send.await_count == 1

    @pytest.mark.asyncio
    async def test_admin_test_inside_destination_channel_still_blocked(self, bot, config):
        cog = _make_cog(bot, config)
        g, dest, src = _setup_basic(config, bot)
        config._ensure(100)["test_emoji"] = {"unicode": "🧪"}

        admin = FakeMember(id=2, guild_permissions=FakeGuildPerms(administrator=True))
        payload = FakePayload(
            guild_id=100, channel_id=dest.id,  # in destination
            message_id=10, user_id=2, message_author_id=3,
            emoji=FakeEmoji(name="🧪", id=None),
            member=admin,
        )

        await cog._handle_reaction(payload)
        assert dest._send.await_count == 0


class TestListenerFiltering:
    # Encodes WHY: the filter only matters if it actually changes repost
    # decisions — a filtered-only reactor must not tip a message over the
    # threshold, while normal reactions must still trigger reposts.

    @pytest.mark.asyncio
    async def test_filtered_only_reactor_does_not_count_toward_threshold(self, bot, config):
        cog = _make_cog(bot, config)
        g, dest, src = _setup_basic(config, bot, threshold=2)
        config._ensure(100)["filtered_emoji"] = [{"unicode": "🤡"}]
        msg = FakeMessage(
            id=10,
            author=FakeAuthor(id=3),
            reactions=[
                FakeReaction("👍", user_ids=[2]),
                FakeReaction("🤡", user_ids=[4]),
            ],
        )
        src._fetch_message = AsyncMock(return_value=msg)
        payload = FakePayload(
            guild_id=100, channel_id=300, message_id=10,
            user_id=4, message_author_id=3,
            emoji=FakeEmoji(name="🤡", id=None),
            member=FakeMember(id=4),
        )

        await cog._handle_reaction(payload)

        # Only user 2 (👍) counts; user 4's 🤡 is filtered → 1 < threshold 2.
        assert dest._send.await_count == 0

    @pytest.mark.asyncio
    async def test_unfiltered_reactions_still_trigger_repost(self, bot, config):
        cog = _make_cog(bot, config)
        g, dest, src = _setup_basic(config, bot, threshold=2)
        config._ensure(100)["filtered_emoji"] = [{"unicode": "🤡"}]
        msg = FakeMessage(
            id=10,
            author=FakeAuthor(id=3),
            reactions=[FakeReaction("👍", user_ids=[2, 4])],
        )
        src._fetch_message = AsyncMock(return_value=msg)
        payload = FakePayload(
            guild_id=100, channel_id=300, message_id=10,
            user_id=4, message_author_id=3,
            emoji=FakeEmoji(name="👍", id=None),
            member=FakeMember(id=4),
        )

        await cog._handle_reaction(payload)

        # Both 👍 reactors count → 2 >= threshold → repost happens.
        assert dest._send.await_count == 1
