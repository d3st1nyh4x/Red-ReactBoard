"""Tests for ReactionBoard pure helpers."""
from __future__ import annotations

import pytest

from reactionboard._helpers import matches_test_emoji
from tests.conftest import FakeEmoji


# Encodes WHY: admin-test should only fire when the reaction emoji exactly
# matches the configured emoji — otherwise admins couldn't safely set the
# trigger to something rare without false positives.

class TestMatchesTestEmoji:
    def test_returns_false_when_config_is_none(self):
        # When admin-test is disabled, no reaction should match.
        assert matches_test_emoji(FakeEmoji(name="🔥"), None) is False

    def test_matches_custom_emoji_by_id(self):
        # Custom emoji are identified by ID across renames; matching on ID
        # is correct.
        assert matches_test_emoji(FakeEmoji(name="cool", id=12345), {"id": 12345}) is True

    def test_rejects_custom_emoji_with_different_id(self):
        assert matches_test_emoji(FakeEmoji(name="cool", id=99999), {"id": 12345}) is False

    def test_matches_unicode_emoji_exactly(self):
        # Discord delivers the literal unicode grapheme as .name with id=None;
        # byte-exact comparison handles multi-codepoint clusters (flags, ZWJ).
        assert matches_test_emoji(FakeEmoji(name="🔥", id=None), {"unicode": "🔥"}) is True

    def test_rejects_unicode_emoji_with_different_codepoint(self):
        assert matches_test_emoji(FakeEmoji(name="🎉", id=None), {"unicode": "🔥"}) is False

    def test_rejects_custom_emoji_when_config_is_unicode(self):
        # An emoji with an id is custom; can't match a unicode config.
        assert matches_test_emoji(FakeEmoji(name="x", id=42), {"unicode": "🔥"}) is False

    def test_rejects_unicode_emoji_when_config_is_custom(self):
        assert matches_test_emoji(FakeEmoji(name="🔥", id=None), {"id": 42}) is False

    def test_handles_unicode_flag_emoji(self):
        # Flag emoji like 🇺🇸 are two regional indicator codepoints; the byte
        # comparison must treat the whole grapheme as one string.
        flag = "🇺🇸"
        assert matches_test_emoji(FakeEmoji(name=flag, id=None), {"unicode": flag}) is True


from reactionboard._helpers import count_unique_reactors
from tests.conftest import FakeAuthor, FakeMessage, FakeReaction


# Encodes WHY: the threshold is the number of *humans other than the poster*
# who reacted. The poster signaling their own message and bot users padding
# counts would both undermine the "this message earned attention" signal.

class TestCountUniqueReactors:
    @pytest.mark.asyncio
    async def test_counts_distinct_non_poster_non_bot_users(self):
        author = FakeAuthor(id=1)
        msg = FakeMessage(
            id=10,
            author=author,
            reactions=[
                FakeReaction("👍", user_ids=[2, 3, 4]),
                FakeReaction("❤️", user_ids=[2, 5]),
            ],
        )
        # 2, 3, 4, 5 = 4 distinct non-poster users
        assert await count_unique_reactors(msg) == 4

    @pytest.mark.asyncio
    async def test_excludes_poster_self_reaction(self):
        author = FakeAuthor(id=1)
        msg = FakeMessage(
            id=10,
            author=author,
            reactions=[FakeReaction("👍", user_ids=[1, 2, 3])],
        )
        # poster (1) is excluded
        assert await count_unique_reactors(msg) == 2

    @pytest.mark.asyncio
    async def test_excludes_bot_reactors(self):
        author = FakeAuthor(id=1)
        msg = FakeMessage(
            id=10,
            author=author,
            reactions=[
                FakeReaction(
                    "👍",
                    user_ids=[2, 3, 999],
                    user_is_bot={999: True},
                ),
            ],
        )
        # 999 is a bot
        assert await count_unique_reactors(msg) == 2

    @pytest.mark.asyncio
    async def test_returns_zero_when_no_reactions(self):
        author = FakeAuthor(id=1)
        msg = FakeMessage(id=10, author=author, reactions=[])
        assert await count_unique_reactors(msg) == 0

    @pytest.mark.asyncio
    async def test_counts_same_user_across_emoji_once(self):
        author = FakeAuthor(id=1)
        msg = FakeMessage(
            id=10,
            author=author,
            reactions=[
                FakeReaction("👍", user_ids=[2]),
                FakeReaction("❤️", user_ids=[2]),
                FakeReaction("🎉", user_ids=[2]),
            ],
        )
        # one human reacting with three emoji counts as 1
        assert await count_unique_reactors(msg) == 1


from reactionboard._helpers import DEDUP_CAP, trim_dedup_list


# Encodes WHY: the dedup list lives in Red Config and grows on every repost.
# Capping prevents Config bloat across years of bot uptime; trimming from
# the front keeps the most-recent entries (the ones most likely to receive
# stragglers of reactions).

class TestTrimDedupList:
    def test_passthrough_below_cap(self):
        ids = [1, 2, 3]
        assert trim_dedup_list(ids) == [1, 2, 3]

    def test_trims_from_front_when_over_cap(self):
        ids = list(range(DEDUP_CAP + 5))
        trimmed = trim_dedup_list(ids)
        assert len(trimmed) == DEDUP_CAP
        # the first 5 should be dropped, last DEDUP_CAP kept
        assert trimmed[0] == 5
        assert trimmed[-1] == DEDUP_CAP + 4

    def test_exact_cap_is_untouched(self):
        ids = list(range(DEDUP_CAP))
        assert trim_dedup_list(ids) == ids

    def test_empty_list(self):
        assert trim_dedup_list([]) == []

    def test_does_not_mutate_input(self):
        ids = list(range(DEDUP_CAP + 3))
        original = list(ids)
        _ = trim_dedup_list(ids)
        assert ids == original
