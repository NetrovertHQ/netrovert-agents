---
name: follow-signal-lead-mining
description: >-
  Use when finding job, client, partner or sponsor leads from who notable
  accounts just followed (e.g. Big Follow / Fresh Follow alerts from a follow-alert bot),
  or when proving a follow-alert bot makes its owner money.
---
# Follow-signal lead mining

When respected accounts (founders, VCs, ecosystem leads) follow a new account, that account is often freshly funded, about to launch, or hiring. Reach it early, before the crowd. Every win also proves the alert bot works, so it can become a post.

Proof case: the owner spotted a founder the moment a well-known ecosystem lead followed them. That turned into a real pitch conversation.

## Source
- Read the newest dated export from the follow-alert bot (for example `<follow-leads-folder>/YYYY-MM-DD.json`, `events` array; written weekly). Never touch the bot's server yourself.
- Fields: alert_type (big_follow / fresh_follow), timestamp, followed_handle, notable_handles, plus name, bio and followers when saved.
- If the newest file is older than 8 days, say so in one line and skip the pass.

## Rank
1. Big Follows first: several notable accounts following the same account is the strongest signal.
2. Weigh who followed: builders, founders and investors in the owner's space count more than random large accounts.
3. Keep only funded, launched or revenue-making projects and founders who can pay. Skip memecoins, hackathon builders, unfunded side projects, personal or anon shitpost accounts, and anyone already in the owner's tracker, contacts, sent or closed lists (check the shared wiki pipeline and people pages).
4. Read each keep's bio, pinned post, last ~5 posts and website before deciding. Confirm funding or traction from a real source. Never guess it.

## Output per lead (up to 5 a week)
- Name, @handle, who followed them and when
- One line on why the owner fits: a specific gap, a launch or hiring need, not a generic "you'd be great"
- Contact path: give an email draft when an email exists and an X DM draft when it doesn't (both when both exist). Email is an alternative route, never a reason to drop an X-only lead
- A ready-to-paste note in the owner's voice (see 1-1-dm-voice and cold-dm-sweet-spot). Use only confirmed proof numbers from memory or the wiki
- Tag: "Found via <alert bot>"

## After
- Log keeps in the shared wiki. When one replies or pays, note it as a proof story and suggest a short post ("my own bot found me this client") for the owner to approve. Never post it yourself.
- Never send, DM or follow anyone. The owner sends.

## Effort bar
No filler leads to hit a number. Two strong, verified leads beat five weak ones. If nothing qualifies, say so plainly and name the closest miss and why it missed.
