---
name: Telegram one-at-a-time drafts
description: >-
  Use when sending ready-to-send outreach drafts (X DMs, replies, pitches)
  through a one-way Telegram alert bot.
---
# Telegram one-at-a-time drafts

Send each draft as its own Telegram message so the owner can open a profile and paste the body without hunting through a batch.

## How to send
1. Use a one-way Telegram alert script or bot. Keep the bot token and chat id in environment variables or a local config file that is never committed. Never print the token. The owner cannot reply through this bot.
2. Send **one person per message**, one after another. Do not dump a whole batch into a single message.
3. Keep each message under Telegram's 4096-character limit.
4. Check the script's exit code after each send.

## Message shape
Every message must include:
1. **Who** — handle and a one-line reason they matter (optional short note if the angle was refreshed).
2. **Profile link** — their full public URL (e.g. `https://x.com/handle`), so the owner can open them in one tap.
3. **Copyable body** — the exact text to send, as the main block of the message, with no bullet prefixes, numbering, or wrapping quotes that would get pasted by accident.

Example:
```
@handle — one-line context
https://x.com/handle

[exact DM or reply text here, ready to paste]
```

## Draft rules (when the content is an X DM)
- Casual lowercase is fine; no slang.
- Do not assume gender.
- No free samples; offer scope and a rate, or point at a public portfolio or rates link.
- Use the owner's agreed community-size wording; never invent results; never claim trader audience or trading volume.
- Use the owner's agreed location wording (for example "Nigeria", not a city).
- Never re-pitch a role or person the owner has already ruled out. Check the shared contacts file first.

## After sending
Tell the owner how many messages went out and ask which ones they sent so contacts and lists can be updated.
