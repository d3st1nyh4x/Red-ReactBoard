"""Pure helpers for ReactionBoard. No Discord I/O, no Red Config."""
from __future__ import annotations

from typing import Any, Optional

import discord


def matches_test_emoji(payload_emoji: Any, cfg: Optional[dict]) -> bool:
    """True iff a raw reaction emoji matches the configured admin-test emoji.

    `payload_emoji` is duck-typed: it needs `.name` (str) and `.id` (Optional[int]).
    `cfg` is None (disabled), {"id": int} (custom guild emoji), or
    {"unicode": str} (unicode grapheme). The string comparison is exact bytes
    so multi-codepoint clusters work.
    """
    if cfg is None:
        return False
    if cfg.get("id") is not None:
        return payload_emoji.id == cfg["id"]
    if cfg.get("unicode") is not None:
        return payload_emoji.id is None and payload_emoji.name == cfg["unicode"]
    return False


def is_filtered_emoji(reaction_emoji: Any, filtered: Optional[list]) -> bool:
    """True iff a reaction's emoji is in the filtered list.

    `reaction_emoji` is discord's Reaction.emoji: a bare `str` for a unicode
    emoji, or an object with `.id` / `.name` for a custom emoji. `filtered` is
    a list of {"id": int} | {"unicode": str} dicts (None / empty -> no match).
    Custom emoji match by id (survives renames); unicode emoji match by the
    exact grapheme string.
    """
    if not filtered:
        return False
    emoji_id = getattr(reaction_emoji, "id", None)
    if emoji_id is not None:
        return any(entry.get("id") == emoji_id for entry in filtered)
    if isinstance(reaction_emoji, str):
        name = reaction_emoji
    else:
        name = getattr(reaction_emoji, "name", None)
    if name is None:
        return False
    return any(entry.get("unicode") == name for entry in filtered)


def format_filtered_emoji(filtered: Optional[list], guild: Any = None) -> str:
    """Render the filter list for command feedback and the status embed.

    Custom emoji are resolved against `guild` and rendered via the live
    emoji's own mention (`<:name:id>`, or `<a:name:id>` when animated) — the
    stored id alone is not a renderable mention. A custom emoji that can't be
    resolved (deleted, or no guild given) shows a plain text label instead.
    Unicode emoji render as the grapheme itself. An empty / None list renders
    as the word "none".
    """
    if not filtered:
        return "none"
    parts = []
    for entry in filtered:
        emoji_id = entry.get("id")
        if emoji_id is not None:
            emoji = discord.utils.get(guild.emojis, id=emoji_id) if guild is not None else None
            parts.append(str(emoji) if emoji is not None else f"(unknown emoji {emoji_id})")
        else:
            parts.append(entry.get("unicode", "?"))
    return " ".join(parts)


async def count_unique_reactors(message: Any, filtered_emoji: Optional[list] = None) -> int:
    """Count distinct non-poster non-bot users reacting to a message.

    Iterates every reaction's user list; one user reacting with multiple
    different emoji counts once. Reactions whose emoji appears in
    `filtered_emoji` are skipped, so a user who reacted only with filtered
    emoji does not count toward the total.
    """
    reactors: set[int] = set()
    poster_id = message.author.id
    for reaction in message.reactions:
        if is_filtered_emoji(reaction.emoji, filtered_emoji):
            continue
        async for user in reaction.users():
            if user.id != poster_id and not user.bot:
                reactors.add(user.id)
    return len(reactors)


DEDUP_CAP = 500


def trim_dedup_list(ids: list[int]) -> list[int]:
    """Return a list capped at DEDUP_CAP, keeping the most-recent entries.

    Does not mutate the input.
    """
    if len(ids) <= DEDUP_CAP:
        return list(ids)
    return list(ids[-DEDUP_CAP:])


_MAX_DESC_LEN = 2000


def build_repost_embed(message: Any) -> discord.Embed:
    """Construct the gold embed posted to the destination channel.

    Pure-ish: only depends on discord.Embed and primitive fields off `message`.
    """
    embed = discord.Embed(color=discord.Color.gold())
    embed.set_author(
        name=message.author.display_name,
        icon_url=message.author.display_avatar.url,
    )

    content = message.content or ""
    if content:
        if len(content) > _MAX_DESC_LEN:
            content = content[: _MAX_DESC_LEN - 1] + "…"
        embed.description = content

    for att in message.attachments:
        ct = (getattr(att, "content_type", None) or "")
        if ct.startswith("image/"):
            embed.set_image(url=att.url)
            break

    embed.add_field(
        name="Original",
        value=f"[Jump →]({message.jump_url})",
        inline=False,
    )

    embed.timestamp = message.created_at
    return embed
