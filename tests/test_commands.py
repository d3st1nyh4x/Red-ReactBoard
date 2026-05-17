"""Tests for [p]reactionboard commands."""
from __future__ import annotations

from unittest.mock import AsyncMock, MagicMock

import pytest

from tests.conftest import FakeBot, FakeChannel, FakeConfig, FakeGuild


def _make_cog(bot, config):
    from reactionboard.reactionboard import ReactionBoard
    cog = ReactionBoard.__new__(ReactionBoard)
    cog.bot = bot
    cog.config = config
    cog._message_locks = {}
    cog._lock_refcounts = {}
    return cog


def _ctx(guild, channel, send=None):
    ctx = MagicMock()
    ctx.guild = guild
    ctx.channel = channel
    ctx.send = send or AsyncMock()
    return ctx


class TestThresholdCommand:
    @pytest.mark.asyncio
    async def test_valid_threshold_saved(self, bot, config):
        cog = _make_cog(bot, config)
        g = FakeGuild(100)
        ctx = _ctx(g, FakeChannel(id=1))
        await cog.reactionboard_threshold.callback(cog, ctx, 7)
        assert config._ensure(100)["threshold"] == 7
        ctx.send.assert_awaited_once()
        assert "7" in ctx.send.await_args.args[0]

    @pytest.mark.asyncio
    @pytest.mark.parametrize("bad", [1, 0, -1, 101, 1000])
    async def test_out_of_range_threshold_rejected(self, bot, config, bad):
        cog = _make_cog(bot, config)
        g = FakeGuild(100)
        ctx = _ctx(g, FakeChannel(id=1))
        await cog.reactionboard_threshold.callback(cog, ctx, bad)
        # threshold stayed at default
        assert config._ensure(100)["threshold"] == 5
        # error mentions bounds
        sent = ctx.send.await_args.args[0]
        assert "2" in sent and "100" in sent


class TestToggleCommand:
    @pytest.mark.asyncio
    async def test_toggle_on_without_destination_is_blocked(self, bot, config):
        cog = _make_cog(bot, config)
        g = FakeGuild(100)
        ctx = _ctx(g, FakeChannel(id=1))
        await cog.reactionboard_toggle.callback(cog, ctx)
        assert config._ensure(100)["enabled"] is False
        ctx.send.assert_awaited_once()
        assert "destination" in ctx.send.await_args.args[0].lower()

    @pytest.mark.asyncio
    async def test_toggle_on_with_destination_enables(self, bot, config):
        cog = _make_cog(bot, config)
        dest = FakeChannel(id=200)
        g = FakeGuild(100, channels={200: dest})
        bot.add_guild(g)
        config._ensure(100)["destination_channel_id"] = 200
        ctx = _ctx(g, FakeChannel(id=1))
        await cog.reactionboard_toggle.callback(cog, ctx)
        assert config._ensure(100)["enabled"] is True

    @pytest.mark.asyncio
    async def test_toggle_off_disables(self, bot, config):
        cog = _make_cog(bot, config)
        dest = FakeChannel(id=200)
        g = FakeGuild(100, channels={200: dest})
        bot.add_guild(g)
        config._ensure(100)["destination_channel_id"] = 200
        config._ensure(100)["enabled"] = True
        ctx = _ctx(g, FakeChannel(id=1))
        await cog.reactionboard_toggle.callback(cog, ctx)
        assert config._ensure(100)["enabled"] is False

    @pytest.mark.asyncio
    async def test_toggle_on_with_destination_gone_is_blocked(self, bot, config):
        cog = _make_cog(bot, config)
        g = FakeGuild(100)  # no channel 200 anymore
        bot.add_guild(g)
        config._ensure(100)["destination_channel_id"] = 200
        ctx = _ctx(g, FakeChannel(id=1))
        await cog.reactionboard_toggle.callback(cog, ctx)
        assert config._ensure(100)["enabled"] is False


class TestStatusCommand:
    @pytest.mark.asyncio
    async def test_status_includes_enabled_threshold_destination(self, bot, config):
        cog = _make_cog(bot, config)
        dest = FakeChannel(id=200)
        g = FakeGuild(100, channels={200: dest})
        bot.add_guild(g)
        gcfg = config._ensure(100)
        gcfg["enabled"] = True
        gcfg["destination_channel_id"] = 200
        gcfg["threshold"] = 7
        ctx = _ctx(g, FakeChannel(id=1))
        await cog.reactionboard_status.callback(cog, ctx)
        kwargs = ctx.send.await_args.kwargs
        assert "embed" in kwargs
        embed = kwargs["embed"]
        text = "\n".join(f.value for f in embed.fields)
        assert "<#200>" in text
        assert "7" in text


class TestChannelCommand:
    @pytest.mark.asyncio
    async def test_sets_destination_to_current_channel(self, bot, config):
        cog = _make_cog(bot, config)
        g = FakeGuild(100)
        bot.add_guild(g)
        chan = FakeChannel(id=555)
        g._channels[555] = chan
        ctx = _ctx(g, chan)
        await cog.reactionboard_channel.callback(cog, ctx)
        assert config._ensure(100)["destination_channel_id"] == 555
        sent = ctx.send.await_args.args[0]
        assert "✅" in sent

    @pytest.mark.asyncio
    async def test_refuses_when_send_messages_missing(self, bot, config):
        cog = _make_cog(bot, config)
        g = FakeGuild(100)
        bot.add_guild(g)
        chan = FakeChannel(id=555)
        chan._bot_perms = {"send_messages": False, "embed_links": True}
        g._channels[555] = chan
        ctx = _ctx(g, chan)
        await cog.reactionboard_channel.callback(cog, ctx)
        assert config._ensure(100)["destination_channel_id"] is None
        sent = ctx.send.await_args.args[0]
        assert "send_messages" in sent

    @pytest.mark.asyncio
    async def test_refuses_when_embed_links_missing(self, bot, config):
        cog = _make_cog(bot, config)
        g = FakeGuild(100)
        bot.add_guild(g)
        chan = FakeChannel(id=555)
        chan._bot_perms = {"send_messages": True, "embed_links": False}
        g._channels[555] = chan
        ctx = _ctx(g, chan)
        await cog.reactionboard_channel.callback(cog, ctx)
        assert config._ensure(100)["destination_channel_id"] is None
        sent = ctx.send.await_args.args[0]
        assert "embed_links" in sent
