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
