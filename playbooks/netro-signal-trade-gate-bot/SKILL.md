---
name: Netro Signal trade gate bot
description: >-
  Use when running, fixing, extending or explaining the owner's Telegram
  trade-gate bot (verdict cards, owner tools, practice mode with fake money).
---
# Netro Signal (Telegram trade gate)

## What it is, in plain words
A Telegram bot that looks at any token and says BUY, CAREFUL or SKIP with short reasons and a max size, then gives one-tap buttons (Basedbot + Swap on Jupiter / limit / DCA on Solana, Uniswap on Robinhood Chain, DexScreener; no Phantom button). The Swap button is the real-money path: it opens the person's own wallet and they confirm there. The bot never holds keys and never places real trades. Messages are Netrovert-branded ("Netro Signal by Netrovert").

- BUY: passes the safety check and the copied wallet isn't losing badly on paper (max size: `size_cap_buy_usd` in config).
- CAREFUL: warning signs or thin/losing paper record (max size: `size_cap_careful_usd`).
- SKIP: failed safety check, no pool, or the wallet dumped seconds after buying.

## Who can use what
- Owner (first /start, chat id saved in config): every tool: /check, /safety, /watch, /unwatch, /wallets, /scan (cooldown `scan_cooldown_s`), /score (daily cap `score_per_day`), /smartmoney, /callers, /addcaller, /calls, /paper, /papertrade, /fomo, /loss, /settings, /publicname.
- Everyone else: practice mode only, rate-limited by `public_rate_per_hour`: /practice (fake $1,000), /buy and /sell at live prices with a safety card, Confirm fake buy button and the real Swap button, /portfolio, /history (numbered), /reset, /stoploss, /copy <number> and /uncopy, /copygate, /leaderboard, /pnl.
- Chain can be typed short and in any order: sol, rh/hood, eth, base, bnb/bsc, arb, poly, ink (gate.ALIAS / split_args). Ink safety data is partial, so Ink tokens usually come out CAREFUL.

## Public wallet labels
Public users never see the owner's wallet nicknames. Each watched wallet has a public label in config.json `public_labels` keyed by address (e.g. Robinhood whale #1, Solana trader #1/#2) with a description built from real hold time, trade rate and paper record. `/copy N` uses the number. Owner renames with `/publicname <nickname> <label>`. Test-* wallets are hidden.

## PnL cards
`card.py` draws 1200x675 practice PnL images (trade and portfolio) labelled PRACTICE · NOT REAL MONEY, with the Gojo fox mascot from tg_bot/assets/: band.png for profit above +2%, sass.png for loss below -2%, sleep.png for flat (FLAT_PCT). Sent with `/pnl`, `/pnl SYMBOL` or `/pnl N`, and through the 🧾 Share PnL card button after sells and push closes. **Layout B:** trade cards stack muted Dex market cap under Entry and Now/Exit when MC is available; without MC the price-only layout stays. Portfolio listing / `portfolio_card` unchanged. **Gojo mood presets:** under trade PnL images only (`/pnl SYM|N`, Share PnL `pc:h…`), inline buttons Auto/😎/😒/😴/😭/🎉 regenerate the same Layout B card via `pm:{ref}:{code}` + `editMessageMedia`; portfolio cards untouched. Forced mood is ephemeral (callback only).

## Running it
Practice buy/sell fill rules live in the `practice-fill-guard` playbook — preserve those when changing practice fills.
Folder `tools/copytrade/tg_bot/` (python3). Token is env TELEGRAM_BOT_TOKEN; never print it.
- Start/stop: `./start.sh`, `./stop.sh` (logs in bot.log). After a box restart, run start.sh again; the hourly wallet check also restarts it if it's down.
- Each Telegram call uses its own requests.post (a shared Session froze the reply workers after getUpdates timeouts). Replies run in a worker pool, and a watchdog restarts the bot if a reply is stuck too long.
- Alerts and practice copy fills: `python3 bot.py push --scan-file ../paper_trade/last_scan.json`, called by the hourly wallet check after its scan. Never run a separate scan for it.
- Gate on its own: `python3 gate.py <token> [--chain C] [--wallet NICK]`.
- BotFather: join groups disabled. Description, short description and command menus are set through the API; don't overwrite them in BotFather. The profile photo is still to be set (the owner's logo).

## Known limits
Practice copy fills use the price at push time (up to an hour late). Slow commands: /score takes minutes, /safety up to a minute when Rugcheck is slow; if Rugcheck is down, results show as WARN, never PASS.

## Suggested max
The user-facing size line reads **Suggested max: $X (you pick the size)**, not a fill. It replaced the older "Max size" / "If you buy keep under" wording on launch cards, gate cards and /settings.

## Dashboard data tags
A small logging module stamps new practice BUY rows with a timestamp, an `alert_type` (for example call_pumps, launches, dex_paid, practice_screen, manual, copy, other, plus follow-alert types once a follows card can buy), and optional alert time, verdict and X handle. Tags carry onto the bag and its SELL rows. Every successful alert send appends to a rotating `alert_sends.jsonl` log (size-capped, a few old files kept). Snipe callbacks carry a short source code, and the parser still accepts the old format. Readers must accept missing fields. Logging never raises, so keep any new send or fill path wrapped the same way, and still call `buy_fill_ok`.

## Tiers and payments (owner-only test mode)
A `tiers` module holds feature flags (`PAYMENTS_LIVE`, `DEXPAID_PRO_ONLY`) that keep everything unchanged for users while off. `/upgrade`, `/topup`, `/subs`, `/refund` and payment buttons work only for the owner plus a test allowlist while test mode is on; others get the normal unknown-command reply. Telegram Stars invoices use the XTR currency with an empty provider token, and charge ids are stored locally so `refundStarPayment` can work. The paid-feature gate goes through one function (open to all until launch). Top-ups add to both cash and start balance. Optional crypto stablecoin payments (Solana, BNB Chain, Tron) use a unique per-order amount, wait for confirmations, grant once per transaction, and make no calls unless an order is pending. Receiving addresses are public addresses kept in local config, never keys, and never committed. Grants must stay idempotent per charge id, order and signature.

Perks sit behind the same gate: resets are limited by tier and show the next reset time with Upgrade / Top up buttons; the top tier gets a one-time cash bonus (recorded on the history entry and removed on refund) and a bigger reset balance; a badge shows on the leaderboard and on portfolio and win cards. Checkout lists crypto first, Stars last. Per-user signal accounts do not exist (the follows module keeps one global list); don't build them without a cost decision. The hosted payment page draws a QR from a vendored library; keep its CSP strict (no CDN, no data: images).

## Dashboard
A read-only builder, an HMAC link-token module (secret kept in the env file) and a small API run as their own service behind HTTPS, with a static front-end page that takes the token from the URL fragment. The API must never write or import trading code paths. The Dashboard button and `/dashboard` are gated to the owner and allowlist while payments are off. Never fake numbers: show an empty state until there are at least 3 tagged closed trades.
