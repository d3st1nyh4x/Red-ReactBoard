# ReactionBoard

A Red-DiscordBot cog that watches reactions across the server and reposts qualifying messages to a designated channel.

## Install

1. Copy this folder into your Red instance's `cogs/` directory (or add as a custom cog repo).
2. `[p]load reactionboard`

## Commands (admin only)

- `[p]reactionboard channel` — run in the target channel to set the repost destination.
- `[p]reactionboard toggle` — enable/disable monitoring (default off).
- `[p]reactionboard threshold <n>` — set the unique-reactor threshold (2–100, default 5).
- `[p]reactionboard test [emoji]` — when set, an admin reacting with this emoji triggers an instant repost regardless of threshold or other state. Omit to disable.
- `[p]reactionboard filter [emoji]` — toggle an emoji in the reaction-count filter list; reactions with a filtered emoji don't count toward the threshold. Run again with the same emoji to remove it; omit the emoji to list the current filters. The list holds up to 100 emoji; adding more is rejected until you remove one.
- `[p]reactionboard status` — show current configuration.

Alias: `[p]rb`.

## Behavior

- Counts unique reactors per message, excluding the poster and bots.
- Reactions using a filtered emoji (see `filter`) are ignored when counting; a user who reacted only with filtered emoji does not count toward the threshold.
- When the count reaches the threshold, posts an embed to the destination channel with the original author, content, first image attachment, channel mention, reaction count, and a jump link.
- Each message is reposted at most once.
- Reactions in the destination channel are ignored to prevent loops.
- Bot-authored messages are not reposted (organic path); admin-test override can target them.
