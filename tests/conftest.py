"""Test fakes and fixtures for ReactionBoard."""
from __future__ import annotations

import copy
from dataclasses import dataclass, field
from typing import Any, AsyncIterator, Optional
from unittest.mock import AsyncMock, MagicMock

import pytest


# --- Config fake ------------------------------------------------------------


class _GuildField:
    def __init__(self, parent: "_GuildView", key: str):
        self._parent = parent
        self._key = key

    async def __call__(self):
        return self._parent._data[self._key]

    async def set(self, value):
        self._parent._data[self._key] = value


class _GuildView:
    def __init__(self, data: dict):
        # bypass __setattr__ for internal storage
        object.__setattr__(self, "_data", data)

    def __getattr__(self, name: str) -> _GuildField:
        return _GuildField(self, name)


class FakeConfig:
    """Mimics redbot.core.Config.guild(g) access pattern."""

    _DEFAULTS = {
        "enabled": False,
        "destination_channel_id": None,
        "threshold": 5,
        "posted_message_ids": [],
        "test_emoji": None,
        "filtered_emoji": [],
    }

    def __init__(self):
        self._guilds: dict[int, dict] = {}

    def _ensure(self, gid: int) -> dict:
        if gid not in self._guilds:
            self._guilds[gid] = copy.deepcopy(self._DEFAULTS)
        return self._guilds[gid]

    def guild(self, g) -> _GuildView:
        gid = g.id if hasattr(g, "id") else int(g)
        return _GuildView(self._ensure(gid))


# --- Discord-ish fakes ------------------------------------------------------


@dataclass
class FakeEmoji:
    """Mimics discord.PartialEmoji / discord.Emoji enough for our logic."""
    name: Optional[str] = None
    id: Optional[int] = None
    animated: bool = False

    def __str__(self) -> str:
        # Mirror discord.Emoji.__str__ so format_filtered_emoji can render it.
        prefix = "a" if self.animated else ""
        return f"<{prefix}:{self.name}:{self.id}>"


@dataclass
class FakeGuildPerms:
    administrator: bool = False


@dataclass
class FakeMember:
    id: int
    bot: bool = False
    guild_permissions: FakeGuildPerms = field(default_factory=FakeGuildPerms)


@dataclass
class FakeAuthor:
    id: int
    bot: bool = False
    display_name: str = "TestUser"

    @property
    def display_avatar(self):
        m = MagicMock()
        m.url = f"https://example.test/avatar/{self.id}.png"
        return m


@dataclass
class FakeAttachment:
    url: str
    content_type: Optional[str] = None


class FakeReaction:
    def __init__(self, emoji: Any, user_ids: list[int], user_is_bot: dict[int, bool] | None = None):
        self.emoji = emoji
        self._user_ids = user_ids
        self._bot_map = user_is_bot or {}

    def users(self) -> AsyncIterator[Any]:
        bot_map = self._bot_map

        class _Iter:
            def __init__(self, ids):
                self._ids = list(ids)

            def __aiter__(self):
                return self

            async def __anext__(self):
                if not self._ids:
                    raise StopAsyncIteration
                uid = self._ids.pop(0)
                u = MagicMock()
                u.id = uid
                u.bot = bot_map.get(uid, False)
                return u

        return _Iter(self._user_ids)


@dataclass
class FakeMessage:
    id: int
    author: FakeAuthor
    content: str = ""
    attachments: list[FakeAttachment] = field(default_factory=list)
    reactions: list[FakeReaction] = field(default_factory=list)
    jump_url: str = "https://discord.com/channels/1/2/3"

    @property
    def created_at(self):
        # any datetime works; embed builder only forwards it
        import datetime
        return datetime.datetime(2026, 5, 17, 12, 0, 0, tzinfo=datetime.timezone.utc)


@dataclass
class FakePayload:
    """Mimics discord.RawReactionActionEvent for guild MESSAGE_REACTION_ADD."""
    guild_id: Optional[int]
    channel_id: int
    message_id: int
    user_id: int
    message_author_id: Optional[int]
    emoji: FakeEmoji
    member: Optional[FakeMember] = None
    event_type: str = "REACTION_ADD"


@dataclass
class FakeChannel:
    id: int
    name: str = "general"
    mention: str = "<#0>"
    _send: AsyncMock = field(default_factory=lambda: AsyncMock())
    _fetch_message: AsyncMock = field(default_factory=AsyncMock)
    _bot_perms: dict = field(default_factory=lambda: {"send_messages": True, "embed_links": True})

    def __post_init__(self):
        self.mention = f"<#{self.id}>"

    async def send(self, *args, **kwargs):
        return await self._send(*args, **kwargs)

    async def fetch_message(self, mid):
        return await self._fetch_message(mid)

    def permissions_for(self, _member):
        perms = MagicMock()
        perms.send_messages = self._bot_perms["send_messages"]
        perms.embed_links = self._bot_perms["embed_links"]
        return perms


class FakeGuild:
    def __init__(self, gid: int, channels: dict[int, FakeChannel] | None = None, my_id: int = 999):
        self.id = gid
        self._channels = channels or {}
        self.me = MagicMock()
        self.me.id = my_id
        self.emojis: list = []

    def get_channel_or_thread(self, cid: int):
        return self._channels.get(cid)


class FakeBot:
    def __init__(self, my_id: int = 999):
        self.user = MagicMock()
        self.user.id = my_id
        self._guilds: dict[int, FakeGuild] = {}

    def get_guild(self, gid: int) -> Optional[FakeGuild]:
        return self._guilds.get(gid)

    def add_guild(self, g: FakeGuild):
        self._guilds[g.id] = g


# --- Common fixtures --------------------------------------------------------


@pytest.fixture
def bot():
    return FakeBot()


@pytest.fixture
def config():
    return FakeConfig()


@pytest.fixture
def make_guild():
    def _make(gid: int = 100, **kwargs):
        return FakeGuild(gid, **kwargs)

    return _make


@pytest.fixture
def make_channel():
    def _make(cid: int = 200, **kwargs):
        return FakeChannel(id=cid, **kwargs)

    return _make
