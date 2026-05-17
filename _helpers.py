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


async def count_unique_reactors(message: Any) -> int:
    """Count distinct non-poster non-bot users reacting to a message.

    Iterates every reaction's user list; one user reacting with multiple
    different emoji counts once.
    """
    reactors: set[int] = set()
    poster_id = message.author.id
    for reaction in message.reactions:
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
