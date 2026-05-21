"""Tests for [p]reactionboard commands."""
from __future__ import annotations

from unittest.mock import AsyncMock, MagicMock

import pytest

from tests.conftest import FakeBot, FakeChannel, FakeConfig, FakeEmoji, FakeGuild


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

    @pytest.mark.asyncio
    async def test_status_shows_filtered_emoji(self, bot, config):
        # The status embed must surface the filter so admins can see and
        # audit which emoji are excluded from the count.
        cog = _make_cog(bot, config)
        dest = FakeChannel(id=200)
        g = FakeGuild(100, channels={200: dest})
        bot.add_guild(g)
        gcfg = config._ensure(100)
        gcfg["destination_channel_id"] = 200
        gcfg["filtered_emoji"] = [{"unicode": "🤡"}]
        ctx = _ctx(g, FakeChannel(id=1))
        await cog.reactionboard_status.callback(cog, ctx)
        embed = ctx.send.await_args.kwargs["embed"]
        field = next(f for f in embed.fields if f.name == "Filtered emoji")
        assert "🤡" in field.value

    @pytest.mark.asyncio
    async def test_status_renders_custom_filtered_emoji_as_mention(self, bot, config):
        # A custom filtered emoji must render as its real mention in status,
        # not as a placeholder — admins need to recognise which emoji it is.
        cog = _make_cog(bot, config)
        dest = FakeChannel(id=200)
        g = FakeGuild(100, channels={200: dest})
        g.emojis = [FakeEmoji(name="party", id=777)]
        bot.add_guild(g)
        gcfg = config._ensure(100)
        gcfg["destination_channel_id"] = 200
        gcfg["filtered_emoji"] = [{"id": 777}]
        ctx = _ctx(g, FakeChannel(id=1))
        await cog.reactionboard_status.callback(cog, ctx)
        embed = ctx.send.await_args.kwargs["embed"]
        field = next(f for f in embed.fields if f.name == "Filtered emoji")
        assert field.value == "<:party:777>"

    @pytest.mark.asyncio
    async def test_status_renders_custom_test_emoji_as_mention(self, bot, config):
        # The admin-test emoji shares the filter emoji's rendering need: a
        # custom test emoji must show its real mention resolved from the
        # guild, not a hardcoded placeholder name.
        cog = _make_cog(bot, config)
        dest = FakeChannel(id=200)
        g = FakeGuild(100, channels={200: dest})
        g.emojis = [FakeEmoji(name="lab", id=888)]
        bot.add_guild(g)
        gcfg = config._ensure(100)
        gcfg["destination_channel_id"] = 200
        gcfg["test_emoji"] = {"id": 888}
        ctx = _ctx(g, FakeChannel(id=1))
        await cog.reactionboard_status.callback(cog, ctx)
        embed = ctx.send.await_args.kwargs["embed"]
        field = next(f for f in embed.fields if f.name == "Admin test emoji")
        assert field.value == "<:lab:888>"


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


class TestTestCommand:
    @pytest.mark.asyncio
    async def test_no_arg_disables_test_trigger(self, bot, config):
        cog = _make_cog(bot, config)
        g = FakeGuild(100)
        config._ensure(100)["test_emoji"] = {"unicode": "🧪"}
        ctx = _ctx(g, FakeChannel(id=1))
        await cog.reactionboard_test.callback(cog, ctx, emoji=None)
        assert config._ensure(100)["test_emoji"] is None
        assert "disabled" in ctx.send.await_args.args[0].lower()

    @pytest.mark.asyncio
    async def test_unicode_emoji_accepted(self, bot, config):
        cog = _make_cog(bot, config)
        g = FakeGuild(100)
        ctx = _ctx(g, FakeChannel(id=1))
        await cog.reactionboard_test.callback(cog, ctx, emoji="🔥")
        assert config._ensure(100)["test_emoji"] == {"unicode": "🔥"}

    @pytest.mark.asyncio
    async def test_unicode_flag_emoji_accepted(self, bot, config):
        cog = _make_cog(bot, config)
        g = FakeGuild(100)
        ctx = _ctx(g, FakeChannel(id=1))
        await cog.reactionboard_test.callback(cog, ctx, emoji="🇺🇸")
        assert config._ensure(100)["test_emoji"] == {"unicode": "🇺🇸"}

    @pytest.mark.asyncio
    async def test_plain_ascii_rejected(self, bot, config):
        cog = _make_cog(bot, config)
        g = FakeGuild(100)
        ctx = _ctx(g, FakeChannel(id=1))
        await cog.reactionboard_test.callback(cog, ctx, emoji="x")
        assert config._ensure(100)["test_emoji"] is None
        assert "❌" in ctx.send.await_args.args[0]

    @pytest.mark.asyncio
    async def test_shortcode_form_rejected(self, bot, config):
        cog = _make_cog(bot, config)
        g = FakeGuild(100)
        ctx = _ctx(g, FakeChannel(id=1))
        await cog.reactionboard_test.callback(cog, ctx, emoji=":blah:")
        assert config._ensure(100)["test_emoji"] is None

    @pytest.mark.asyncio
    async def test_custom_guild_emoji_accepted(self, bot, config):
        import discord
        from unittest.mock import MagicMock
        cog = _make_cog(bot, config)
        g = FakeGuild(100)
        ctx = _ctx(g, FakeChannel(id=1))
        from reactionboard.reactionboard import _parse_test_emoji_arg
        emoji_obj = MagicMock(spec=discord.Emoji)
        emoji_obj.id = 12345
        emoji_obj.guild_id = 100
        async def fake_convert(*args, **kwargs):
            return emoji_obj
        result, error = await _parse_test_emoji_arg(ctx, "<:cool:12345>", _convert=fake_convert)
        assert error is None
        assert result == {"id": 12345}

    @pytest.mark.asyncio
    async def test_custom_emoji_from_other_guild_rejected(self, bot, config):
        import discord
        from unittest.mock import MagicMock
        from reactionboard.reactionboard import _parse_test_emoji_arg
        g = FakeGuild(100)
        ctx = _ctx(g, FakeChannel(id=1))
        foreign = MagicMock(spec=discord.Emoji)
        foreign.id = 99999
        foreign.guild_id = 777
        async def fake_convert(*args, **kwargs):
            return foreign
        result, error = await _parse_test_emoji_arg(ctx, "<:foreign:99999>", _convert=fake_convert)
        assert result is None
        assert error is not None
        assert "this server" in error.lower()


class TestFilterCommand:
    @pytest.mark.asyncio
    async def test_adds_emoji_to_empty_filter_list(self, bot, config):
        cog = _make_cog(bot, config)
        g = FakeGuild(100)
        ctx = _ctx(g, FakeChannel(id=1))
        await cog.reactionboard_filter.callback(cog, ctx, emoji="🤡")
        assert config._ensure(100)["filtered_emoji"] == [{"unicode": "🤡"}]
        sent = ctx.send.await_args.args[0]
        assert "Added" in sent and "🤡" in sent

    @pytest.mark.asyncio
    async def test_toggling_an_existing_emoji_removes_it(self, bot, config):
        # filter is a toggle: the same emoji twice means add then remove.
        cog = _make_cog(bot, config)
        g = FakeGuild(100)
        config._ensure(100)["filtered_emoji"] = [{"unicode": "🤡"}]
        ctx = _ctx(g, FakeChannel(id=1))
        await cog.reactionboard_filter.callback(cog, ctx, emoji="🤡")
        assert config._ensure(100)["filtered_emoji"] == []
        assert "Removed" in ctx.send.await_args.args[0]

    @pytest.mark.asyncio
    async def test_no_argument_lists_without_mutating(self, bot, config):
        cog = _make_cog(bot, config)
        g = FakeGuild(100)
        config._ensure(100)["filtered_emoji"] = [{"unicode": "🤡"}]
        ctx = _ctx(g, FakeChannel(id=1))
        await cog.reactionboard_filter.callback(cog, ctx, emoji=None)
        # listing must not change state
        assert config._ensure(100)["filtered_emoji"] == [{"unicode": "🤡"}]
        assert "🤡" in ctx.send.await_args.args[0]

    @pytest.mark.asyncio
    async def test_no_argument_empty_list_reads_as_none(self, bot, config):
        cog = _make_cog(bot, config)
        g = FakeGuild(100)
        ctx = _ctx(g, FakeChannel(id=1))
        await cog.reactionboard_filter.callback(cog, ctx, emoji=None)
        assert "none" in ctx.send.await_args.args[0].lower()

    @pytest.mark.asyncio
    async def test_invalid_emoji_rejected_without_state_change(self, bot, config):
        # Reuses the test-emoji parser: plain ASCII is not an emoji.
        cog = _make_cog(bot, config)
        g = FakeGuild(100)
        ctx = _ctx(g, FakeChannel(id=1))
        await cog.reactionboard_filter.callback(cog, ctx, emoji="x")
        assert config._ensure(100)["filtered_emoji"] == []
        assert "❌" in ctx.send.await_args.args[0]

    @pytest.mark.asyncio
    async def test_adding_when_list_is_full_is_rejected(self, bot, config):
        # The cap bounds Config growth; a full list must refuse new emoji.
        from reactionboard.reactionboard import _MAX_FILTERED_EMOJI
        cog = _make_cog(bot, config)
        g = FakeGuild(100)
        full = [{"unicode": chr(0x1F600 + i)} for i in range(_MAX_FILTERED_EMOJI)]
        config._ensure(100)["filtered_emoji"] = full
        ctx = _ctx(g, FakeChannel(id=1))
        await cog.reactionboard_filter.callback(cog, ctx, emoji="🤡")
        stored = config._ensure(100)["filtered_emoji"]
        assert len(stored) == _MAX_FILTERED_EMOJI
        assert {"unicode": "🤡"} not in stored
        assert "full" in ctx.send.await_args.args[0].lower()

    @pytest.mark.asyncio
    async def test_removing_when_list_is_full_still_works(self, bot, config):
        # Toggling an already-filtered emoji off is never blocked by the cap.
        from reactionboard.reactionboard import _MAX_FILTERED_EMOJI
        cog = _make_cog(bot, config)
        g = FakeGuild(100)
        full = [{"unicode": chr(0x1F600 + i)} for i in range(_MAX_FILTERED_EMOJI - 1)]
        full.append({"unicode": "🤡"})
        config._ensure(100)["filtered_emoji"] = full
        ctx = _ctx(g, FakeChannel(id=1))
        await cog.reactionboard_filter.callback(cog, ctx, emoji="🤡")
        assert len(config._ensure(100)["filtered_emoji"]) == _MAX_FILTERED_EMOJI - 1
        assert "Removed" in ctx.send.await_args.args[0]

    @pytest.mark.asyncio
    async def test_no_argument_lists_custom_emoji_as_mention(self, bot, config):
        # Listing must render a custom filtered emoji as its real mention,
        # resolved from the guild — not as a placeholder.
        cog = _make_cog(bot, config)
        g = FakeGuild(100)
        g.emojis = [FakeEmoji(name="party", id=777)]
        config._ensure(100)["filtered_emoji"] = [{"id": 777}]
        ctx = _ctx(g, FakeChannel(id=1))
        await cog.reactionboard_filter.callback(cog, ctx, emoji=None)
        assert "<:party:777>" in ctx.send.await_args.args[0]
