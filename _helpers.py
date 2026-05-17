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
