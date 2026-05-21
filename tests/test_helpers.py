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


from reactionboard._helpers import build_repost_embed


# Encodes WHY: the embed is the only artifact end-users see; its structure
# is the cog's UX. Tests pin the contract: author, content, image, jump link.
# Renaming or re-adding a field silently would break the look users expect.

class TestBuildRepostEmbed:
    def _msg(self, content="hello world", attachments=None):
        return FakeMessage(
            id=42,
            author=FakeAuthor(id=1, display_name="alice"),
            content=content,
            attachments=attachments or [],
            jump_url="https://discord.com/channels/100/200/42",
        )

    def test_sets_author_name_and_avatar(self):
        msg = self._msg()
        embed = build_repost_embed(msg)
        assert embed.author.name == "alice"
        assert embed.author.icon_url == "https://example.test/avatar/1.png"

    def test_description_is_message_content(self):
        msg = self._msg(content="hello world")
        embed = build_repost_embed(msg)
        assert embed.description == "hello world"

    def test_truncates_long_content_to_2000_chars(self):
        long = "x" * 2500
        msg = self._msg(content=long)
        embed = build_repost_embed(msg)
        assert len(embed.description) == 2000
        assert embed.description.endswith("…")

    def test_empty_content_yields_no_description(self):
        msg = self._msg(content="")
        embed = build_repost_embed(msg)
        # discord.Embed represents missing description as a sentinel; check via str
        assert embed.description in (None, "")

    def test_first_image_attachment_used_as_embed_image(self):
        from tests.conftest import FakeAttachment
        msg = self._msg(
            attachments=[
                FakeAttachment(url="https://cdn/text.txt", content_type="text/plain"),
                FakeAttachment(url="https://cdn/photo.png", content_type="image/png"),
                FakeAttachment(url="https://cdn/other.png", content_type="image/png"),
            ]
        )
        embed = build_repost_embed(msg)
        assert embed.image.url == "https://cdn/photo.png"

    def test_no_image_attachment_means_no_embed_image(self):
        from tests.conftest import FakeAttachment
        msg = self._msg(
            attachments=[FakeAttachment(url="https://cdn/text.txt", content_type="text/plain")]
        )
        embed = build_repost_embed(msg)
        # discord.Embed.image returns a sentinel when unset; url attr is None / empty
        assert getattr(embed.image, "url", None) in (None, "")

    def test_only_field_is_original_jump(self):
        msg = self._msg()
        embed = build_repost_embed(msg)
        fields = {f.name: f.value for f in embed.fields}
        assert set(fields.keys()) == {"Original"}
        assert "Jump" in fields["Original"]
        assert "https://discord.com/channels/100/200/42" in fields["Original"]

    def test_color_is_gold(self):
        import discord
        msg = self._msg()
        embed = build_repost_embed(msg)
        assert embed.color == discord.Color.gold()

    def test_timestamp_matches_message(self):
        msg = self._msg()
        embed = build_repost_embed(msg)
        assert embed.timestamp == msg.created_at


from reactionboard._helpers import is_filtered_emoji


# Encodes WHY: filtered emoji must be dropped from the reactor count, so the
# match has to work for both shapes discord delivers as Reaction.emoji — a
# bare str for unicode emoji, an object with .id for custom emoji. Matching
# custom emoji by id (not name) keeps the filter stable across emoji renames.

class TestIsFilteredEmoji:
    def test_returns_false_when_filter_list_empty(self):
        # No filter configured → nothing is ever filtered.
        assert is_filtered_emoji("👍", []) is False
        assert is_filtered_emoji("👍", None) is False

    def test_matches_custom_emoji_by_id(self):
        assert is_filtered_emoji(FakeEmoji(name="cool", id=123), [{"id": 123}]) is True

    def test_rejects_custom_emoji_with_different_id(self):
        assert is_filtered_emoji(FakeEmoji(name="cool", id=999), [{"id": 123}]) is False

    def test_matches_unicode_emoji_given_a_str(self):
        # discord delivers Reaction.emoji as a bare str for unicode emoji.
        assert is_filtered_emoji("🎉", [{"unicode": "🎉"}]) is True

    def test_matches_unicode_emoji_given_an_object(self):
        # PartialEmoji form: an object with .name set and .id None.
        assert is_filtered_emoji(FakeEmoji(name="🎉", id=None), [{"unicode": "🎉"}]) is True

    def test_rejects_unicode_emoji_not_in_list(self):
        assert is_filtered_emoji("🔥", [{"unicode": "🎉"}]) is False

    def test_matches_against_a_mixed_longer_list(self):
        flist = [{"unicode": "🎉"}, {"id": 123}, {"unicode": "🔥"}]
        assert is_filtered_emoji("🔥", flist) is True
        assert is_filtered_emoji(FakeEmoji(name="x", id=123), flist) is True
        assert is_filtered_emoji("👍", flist) is False


from reactionboard._helpers import format_filtered_emoji
from tests.conftest import FakeGuild


# Encodes WHY: this string is shown in command feedback and the status embed.
# A custom emoji must render as a real, resolvable mention — Discord shows the
# bare `:name:` text (or nothing) for a mention with the wrong name or a
# missing animated flag. An empty list must read as the word "none".

class TestFormatFilteredEmoji:
    def test_empty_list_renders_none(self):
        assert format_filtered_emoji([]) == "none"
        assert format_filtered_emoji(None) == "none"

    def test_unicode_entry_renders_as_the_char(self):
        assert format_filtered_emoji([{"unicode": "🎉"}]) == "🎉"

    def test_custom_entry_renders_resolved_mention(self):
        # The stored id alone is not renderable; the emoji must be resolved
        # from the guild so its real name goes into the mention.
        guild = FakeGuild(1)
        guild.emojis = [FakeEmoji(name="party", id=123)]
        assert format_filtered_emoji([{"id": 123}], guild) == "<:party:123>"

    def test_animated_custom_entry_renders_with_a_prefix(self):
        # Animated custom emoji need the `<a:...>` form — a `<:...>` mention
        # for an animated emoji does not render. This is the bug case.
        guild = FakeGuild(1)
        guild.emojis = [FakeEmoji(name="dance", id=456, animated=True)]
        assert format_filtered_emoji([{"id": 456}], guild) == "<a:dance:456>"

    def test_unresolvable_custom_entry_falls_back_to_label(self):
        # An emoji deleted from the guild can't render; show a plain label
        # with the id rather than a broken mention.
        guild = FakeGuild(1)  # no emojis registered
        out = format_filtered_emoji([{"id": 789}], guild)
        assert "789" in out
        assert "<:" not in out and "<a:" not in out

    def test_mixed_list_joined_by_spaces(self):
        guild = FakeGuild(1)
        guild.emojis = [FakeEmoji(name="party", id=123)]
        assert format_filtered_emoji([{"unicode": "🎉"}, {"id": 123}], guild) == "🎉 <:party:123>"


# Encodes WHY: filtered emoji must not inflate the reactor count. A user whose
# only reaction is a filtered emoji must not push a message toward the
# threshold; but a user who also used a normal emoji still earned a count.

class TestCountUniqueReactorsWithFilter:
    @pytest.mark.asyncio
    async def test_reactor_using_only_filtered_emoji_is_dropped(self):
        msg = FakeMessage(
            id=10,
            author=FakeAuthor(id=1),
            reactions=[
                FakeReaction("👍", user_ids=[2, 3]),
                FakeReaction("🤡", user_ids=[4]),
            ],
        )
        # 🤡 is filtered → user 4 (only reacted with 🤡) drops; 2 and 3 stay.
        assert await count_unique_reactors(msg, [{"unicode": "🤡"}]) == 2

    @pytest.mark.asyncio
    async def test_reactor_using_filtered_and_normal_emoji_still_counts(self):
        msg = FakeMessage(
            id=10,
            author=FakeAuthor(id=1),
            reactions=[
                FakeReaction("👍", user_ids=[2]),
                FakeReaction("🤡", user_ids=[2]),
            ],
        )
        # user 2 reacted with both; the non-filtered 👍 keeps them counted.
        assert await count_unique_reactors(msg, [{"unicode": "🤡"}]) == 1

    @pytest.mark.asyncio
    async def test_omitting_filter_arg_counts_everyone(self):
        msg = FakeMessage(
            id=10,
            author=FakeAuthor(id=1),
            reactions=[FakeReaction("🤡", user_ids=[2, 3])],
        )
        # No filter passed → backward-compatible: every reactor counts.
        assert await count_unique_reactors(msg) == 2
