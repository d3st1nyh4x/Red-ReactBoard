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
