import re
import threading
#!/usr/bin/env python3
"""Netro Signal: Telegram trade-gate bot. Never holds keys, signs or trades.
Owner-only tools + practice mode (fake money) for anyone.

python3 bot.py run                          # long polling
python3 bot.py push --scan-file <file>      # owner cards for new non-test BUYs + practice copy-trade fills
python3 bot.py set-commands                 # (run also does this) set the Telegram command menus
Token: env TELEGRAM_BOT_TOKEN (never printed or logged).
"""
import argparse, json, os, sys, time, traceback, threading
from collections import defaultdict, deque
from concurrent.futures import ThreadPoolExecutor
import requests
import gate, tools, practice, refs, card, launches, orders, follows, menu, dexpaid, nudge, alerts, usage, fomo, blocked, metrics, digest, dashlog, tiers, idle, onboard
import recap  # Dec 8 2026: daily recap for paused users (flag RECAP_PAUSED, default off)
import cgmove, devwatch  # Dec 2026: 'Why it moved' + 'Dev sell alert' buttons under Solana check cards (flags default off)


def _topup_cb(chat, text, cb):
    """Nov 20 2026: 'Not enough fake cash' replies get a Top up button (owner/allowlist until payments go live). Display only."""
    try:
        if not cb and str(text).startswith("Not enough fake cash") and tiers.visible(chat): return [("➕ Top up cash", "py:t")]
    except Exception: pass
    return cb


def _url_rows(btns):
    """URL buttons -> keyboard rows, one per row; DexScreener and Birdeye Terminal share one row (26 Dec 2026)."""
    rows = []; items = list(btns or []); i = 0
    while i < len(items):
        t, u = items[i][0], items[i][1]
        if t == "DexScreener" and i + 1 < len(items) and items[i + 1][0] == "Birdeye Terminal":
            rows.append([{"text": t, "url": u}, {"text": items[i + 1][0], "url": items[i + 1][1]}]); i += 2; continue
        rows.append([{"text": t, "url": u}]); i += 1
    return rows


def _rows(cb):
    """Callback buttons -> inline rows. cb is one row [(text, data)] or a list of rows; nav buttons (m:) go on their own last row."""
    if not cb: return []
    if isinstance(cb[0], list): rows = cb
    else:
        rest = [b for b in cb if not b[1].startswith("m:")]; nav = [b for b in cb if b[1].startswith("m:")]
        rows = ([rest] if rest else []) + ([nav] if nav else [])
    return [[{"text": t, "callback_data": d} for t, d in r] for r in rows if r]


def add_home(cb):
    if not cb: return [menu.HOME]
    flat = [b for r in cb for b in r] if isinstance(cb[0], list) else cb
    if any(d == "m:home" for _, d in flat): return cb
    return cb + [[menu.HOME]] if isinstance(cb[0], list) else list(cb) + [menu.HOME]

NAME = "Netro Signal"; HERE = gate.HERE; SEEN = os.path.join(HERE, "pushed.json")
OWNER_CMDS = [
    ("stats", "📊 Who is using the bot", True), ("metrics", "📈 Growth, retention, fees and verdicts", False), ("check", "🔎 Should I buy this token?", True), ("safety", "🛡 Full safety check of a token", True),
    ("watch", "👀 Start a wallet watch: /watch address nickname", False), ("unwatch", "🙈 Stop a wallet watch", False),
    ("wallets", "📒 Your wallet watches and how they're doing", False), ("scan", "📡 Check your wallet watches for new buys now", True),
    ("score", "🧮 How good is this wallet?", True), ("smartmoney", "🧠 Best wallets we've found", False),
    ("callers", "📣 X accounts we track", False), ("addcaller", "➕ Track an X account's calls", False),
    ("calls", "📊 How X callers' picks did", False), ("paper", "📝 Results of our fake test trades", False),
    ("finalscore", "🏁 Final standings, unsold = $0", False), ("papertrade", "🧪 Start a fake $100 test trade", True), ("fomo", "🏁 Fomo leaderboard summary", False),
    ("loss", "🩹 Log a real loss today (reminder only)", False), ("settings", "⚙️ Your limits and sizes", False),
    ("publicname", "🏷 Rename a wallet for practice users: /publicname nickname new label", False),
    ("blocked", "🚫 Chats that blocked the bot", False)]
PUBLIC_CMDS = [
    ("menu", "🏠 Main menu", False), ("help", "❓ What I can do", False),
    ("practice", "🎮 Practice trade with $1,000 fake money", False),
    ("portfolio", "💼 My practice portfolio", True), ("bigfollows", "👀 Big Follows alerts", False),
    ("follows", "🌱 Fresh Followers alerts", False), ("dexpaid", "💰 DEX Paid alerts", False),
    ("launches", "🚀 New launch alerts", False), ("callpumps", "📈 Call pumps alerts", False), ("invite", "🎁 Invite friends", False),
    ("buy", "🛒 Fake buy: /buy token amount", True), ("sell", "💸 Fake sell: /sell token percent", False),
    ("setbuy", "⚡ Set paste-to-buy amount: /setbuy 50", False), ("history", "📜 My practice trades", False),
    ("pnl", "🧾 My profit card", True), ("wincard", "🏆 My best win card", True),
    ("fumbles", "😭 Tokens sold too early", True), ("copy", "🤖 Copy a wallet with fake money", False),
    ("uncopy", "✋ Stop copying", False), ("copygate", "🛡 Skip risky tokens when copying", False),
    ("stoploss", "🛑 Auto-sell if price drops X%", False), ("tp", "🎯 Take-profit: /tp token 100", False), ("sl", "🛑 Stop-loss for one token: /sl token 30", False), ("limit", "🎯 Buy when price drops: /limit token amount -20%", True),
    ("dca", "🧩 Buy in small parts: /dca token total parts every", True), ("orders", "📋 My practice orders", False),
    ("cancel", "✖️ Cancel an order", False), ("reset", "🔄 Restart practice", False),
    ("leaderboard", "🥇 Top practice players", False), ("referrals", "🎖 Top inviters", False),
    ("myref", "✏️ Custom invite link: /myref yourname", False)]
LONG = {c for c, _, l in OWNER_CMDS + PUBLIC_CMDS if l}
RATE = defaultdict(deque); BUSY = {}
# Three lanes so buys never queue behind slow safety checks or Pillow cards:
#   FAST: /start, /help, /practice, menus, portfolio... (mostly local files + cached prices)
#   BUY:  pb: confirm, ls:/mb: snipe — isolated from portfolio warm + PnL renders
#   PNL:  /pnl, /wincard, Share PnL, Gojo mood taps — Pillow only; sized to match card.RENDER (3)
#   HEAVY: safety/score/fumbles/buy-preview (20-60s). At most one heavy job per user at a time.
FAST = ThreadPoolExecutor(max_workers=16, thread_name_prefix="fast"); HEAVY = ThreadPoolExecutor(max_workers=10, thread_name_prefix="heavy")
ACK = ThreadPoolExecutor(max_workers=4, thread_name_prefix="ack")  # Checking… never queues behind portfolio/warm
BUY = ThreadPoolExecutor(max_workers=6, thread_name_prefix="buy")  # pb:/ls:/mb: never queue behind portfolio warm or PnL Pillow
PNL = ThreadPoolExecutor(max_workers=3, thread_name_prefix="pnl")  # Pillow cards; match card.RENDER=3
POOL = FAST  # old name, kept for anything else that imports it
HEAVY_CMDS = {"paste", "fumbles", "check", "safety", "score", "scan", "papertrade", "buy", "smartmoney", "fomo", "calls", "callers", "paper", "report"}
PNL_CMDS = {"pnl", "wincard"}
HEAVY_RUNNING = set(); HEAVY_LOCK = threading.Lock(); RL_NOTE = {}


def log(*a): print(time.strftime("%Y-%m-%d %H:%M:%S"), *a, flush=True)


def token():
    t = os.environ.get("TELEGRAM_BOT_TOKEN", "").strip()
    if not t: sys.exit("TELEGRAM_BOT_TOKEN is not set. Put the bot token in that env var and run again.")
    return t


class TG:
    def __init__(self, tok): self.base = "https://api.telegram.org/bot" + tok + "/"; self._tl = threading.local()

    @property
    def s(self):  # one keep-alive session per thread (requests.Session isn't guaranteed thread-safe)
        if not hasattr(self._tl, "s"): self._tl.s = requests.Session()
        return self._tl.s

    RETRY = {"sendMessage", "editMessageText", "sendPhoto", "editMessageMedia", "answerCallbackQuery"}
    BACKOFF = (1, 3, 6)

    def _retrying(self, method, do):
        """do() -> requests.Response. Retries blips (connection/timeout/SSL, 5xx, 429) for outgoing calls up to 3 times
        on a fresh connection; other 4xx are final. A ReadTimeout retry can double-send if the first one landed (accepted)."""
        tries = len(self.BACKOFF) + 1 if method in self.RETRY else 1
        why = None
        for i in range(tries):
            if i:
                self._tl.s = requests.Session()  # fresh connection after a blip
            try:
                r = do()
                if r.status_code == 429 or r.status_code >= 500:
                    why = f"HTTP {r.status_code}"
                    if i + 1 < tries:
                        try: ra = float((r.json().get("parameters") or {}).get("retry_after") or 0)
                        except Exception: ra = 0
                        time.sleep(min(max(ra, self.BACKOFF[i]), 30)); continue
                d = r.json()
                if i and d.get("ok"): log(f"telegram {method} retried ok ({why})")
                if not d.get("ok"): log(f"telegram {method} error: {d.get('error_code')} {d.get('description')}")
                return d
            except (requests.ConnectionError, requests.Timeout) as e:  # SSLError is a ConnectionError
                why = type(e).__name__
                if i + 1 < tries: time.sleep(self.BACKOFF[i]); continue
            except Exception as e:
                why = type(e).__name__; break
        log(f"telegram {method} " + ("gave up" if tries > 1 else "failed") + f": {why}")  # never log the URL: it holds the token
        return {}

    def _note_block(self, p, d):
        """If Telegram says 403/blocked/deactivated/not found for a chat_id, remember and stop messaging them."""
        if not blocked.should_mark(d): return
        chat = (p or {}).get("chat_id")
        if chat is None: return
        why = blocked.classify_403(d.get("description"))
        blocked.mark_blocked(chat, why, log=log)

    def call(self, method, p=None, timeout=30):
        d = self._retrying(method, lambda: self.s.post(self.base + method, json=p or {}, timeout=timeout))
        self._note_block(p, d)
        return d

    def send(self, chat, text, btns=None, cb=None):
        if blocked.is_blocked(chat): return {"ok": False, "skipped": "blocked"}
        cb = _topup_cb(chat, text, cb)
        if not isinstance(text, gate.Html): text = gate.esc(text)
        p = {"chat_id": chat, "text": text[:4000], "parse_mode": "HTML", "disable_web_page_preview": True}
        kb = _rows(cb)
        kb += _url_rows(btns)
        if kb: p["reply_markup"] = {"inline_keyboard": kb}
        return self.call("sendMessage", p)

    def edit(self, chat, mid, text, btns=None, cb=None):
        """Replace a 'Checking…' message with the result; falls back to a new message if the edit fails."""
        if blocked.is_blocked(chat): return {"ok": False, "skipped": "blocked"}
        if not mid: return self.send(chat, text, btns, cb)
        cb = _topup_cb(chat, text, cb)
        if not isinstance(text, gate.Html): text = gate.esc(text)
        p = {"chat_id": chat, "message_id": mid, "text": text[:4000], "parse_mode": "HTML", "disable_web_page_preview": True}
        kb = _rows(cb)
        kb += _url_rows(btns)
        if kb: p["reply_markup"] = {"inline_keyboard": kb}
        d = self.call("editMessageText", p)
        return d if d.get("ok") else self.send(chat, text, btns, cb)

    def send_photo(self, chat, path, caption="", cb=None, timeout=60, kb=None):
        """Multipart sendPhoto. caption is plain text unless gate.Html."""
        if blocked.is_blocked(chat): return {"ok": False, "skipped": "blocked"}
        if not isinstance(caption, gate.Html): caption = gate.esc(caption)
        p = {"chat_id": chat, "caption": caption[:1024], "parse_mode": "HTML"}
        if cb or kb: p["reply_markup"] = json.dumps({"inline_keyboard": kb or _rows(cb)})
        def do():
            with open(path, "rb") as f:
                return requests.post(self.base + "sendPhoto", data=p, files={"photo": ("pnl.png", f, "image/png")}, timeout=timeout)
        d = self._retrying("sendPhoto", do)
        self._note_block(p, d)
        return d

    def edit_photo(self, chat, mid, path, caption="", cb=None, timeout=60):
        """Replace an existing photo message in place (editMessageMedia). Falls back to send_photo."""
        if blocked.is_blocked(chat): return {"ok": False, "skipped": "blocked"}
        if not mid: return self.send_photo(chat, path, caption, cb, timeout=timeout)
        if not isinstance(caption, gate.Html): caption = gate.esc(caption)
        media = {"type": "photo", "media": "attach://photo", "caption": caption[:1024], "parse_mode": "HTML"}
        p = {"chat_id": chat, "message_id": mid, "media": json.dumps(media)}
        if cb: p["reply_markup"] = json.dumps({"inline_keyboard": _rows(cb)})
        def do():
            with open(path, "rb") as f:
                return requests.post(self.base + "editMessageMedia", data=p, files={"photo": ("pnl.png", f, "image/png")}, timeout=timeout)
        d = self._retrying("editMessageMedia", do)
        self._note_block(p, d)
        if d.get("ok") or "not modified" in str(d.get("description", "")).lower():
            return d
        return self.send_photo(chat, path, caption, cb, timeout=timeout)

    def out(self, chat, t, b=None, cb=None):
        """Send one dispatch item: text, or a Photo."""
        if isinstance(t, Photo):
            try: return self.send_photo(chat, t.path, t.caption, cb, kb=t.kb)
            finally:
                if t.temp:
                    try: os.remove(t.path)
                    except OSError: pass
        return self.send(chat, t, b, cb)


class Photo:
    """Dispatch marker: put in the text slot of a (text, buttons, callbacks) tuple to send an image instead."""
    def __init__(self, path, caption="", temp=True, kb=None): self.path, self.caption, self.temp, self.kb = path, caption, temp, kb  # kb: raw inline rows (URL buttons)


DESCRIPTION = ("Your eyes and ears in crypto trading 🦊\n\n"
    "Netro Signal helps you spot crypto early, and test it safely before you risk money.\n\n"
    "🔔 Spot early: alerts when big accounts like @solana follow someone new, when fresh accounts follow big ones, "
    "when a memecoin pays for its Dexscreener page, and when new tokens pass our safety check.\n\n"
    "🛡 Test safely: check any token for scams, then practice with $1,000 of fake money at real prices.\n\n"
    "No wallet needed. I never hold your keys.\n\n"
    "Netro Signal by Netrovert")
SHORT_DESCRIPTION = "Your eyes and ears in crypto trading. Spot crypto early, and test it safely before you risk money."


def help_text(owner):
    L = ["🦊 <b>Netro Signal: your eyes and ears in crypto trading.</b>", "Spot crypto early, and test it safely before you risk money.",
         "🏠 Send /menu to do it all with buttons.", ""]
    if owner: L += ["<b>Your tools</b>"] + [f"/{c}: {gate.esc(d.split(' ', 1)[1])}" for c, d, _ in OWNER_CMDS] + [""]
    L += ["🔔 <b>Spot early</b> (alerts)",
          "/bigfollows on|off: big accounts follow someone new (🔥 = 2+ did)",
          "/follows on|off: brand-new accounts follow big crypto accounts",
          "/dexpaid on|off: a new memecoin pays for its Dexscreener page (Pro, free in beta)",
          "/launches: new tokens that pass our safety check",
          "/callpumps on|off: when a launch we flagged hits 2x/5x/10x (on by default)", "",
          "🛡 <b>Test safely</b> (fake money)",
          "Paste a token address: I check it for scams",
          "/practice: get $1,000 of fake money",
          "/buy token amount: fake buy", "/sell token percent: fake sell",
          "/setbuy 50: amount used when you paste a token",
          "/portfolio: what you own", "/history: your past trades",
          "/limit: buy when the price drops", "/dca: buy in small parts over time",
          "/orders: your orders", "/cancel: cancel an order",
          "/tp token 100: sell it all when it is up 100%", "/sl token 30: sell it all when it is down 30%",
          "(add off to remove, like /tp BONK off)",
          "/stoploss: auto-sell if the price drops (default for all tokens)", "/reset: start practice over", "",
          "➕ <b>More</b>",
          "/copy: copy a wallet with fake money", "/uncopy: stop copying", "/copygate: skip risky tokens when copying",
          "/fumbles: tokens sold too early", "/pnl: your profit card", "/wincard: your best win as a picture",
          "/leaderboard: top practice players", "/invite: invite friends", "/referrals: top inviters",
          "/myref yourname: your own invite link", "/menu: main menu"]
    return gate.Html("\n".join(L))


def welcome(owner, name):
    n = gate.esc(name or "there")
    if owner:
        return gate.Html(f"👋 Hey {n}, welcome to <b>Netro Signal</b>. This bot is yours now.\n\n"
            "Send /check with any token and I'll tell you: 🟢 looks good, 🟡 careful, or 🔴 skip, with the reasons and a safe size.\n"
            "I'll also ping you when one of your wallet watches buys something.\n\n"
            "Everything else is in the menu or /help. Other people only get practice mode.\n\n" + gate.FOOTER)
    return gate.Html(f"👋 Hey {n}, welcome to <b>Netro Signal</b> by Netrovert.\n\n"
        "<b>Your eyes and ears in crypto trading.</b> I help you spot crypto early, and test it safely before you risk money. "
        "Send /practice to get <b>$1,000 of fake money</b> and try trading at real prices.\n\n"
        "Nothing here is real money and no wallet is ever connected.\n\n/help shows everything.")


def set_profile(tg):
    """BotFather-equivalent settings available in the Bot API. Idempotent."""
    r = {}
    cur = tg.call("getMyName").get("result", {}).get("name")
    r["name"] = "already set" if cur == NAME else tg.call("setMyName", {"name": NAME}).get("ok")
    r["description"] = tg.call("setMyDescription", {"description": DESCRIPTION}).get("ok")
    r["short_description"] = tg.call("setMyShortDescription", {"short_description": SHORT_DESCRIPTION}).get("ok")
    r["menu_button"] = tg.call("setChatMenuButton", {"menu_button": {"type": "commands"}}).get("ok")
    log("profile: " + ", ".join(f"{k}={v}" for k, v in r.items())); return r


VIEWER_MENU_SET = set()


def set_commands(tg, owner):
    pub = [{"command": c, "description": d[:256]} for c, d, _ in PUBLIC_CMDS]
    tg.call("setMyCommands", {"commands": pub, "scope": {"type": "default"}})
    if owner:
        allc = [{"command": c, "description": d[:256]} for c, d, _ in OWNER_CMDS] + pub
        tg.call("setMyCommands", {"commands": allc, "scope": {"type": "chat", "chat_id": owner}})
    log("command menus set" + (" (owner too)" if owner else ""))


def limited(chat):
    """Returns 0 if allowed, else seconds to wait. Burst cap per minute plus an hourly cap."""
    q = RATE[chat]; t = time.time(); c = gate.cfg()
    while q and t - q[0] > 3600: q.popleft()
    per_min = c.get("public_rate_per_min", 20); per_hr = max(c.get("public_rate_per_hour", 400), 400)
    recent = [x for x in q if t - x < 60]
    if len(recent) >= per_min: return max(1, int(60 - (t - recent[0])) + 1)
    if len(q) >= per_hr: return max(1, int(3600 - (t - q[0])) + 1)
    q.append(t); return 0


def dispatch(cmd, args, chat, name, is_owner):
    """Returns list of (text, url_buttons, callback_buttons). Pure: no Telegram I/O, so it can be tested directly."""
    P = practice
    pub = {"practice": lambda: P.start(chat, name), "buy": lambda: P.buy_request(chat, args), "sell": lambda: P.sell(chat, args), "writeoff": lambda: P.writeoff(chat, args),
           "portfolio": lambda: P.portfolio(chat), "history": lambda: P.history(chat), "reset": lambda: tiers.do_reset(chat, name),
           "stoploss": lambda: P.stoploss(chat, args), "tp": lambda: P.tpsl_cmd(chat, args, "tp"), "sl": lambda: P.tpsl_cmd(chat, args, "sl"), "copy": lambda: P.copy(chat, args), "uncopy": lambda: P.uncopy(chat),
           "copygate": lambda: P.copygate(chat, args), "leaderboard": lambda: P.leaderboard(chat), "pnl": lambda: pnl(chat, args), "wincard": lambda: wincard(chat), "fumbles": lambda: fumbles(chat, args, is_owner),
           "limit": lambda: orders.limit(chat, args), "dca": lambda: orders.dca(chat, args), "orders": lambda: orders.list_orders(chat), "devwatch": lambda: (lambda r: (gate.Html(r[0]),) + tuple(r[1:]))(devwatch.command(chat, args)),
           "cancel": lambda: orders.cancel(chat, args), "launches": lambda: launches.command(chat, args), "callpumps": lambda: fomo.command(chat, args, is_owner), "follows": lambda: alerts.cmd("f", chat, is_owner, args), "bigfollows": lambda: alerts.cmd("b", chat, is_owner, args),
           "dexpaid": lambda: alerts.cmd("d", chat, is_owner, args),
           "help": lambda: help_text(is_owner), "start": lambda: onboard.welcome(chat, name, is_owner), "menu": lambda: onboard.menu_or_skip(chat, name, is_owner),
           "invite": lambda: refs.invite(chat, name), "setbuy": lambda: P.setbuy(chat, args), "autofake": lambda: P.autofake_cmd(chat, args), "paste": lambda: paste(chat, args), "referrals": lambda: refs.leaderboard(), "myref": lambda: refs.myref(chat, args, is_owner)}
    own = {"stats": lambda: (owner_stats(), None), "metrics": lambda: (metrics.metrics(), None), "check": lambda: tools.check(args), "safety": lambda: tools.safety(args), "watch": lambda: tools.watch(args),
           "unwatch": lambda: tools.unwatch(args), "wallets": lambda: tools.wallets(), "score": lambda: tools.score(args),
           "smartmoney": lambda: tools.smartmoney(), "callers": lambda: tools.callers(), "addcaller": lambda: tools.addcaller(args),
           "calls": lambda: tools.calls(), "paper": lambda: tools.paper(args), "papertrade": lambda: tools.papertrade(args),
           "fomo": lambda: tools.fomo(), "settings": lambda: tools.settings(), "report": lambda: tools.paper([]),
           "loss": lambda: loss(args), "publicname": lambda: publicname(args), "finalscore": lambda: (practice.final_standings(), None),
           "blocked": lambda: (blocked.summary(), None), "autobuy": lambda: (practice.autobuy_cmd(args), None)}
    if cmd == "pocket" or (cmd == "start" and args[:1] == ["pocket"]):  # Dec 2026 Netro Pocket app: one-time link code
        import pocketlink
        return [pocketlink.command(chat)]
    if (cmd == "myaccounts" or (cmd == "start" and args[:1] == ["myaccounts"])) and tiers.visible(chat):  # Nov 20 2026 own signal accounts
        import myaccounts
        return [myaccounts.command(chat, args if cmd == "myaccounts" else [])]
    if cmd in tiers.CMDS and tiers.visible(chat):  # Step 2 payments: owner/allowlist only while tiers.PAYMENTS_LIVE is False
        return tiers.command(cmd, args, chat, is_owner, PAY_TG[0])
    if cmd == "scan" and is_owner:
        txt, _, f = tools.scan(args)
        out = [(txt, None, None)]
        if f: out += push_cards(gate.load(f, {}), f, owner_chat=chat)
        return out
    if cmd in own and is_owner: r = own[cmd]()
    elif cmd in pub: r = pub[cmd]()
    elif cmd in own: return [("🔒 That one's only for the owner. You can play with fake money in /practice though!", None, None)]
    else: return [("🤔 I don't know that one. /help has the list.", None, None)]
    if isinstance(r, list): return r
    if isinstance(r, str): return [(r, None, None)]  # plain text gets escaped at send; gate.Html passes through
    if len(r) == 2: return [(r[0], r[1], None)]
    return [r]


def paste(chat, args):
    """A bare contract address pasted in DM: practice users fake-buy their default amount, others get the safety check + deep links."""
    if not args or not practice.is_addr(args[0]): return "Paste a token address (Solana mint or 0x...) and I'll check it."
    token = args[0]
    def _fallback():
        return practice.paste_buy(chat, token) if practice.get(chat) else practice.paste_check(token, chat)
    try:
        return onboard.handle_paste(chat, token, _fallback)
    except Exception:
        return _fallback()


def pnl(chat, args, mood_code="a"):
    """/pnl: portfolio card; /pnl <symbol | number from /history> = one trade's card.
    mood_code: Gojo preset letter a/b/s/l/c/w (trade cards only; portfolio untouched)."""
    if not args:
        st = practice.portfolio_stats(chat)
        if not st: return "🎮 Send /practice first to get your fake $1,000."
        cap = f"🧾 My Netro Signal practice run: {'+' if st['pl'] >= 0 else ''}{practice.money(st['pl'])} ({st['pct']:+.1f}%). Fake money, real prices."
        if tiers.show_badge(chat): st["whale"] = True
        return [(Photo(card.portfolio_card(st), cap), None, None)]
    d, err = practice.trade_data(chat, args[0])
    if err: return err
    code = mood_code if mood_code in practice.MOOD_FORCE else "a"
    ref = practice.pnl_ref(chat, args[0])
    force = practice.MOOD_FORCE[code]
    kb = practice.mood_kb(ref, code)
    return [(Photo(card.trade_card(d, mood=force), trade_caption(d)), None, kb)]


def fumbles(chat, args=None, is_owner=False):
    if args: return wallet_fumbles(chat, args[0], is_owner)
    f = practice.fumbles(chat)
    if not f: return "🎮 Send /practice first to get your fake $1,000."
    if not f["checked"] and f.get("pending"): return f"⏳ Still looking up prices for your last {f['pending']} sells. Send /fumbles again in a minute."
    if not f["checked"]: return "No closed trades yet, so nothing to fumble. Sell something and check back 😄"
    if not f["top"]:
        return [(Photo(card.fumble_card(f), (f"✅ Checked {f['checked']} of your last {f['checked'] + f['pending']} sells so far. None of them went higher after you got out. ⏳ The other {f['pending']} are still loading, send /fumbles again in a minute." if f.get("pending") else f"✅ Checked your last {f['checked']} sells. None of them went higher after you got out. Clean exits!")), None, None)]
    lines = [f"😭 You left {practice.money(f['total'])} on the table across {f['count']} trade{'s' if f['count'] != 1 else ''}."]
    for r in f["top"]:
        lines.append(f"${r['symbol']}: sold at {card.px_fmt(r['sold'])}, it went to {card.px_fmt(r['peak'])}" + (" (price now)" if r["src"] == "now" else "")
                     + f". That's {practice.money(r['missed'])} missed.")
    lines.append("Practice mode, fake money. Peaks are the highest price since you sold.")
    if f.get("pending"): lines.append(f"⏳ {f['pending']} older sells still loading. Send /fumbles again in a minute for the full count.")
    return [(Photo(card.fumble_card(f), "\n".join(lines)[:1000]), None, None)]


def wallet_fumbles(chat, addr, is_owner=False):
    import wfumbles
    f, err = wfumbles.scan(chat, addr.strip(), is_owner)
    if err: return err
    who = wfumbles.short(f["addr"])
    if not f["checked"]: return f"🔎 I couldn't find any sells from {who} in the last 30 days. Nothing to fumble!"
    if not f["top"]:
        return [(Photo(card.fumble_card(f), f"✅ {who}: checked {f['checked']} sells from the last 30 days. Nothing went higher after they sold. Clean exits!"), None, None)]
    lines = [f"😭 {who} left {practice.money(f['total'])} on the table across {f['count']} sell{'s' if f['count'] != 1 else ''} in the last 30 days."]
    for r in f["top"]:
        lines.append(f"${r['symbol']}: sold at {card.px_fmt(r['sold'])}, it went to {card.px_fmt(r['peak'])}" + (" (price now)" if r["src"] == "now" else "")
                     + f". That's {practice.money(r['missed'])} missed.")
    lines.append("Peaks are the highest price since each sell. Public on-chain data only.")
    return [(Photo(card.fumble_card(f), "\n".join(lines)[:1000]), None, None)]


def trade_caption(d):
    return (f"🧾 ${d['symbol']}: {'+' if d['pl'] >= 0 else ''}{practice.money(d['pl'])} ({d['pct']:+.1f}%)"
            + (" so far" if d["open"] else "") + ". Practice trade on Netro Signal, fake money.")


def publicname(args):
    """Owner: /publicname <nickname or address> <new public label>. No args: list current public labels."""
    ws = gate.public_wallets(); nick = {w["address"]: w["label"] for w in gate.load(gate.WALLETS, [])}
    if not args:
        return "🏷 What practice users see:\n" + "\n".join(f"{p['n']}. {nick.get(p['address'], '?')} → {p['label']} ({p['desc']})" for p in ws) + \
               "\n\nRename: /publicname <nickname> <new label>"
    for i in range(len(args) - 1, 0, -1):
        w = gate.find_wallet(" ".join(args[:i]))
        if w: break
    else: return "🤔 I couldn't match a wallet nickname. Usage: /publicname IFwhale Robinhood whale #1"
    if gate.is_test(w["label"]): return "Test wallets aren't shown to practice users."
    new = " ".join(args[i:]).strip()[:40]
    if any(nk.lower() in new.lower() for nk in nick.values() if len(nk) > 2): return "That label has a private nickname in it. Pick something else."
    c = gate.cfg(); e = c.setdefault("public_labels", {}).get(w["address"])
    if not e: return "That wallet has no public label yet. Try again in a sec."
    e["label"] = new; gate.save_cfg(c); practice.migrate_all()
    return f"🏷 Done. Practice users now see {w['label']} as “{new}”."


def loss(args):
    try: tot = gate.log_loss(float(args[0].lstrip("$")))
    except Exception: return "Usage: /loss 20", None
    return f"Logged. Today's losses: ${tot:,.0f} of your ${gate.cfg().get('daily_loss_limit_usd')} limit (just a reminder; nothing is blocked).", None


REFRESH = {}  # chat -> last portfolio refresh time
PENDING = {}  # chat -> {"cmd", "pre", "post", "exp"}: we asked for an amount; a bare number (or button) finishes it
AMOUNT_ASK = "How much fake money do you want to put in? Just reply with a number, like 50."
AMOUNT_BTNS = [("$20", "am:20"), ("$50", "am:50"), ("$100", "am:100"), ("$250", "am:250")]


def parse_amount(t):
    """Bare $ amount, or (for /limit pending) 25% / 1000t so the reply can finish the command."""
    s = t.strip().lower().replace(",", ".")
    if re.fullmatch(r"\d+(?:\.\d+)?\s*%", s): return s
    if re.fullmatch(r"\$?\s*\d+(?:\.\d+)?\s*(?:t|tok|tokens?)", s): return s
    m = re.fullmatch(r"\$?\s*(\d+(?:\.\d+)?)\s*(?:\$|usd|dollars?)?", s)
    return m.group(1) if m else None


def needs_amount(cmd, args):
    """(pre, post) args around the missing amount, or None if nothing is missing."""
    if cmd == "buy":
        # Ask for amount only when the target can resolve: a CA, or ticker + chain.
        # Bare tickers fall through to buy_request (clear refuse). Preserve chain in pre
        # so /buy ORBIO rh + am:50 becomes /buy ORBIO rh 50.
        def _is_num(x):
            try:
                float(str(x).strip().lstrip("$").replace(",", ""))
                return True
            except (ValueError, TypeError):
                return False
        chain_args = [a for a in args if str(a).lower() in gate.ALIAS]
        rest = [a for a in args if str(a).lower() not in gate.ALIAS]
        if any(_is_num(a) for a in rest):
            return None  # amount already present
        toks = [a for a in rest if not _is_num(a)]
        if not toks:
            return None
        tok = toks[0].lstrip("$") if toks[0] else toks[0]
        if practice.is_addr(tok) or chain_args:
            return list(args), []  # pre=all current args; amount appended on reply
        return None  # bare ticker → buy_request refuse, no amount prompt
    if cmd == "setbuy" and not args: return [], []
    if cmd == "limit" and len(args) == 2 and parse_amount(args[1]) is None: return [args[0]], [args[1]]  # /limit TOKEN -20%
    return None


def handle_message(tg, msg):
    c = gate.cfg(); chat = msg.get("chat", {}).get("id"); text = (msg.get("text") or "").strip()
    if msg.get("chat", {}).get("type") != "private": return
    if msg.get("successful_payment"): return FAST.submit(_paid, tg, chat, msg["successful_payment"])
    pend = PENDING.pop(chat, None)
    if text and not text.startswith("/") and pend and pend["cmd"] == "myaccounts" and pend["exp"] > time.time():
        text = "/myaccounts add " + text.split()[0]; pend = None  # reply to ➕ Add an account
    elif not text.startswith("/") and pend and pend["cmd"] == "fumbles" and pend["exp"] > time.time() and re.fullmatch(r"[1-9A-HJ-NP-Za-km-z]{32,44}", text):
        text = "/fumbles " + text
    elif not text.startswith("/") and practice.is_addr(text): text = "/paste " + text  # paste-to-buy
    elif not text.startswith("/") and pend and pend["exp"] > time.time() and pend["cmd"] == "check" and chat == c.get("owner_chat_id"):
        text = "/check " + text  # owner may paste a ticker; tools.check resolves it
        pend = None
    elif not text.startswith("/") and pend and pend["exp"] > time.time() and pend["cmd"] in ("check", "fumbles"):
        PENDING[chat] = pend
        return FAST.submit(tg.send, chat, "🤔 That doesn't look like an address. " + ("Paste a Solana wallet address." if pend["cmd"] == "fumbles" else "Paste a token address (Solana or 0x...)."), None, [menu.HOME])
    if not text.startswith("/"):
        amt = parse_amount(text) if pend and pend["exp"] > time.time() and pend["cmd"] != "fumbles" else None
        if not amt: return
        text = " ".join(["/" + pend["cmd"]] + pend["pre"] + [amt] + pend["post"])
    cmd, *args = text.split(); cmd = cmd[1:].split("@")[0].lower()
    try:
        fresh = refs.touch(chat)
        if fresh and cmd == "start" and args and (args[0].startswith("ref_") or refs.custom_owner(args[0])):
            refs.attach(chat, args[0], (msg.get("from") or {}).get("first_name") or (msg.get("from") or {}).get("username"))
        if fresh:
            onboard.ensure(chat)  # first-session wizard; owner is skipped inside ensure. Big Follows auto-on is deferred until skip or finish.
    except Exception: log("referral error: " + traceback.format_exc().strip().splitlines()[-1])
    miss = needs_amount(cmd, args)
    if miss and practice.get(chat):
        PENDING[chat] = {"cmd": cmd, "pre": miss[0], "post": miss[1], "exp": time.time() + 300}
        ask = orders.limit_amount_ask(chat, miss[0][0]) if cmd == "limit" and miss[0] else AMOUNT_ASK
        return FAST.submit(tg.send, chat, ask, None, AMOUNT_BTNS)
    name = (msg.get("from") or {}).get("first_name") or "anon"
    if c.get("owner_chat_id") is None and cmd == "start":
        c["owner_chat_id"] = chat; gate.save_cfg(c); log("owner set"); set_commands(tg, chat)
        return FAST.submit(tg.send, chat, welcome(True, name))
    is_owner = chat == c.get("owner_chat_id")
    tag = str(chat)[-4:]
    wait = 0 if is_owner else limited(chat)
    if wait:
        log(f"rate-limited /{cmd} from user ..{tag} wait={wait}s")
        if time.time() - RL_NOTE.get(chat, 0) > 60:  # never silent: tell them (at most once a minute)
            RL_NOTE[chat] = time.time()
            FAST.submit(tg.send, chat, "🐢 You're sending a lot right now, so I'm taking a short breather. Try again in " + (f"{wait} seconds." if wait < 90 else f"{(wait + 59) // 60} minutes."))
        return
    log(f"command /{cmd} from {'owner' if is_owner else 'user'} ..{tag}")
    try:
        if not is_owner: usage.record(chat, "cmd", cmd)
    except Exception: pass
    quick_no = not is_owner and cmd not in {c for c, _, _ in PUBLIC_CMDS} | {"start", "help", "paste", "menu", "writeoff", "pocket"}  # owner-only/unknown: instant reply
    _vu = ((msg.get("from") or {}).get("username") or "").lower()
    if not is_owner and _vu and _vu in [v.lower().lstrip("@") for v in c.get("stats_viewers", [])] and chat not in VIEWER_MENU_SET:
        try:
            vc = [{"command": k, "description": d[:256]} for k, d, _ in OWNER_CMDS if k in ("stats", "metrics")] + [{"command": k, "description": d[:256]} for k, d, _ in PUBLIC_CMDS]
            tg.call("setMyCommands", {"commands": vc, "scope": {"type": "chat", "chat_id": chat}}); VIEWER_MENU_SET.add(chat); log(f"viewer menu set ..{tag}")
        except Exception as e: log(f"viewer menu fail {e}")
    viewer = not is_owner and cmd in ("stats", "metrics") and ((msg.get("from") or {}).get("username") or "").lower() in [v.lower().lstrip("@") for v in c.get("stats_viewers", [])]
    if viewer: quick_no = False; log(f"stats viewer /{cmd} ..{tag}")
    heavy = cmd in HEAVY_CMDS and not quick_no
    if heavy:
        with HEAVY_LOCK:
            if chat in HEAVY_RUNNING:
                FAST.submit(tg.send, chat, "⏳ I'm still working on your last one. I'll answer that first, then send this again."); return
            HEAVY_RUNNING.add(chat)
    ack = None; tq = time.time()
    if (heavy or cmd in LONG) and not quick_no:  # Checking… on ACK pool so it never queues behind FAST portfolio/warm
        ack = ACK.submit(tg.send, chat, "🔎 Scanning wallet… this can take a minute." if cmd == "fumbles" and args else "⏳ Checking… one moment.")
    def job():
        BUSY[id(job)] = time.time(); t0 = time.time(); mid = None
        if t0 - tq > 5: log(f"/{cmd} waited {t0 - tq:.0f}s for a worker")
        try:
            # Dispatch first; only edit Checking… if it already landed (2s). Never stall work on Telegram send.
            out = dispatch(cmd, args, chat, name, is_owner or viewer)
            if ack:
                try: mid = (ack.result(timeout=2) or {}).get("result", {}).get("message_id")
                except Exception: mid = None
            if out and cmd not in ("start", "menu"): t, b, cb = out[-1]; out[-1] = (t, b, add_home(cb))
            for i, (t, b, cb) in enumerate(out):
                if i == 0 and mid and not isinstance(t, Photo): tg.edit(chat, mid, t, b, cb)
                else: tg.out(chat, t, b, cb)
            if time.time() - t0 > 20: log(f"slow /{cmd}: {time.time() - t0:.0f}s")
        except Exception:
            log(f"handler /{cmd} error: " + traceback.format_exc().strip().splitlines()[-1])
            msg = "😕 Something went wrong on my side. Please try again in a minute."
            tg.edit(chat, mid, msg) if mid else tg.send(chat, msg)
        finally:
            BUSY.pop(id(job), None)
            if heavy:
                with HEAVY_LOCK: HEAVY_RUNNING.discard(chat)
    if cmd in PNL_CMDS and not quick_no:
        PNL.submit(job)
    elif heavy:
        HEAVY.submit(job)
    else:
        FAST.submit(job)


def _cb_page(s):
    """Parse portfolio page from callback suffix; empty/invalid -> 0."""
    try: return max(0, int(s)) if s != "" else 0
    except Exception: return 0


def handle_callback(tg, cq):
    chat = cq.get("message", {}).get("chat", {}).get("id"); data = cq.get("data") or ""
    toast = {"callback_query_id": cq["id"]}
    if chat and data[:3] in ("pr:", "mr:"):  # portfolio refresh: ~1 per 5s per user
        if time.time() - REFRESH.get(chat, 0) < 5:
            toast["text"] = "⏳ One refresh every 5 seconds."; FAST.submit(tg.call, "answerCallbackQuery", toast, 10); return
        REFRESH[chat] = time.time(); toast["text"] = "🔄 Refreshing prices…"
    if data.startswith("ls:"): toast["text"] = "Sniping $50…"
    if data.startswith("ar:"): toast["text"] = "Pick the alerts you want."
    if data.startswith("aa:"): toast["text"] = "Alerts are back on."
    if data.startswith("rc:"): toast["text"] = "Daily recap is off."
    if data.startswith("ob:"):
        toast["text"] = {"c": "Checking…", "b": "Practice-buying…", "p": "Paste a token.",
                         "s": "Opening the menu.", "ab": "Big Follows on.",
                         "al": "New launches on.", "ac": "Call pumps on."}.get(data.split(":")[1] if ":" in data else "", "OK")
    if data.startswith("mv:"): toast["text"] = "Looking at why it moved…"
    if data.startswith("dw:a:"): toast["text"] = "Starting the dev watch…"
    if data.startswith("cf:"):
        toast["text"] = {"u": "Thanks, glad it's useful.", "t": "Got it, thanks for saying.",
                         "o": "Got it.",
                         "l": "New launches on."}.get(data[3:], "OK")
    FAST.submit(tg.call, "answerCallbackQuery", toast, 10)  # right away, off the polling thread
    try:
        if chat and not data.startswith("am:") and chat != gate.cfg().get("owner_chat_id"): usage.record(chat, "cb", data)  # am: is counted as its command
    except Exception: pass
    if chat and data.startswith("py:"):  # Step 2 payments screens; ignored for anyone who can't see payments
        if tiers.visible(chat): FAST.submit(tiers.on_callback, tg, chat, (cq.get("message") or {}).get("message_id"), data)
        return
    if chat and data.startswith("am:"):  # amount button: finish the pending /buy or /limit like a typed number
        pend = PENDING.get(chat)
        if not pend or pend["exp"] < time.time():
            PENDING.pop(chat, None); FAST.submit(tg.send, chat, "⌛ That one expired. Send the command again."); return
        return handle_message(tg, {"chat": {"id": chat, "type": "private"}, "from": cq.get("from"), "text": data[3:]})
    if not chat or data.split(":")[0] + ":" not in ("pb:", "px:", "pc:", "pm:", "ls:", "pf:", "rf:", "pr:", "ps:", "so:", "tq:", "tp:", "m:", "mt:", "mw:", "mr:", "mb:", "at:", "ai:", "cf:", "ar:", "aa:", "ob:", "nf:", "ma:", "mv:", "dw:"): return
    is_owner = chat == gate.cfg().get("owner_chat_id"); nav = data.split(":")[0] in ("m", "mt", "mw", "at", "ai", "cf", "ar", "aa", "ob", "nf", "ma")
    if not is_owner and not nav and limited(chat): return
    mid0 = (cq.get("message") or {}).get("message_id"); who = (cq.get("from") or {}).get("first_name") or ""
    def job():
        BUSY[id(job)] = time.time()
        try:
            if data.startswith("m:") or data[:3] in ("mt:", "mw:", "mr:"):  # menu navigation: edit the same message in place
                k = data[2:] if data.startswith("m:") else data[:3]
                if k == "check": PENDING[chat] = {"cmd": "check", "pre": [], "post": [], "exp": time.time() + 600}
                if k == "mw:": PENDING[chat] = {"cmd": "fumbles", "pre": [], "post": [], "exp": time.time() + 600}
                scr = {"home": lambda: onboard.menu_or_skip(chat, who, is_owner), "prac": lambda: menu.prac(chat, who), "check": menu.check, "port": lambda: menu.port(chat),
                       "mr:": lambda: menu.port(chat, _cb_page(data[3:])), "alerts": lambda: menu.alerts(chat, is_owner), "mt:": lambda: menu.toggle(chat, data[3:], is_owner),
                       "fumb": menu.fumb, "more": menu.more, "mw:": menu.wallet_prompt, "inv": lambda: menu.invite(chat, who), "myref": menu.myref_help, "how": menu.how, "af": lambda: menu.autofake(chat)}.get(k)
                if k in ("copy", "lb", "win"):  # More screen shortcuts: same output as typing the command
                    for t, b, cb in dispatch({"copy": "copy", "lb": "leaderboard", "win": "wincard"}[k], [], chat, who, is_owner): tg.out(chat, t, b, add_home(cb))
                if scr: t, b, cb = scr(); tg.edit(chat, mid0, t, b, cb)
            elif data.startswith("mv:"):  # Dec 2026 'Why it moved' under a Solana check card
                t, cb = cgmove.on_tap(chat, data)
                if t: tg.send(chat, gate.Html(t), None, cb)
            elif data.startswith("dw:c:"):  # 'Check it again' from a dev-sell alert: same card as pasting the address (never a buy)
                r = practice.paste_check(data[5:], chat)
                t, b, cb = (r, None, None) if isinstance(r, str) else ((r[0], r[1], None) if len(r) == 2 else r)
                tg.send(chat, t, b, add_home(cb))
            elif data.startswith("dw:"):  # Dec 2026 dev sell alerts: add / stop / list
                t, cb, mode = devwatch.on_tap(chat, data)
                if t: (tg.edit(chat, mid0, gate.Html(t), None, cb) if mode == "edit" else tg.send(chat, gate.Html(t), None, cb))
            elif data.startswith("nf:"):  # Nov 20 2026 alert filters screen (owner/allowlist while payments are in test mode)
                if tiers.visible(chat):
                    import noise
                    t, b, cb = noise.on_callback(chat, data); tg.edit(chat, mid0, t, b, cb)
            elif data.startswith("ma:"):  # Nov 20 2026 own signal accounts (Pro 5 / Whale 15)
                if tiers.visible(chat):
                    import myaccounts
                    if data == "ma:a" and myaccounts.plan(chat)[0]: PENDING[chat] = {"cmd": "myaccounts", "pre": [], "post": [], "exp": time.time() + 300}
                    elif data == "ma:v": PENDING.pop(chat, None)
                    t, b, cb = myaccounts.on_callback(chat, data); tg.edit(chat, mid0, t, b, cb)
            elif data.startswith("ob:"):  # first-session onboarding
                t, b, cb = onboard.on_callback(chat, data, who, is_owner)
                tg.edit(chat, mid0, t, b, cb)
            elif data.startswith("at:"):  # on/off button under /follows, /bigfollows, /dexpaid
                t, b, cb = alerts.toggle(data[3:4], chat, is_owner); tg.edit(chat, mid0, t, b, cb)
            elif data.startswith("ai:"):  # 'Turn on alerts' from the one-time Big Follows invite
                t, b, cb = alerts.invite_accept(chat); tg.edit(chat, mid0, t, b, cb)
            elif data == recap.STOP_CB:  # Stop daily recap (paused-user recap); mark_seen already ran
                t, b, cb = recap.on_stop(chat)
                tg.send(chat, t, b, cb)
                try: tg.call("editMessageReplyMarkup", {"chat_id": chat, "message_id": mid0, "reply_markup": {"inline_keyboard": []}})
                except Exception: pass
            elif data.startswith("ar:") or data.startswith("aa:"):  # Pick alerts or Resume all; mark_seen already ran
                t, b, cb = idle.on_pick(chat) if data.startswith("ar:") else idle.on_resume_all(chat)
                tg.send(chat, t, b, cb)
                try:
                    msg = cq.get("message") or {}
                    rm = ((msg.get("reply_markup") or {}).get("inline_keyboard")) or []
                    data_list = [str(b.get("callback_data") or "") for row in rm for b in row]
                    if recap.STOP_CB in data_list and data.startswith("aa:"):
                        try: recap.note_resume(chat)  # Resume all tapped on a paused-user recap
                        except Exception: pass
                    if mid0 is not None and any(x.startswith("mt:") or x == "m:alerts" for x in data_list):
                        t2, b2, cb2 = menu.alerts(chat, is_owner)
                        tg.edit(chat, mid0, t2, b2, cb2)
                    elif mid0 is not None:
                        tg.call("editMessageReplyMarkup", {"chat_id": chat, "message_id": mid0, "reply_markup": {"inline_keyboard": []}})
                except Exception:
                    pass
            elif data.startswith("cf:"):  # Call pumps feedback (every 5th) or New launches tip (cf:l)
                code = data[3:]
                if code == "l":
                    newly = fomo.enable_launches(chat)
                    try:
                        onboard.mark_alert(chat)
                    except Exception:
                        pass
                    tg.send(chat, "🚀 New launches on. You'll catch the first ping next time."
                            if newly else "🚀 New launches already on.")
                    try:  # drop tip button only; keep Practice snipe / Portfolio / feedback
                        msg = cq.get("message") or {}
                        rm = ((msg.get("reply_markup") or {}).get("inline_keyboard")) or []
                        kept = [[b for b in row if str(b.get("callback_data") or "") != "cf:l"] for row in rm]
                        kept = [r for r in kept if r]
                        if mid0 is not None:
                            tg.call("editMessageReplyMarkup", {"chat_id": chat, "message_id": mid0, "reply_markup": {"inline_keyboard": kept}})
                    except Exception:
                        pass
                else:
                    v = {"u": "useful", "t": "too_many", "o": "off"}.get(code)
                    if v:
                        fomo.vote(chat, v)
                        if v in ("too_many", "off"):  # Nov 2026: offer 5x / digest before turning off
                            t, b, cb = menu.callpumps_catch(); tg.send(chat, t, b, cb)
                        try:  # drop feedback row; keep Practice snipe / Portfolio / tip
                            msg = cq.get("message") or {}
                            rm = ((msg.get("reply_markup") or {}).get("inline_keyboard")) or []
                            kept = [[b for b in row if not str(b.get("callback_data") or "").startswith("cf:")] for row in rm]
                            kept = [r for r in kept if r]
                            if mid0 is not None:
                                tg.call("editMessageReplyMarkup", {"chat_id": chat, "message_id": mid0, "reply_markup": {"inline_keyboard": kept}})
                        except Exception:
                            pass
            elif data.startswith("mb:"):  # practice buy from the Practice trade screen, default /setbuy amount
                _, ch, tok = data.split(":", 2); u = practice.get(chat)
                mid = (tg.send(chat, "⏳ Buying…") or {}).get("result", {}).get("message_id")
                r = practice.snipe(chat, tok, launches.SHORT.get(ch, ch), practice.default_buy(u), tags={"alert_type": "practice_screen"})
                tg.edit(chat, mid, r, None, [practice.sell_btns(tok), [practice.tpsl_btn(tok)], [("💰 Buy more", "m:prac"), ("📊 Portfolio", "m:port")], [menu.HOME]] if str(r).startswith("✅") else [menu.HOME])
            elif data.startswith("ls:"):  # Practice snipe from a launch / Call pumps / Dex paid card: same flow as /buy <token> 50
                feed, ch, tok = dashlog.parse_ls(data)
                tags = {}
                try:  # dashboard tags: feed from callback (or card text on old cards), alert time = card send time
                    msg = cq.get("message") or {}; mtxt = msg.get("text") or msg.get("caption") or ""
                    tags = {"alert_type": feed or dashlog.card_type(mtxt), "alert_ts": msg.get("date"), "verdict": dashlog.card_verdict(mtxt)}
                except Exception: pass
                mid = (tg.send(chat, "⏳ Buying…") or {}).get("result", {}).get("message_id")
                r = practice.snipe(chat, tok, launches.SHORT.get(ch, ch), tags=tags)  # no re-check: verdict came from the launch scan
                tg.edit(chat, mid, r, None, [menu.HOME]) if mid else tg.send(chat, r, None, [menu.HOME])
            elif data.startswith("rf:"):
                t, bb = refs.invite(chat, (cq.get("from") or {}).get("first_name") or ""); tg.send(chat, t, bb, [menu.HOME])
            elif data.startswith("pf:"):
                PENDING[chat] = {"cmd": "fumbles", "pre": [], "post": [], "exp": time.time() + 300}
                tg.send(chat, "😭 Checking your practice fumbles… Want to see a real wallet's? Just send me its Solana address.")
                for t, bb, cb in (lambda r: [(r, None, None)] if isinstance(r, str) else r)(fumbles(chat)): tg.out(chat, t, bb, cb)
            elif data.startswith("pm:"):
                # Gojo mood preset: regenerate same trade card in place. pm:{ref}:{code}
                parts = data.split(":")
                if len(parts) < 3:
                    return
                code, ref = parts[-1], ":".join(parts[1:-1])
                if code not in practice.MOOD_FORCE or not ref or len(data) > 64:
                    return
                d, err = practice.trade_data(chat, ref)
                if err:
                    tg.send(chat, err); return
                force = practice.MOOD_FORCE[code]
                path = card.trade_card(d, mood=force)
                try:
                    tg.edit_photo(chat, mid0, path, trade_caption(d), practice.mood_kb(ref, code))
                finally:
                    try: os.remove(path)
                    except OSError: pass
            elif data.startswith("pc:"):
                for t, b, cb in (lambda r: [(r, None, None)] if isinstance(r, str) else r)(pnl(chat, [data[3:]])): tg.out(chat, t, b, cb)
            elif data.startswith("pr:"):
                r = practice.portfolio(chat, _cb_page(data[3:])); t, cb = (r, None) if isinstance(r, str) else (r[0], r[2])
                # Respect gate.Html (portfolio puts full CAs in <code> for tap-to-copy); plain strings still get escaped.
                body = t if isinstance(t, gate.Html) else gate.esc(t)
                p = {"chat_id": chat, "message_id": cq["message"]["message_id"], "text": body[:4000], "parse_mode": "HTML", "disable_web_page_preview": True}
                if cb: p["reply_markup"] = {"inline_keyboard": [[{"text": a, "callback_data": d} for a, d in r_] for r_ in (cb if isinstance(cb[0], list) else [cb])]}
                d = tg.call("editMessageText", p) or {}
                if not d.get("ok") and "not modified" not in str(d.get("description", "")): log(f"refresh edit failed: {d.get('description')}")
            elif data.startswith("ps:"):
                _, pct, tok = data.split(":", 2); r = practice.sell(chat, [tok, pct])
                tg.send(chat, *((r, None, [("📊 Portfolio", "m:port"), menu.HOME]) if isinstance(r, str) else (r[0], r[1], add_home(r[2]))))
            elif data.startswith("so:"):  # one 'Sell $SYM' button in /portfolio -> the 25/50/all choice
                t, b_, cb = practice.sell_picker(chat, data[3:])
                tg.send(chat, t, b_, add_home(cb))
            elif data.startswith("tq:"):
                t, b_, cb = practice.tpsl_menu(chat, data[3:]); tg.send(chat, t, b_, add_home(cb))
            elif data.startswith("tp:"):
                tg.send(chat, practice.tpsl_tap(chat, data), None, [("📊 Portfolio", "m:port"), menu.HOME])
            else:
                tok = ((practice.get(chat) or {}).get("pending") or {}).get(data[3:], {}).get("token") if data.startswith("pb:") else None
                r = practice.confirm(chat, data); tg.send(chat, r, None, add_home([practice.sell_btns(tok), [practice.tpsl_btn(tok)]] if tok and r.startswith("✅") else None))
        except Exception: log("callback error: " + traceback.format_exc().strip().splitlines()[-1])
        finally: BUSY.pop(id(job), None)
    # BUY lane: confirm/snipe. PNL lane: Share PnL + Gojo mood. HEAVY: fumbles. Else FAST.
    if data.startswith(("pb:", "ls:", "mb:")):
        BUY.submit(job)
    elif data.startswith(("pm:", "pc:")):
        PNL.submit(job)
    elif data.startswith(("pf:", "dw:c:")):
        HEAVY.submit(job)
    else:
        FAST.submit(job)


HERE_DIR = os.path.dirname(os.path.abspath(__file__))


LASTSEEN_P = os.path.join(HERE_DIR, "last_seen.json"); _LS = {"d": None, "t": 0}
def track_usage(chat, u):
    """Append one line per user action (typed message or button tap) to usage.log for return-rate stats."""
    if chat == gate.cfg().get("owner_chat_id"): return
    if "callback_query" in u:
        d = (u["callback_query"].get("data") or "")
        kind = "btn:" + (d.split(":")[0] + ":" + d.split(":")[1] if d.count(":") >= 1 and len(d.split(":")[1]) <= 8 else d.split(":")[0])[:24]
    else:
        t = ((u.get("message") or {}).get("text") or "").strip()
        kind = ("cmd:" + t.split()[0].split("@")[0][:20]) if t.startswith("/") else "msg"
    with open(os.path.join(HERE_DIR, "usage.log"), "a") as f: f.write(f"{int(time.time())} {chat} {kind}\n")
    try:
        import analytics; analytics.track(chat, kind)
    except Exception: pass


def mark_seen(chat):
    import json as J
    if _LS["d"] is None:
        try: _LS["d"] = J.load(open(LASTSEEN_P))
        except Exception: _LS["d"] = {}
    _LS["d"][str(chat)] = time.time()
    try: idle.touch(chat)
    except Exception: pass
    if time.time() - _LS["t"] > 60:
        _LS["t"] = time.time()
        try: J.dump(_LS["d"], open(LASTSEEN_P + ".tmp", "w")); os.replace(LASTSEEN_P + ".tmp", LASTSEEN_P)
        except Exception: pass

def owner_stats():
    import glob, json as J
    now = time.time(); us = []
    for f in glob.glob(os.path.join(HERE_DIR, "practice", "users", "*.json")):
        try: u = J.load(open(f)); u["_m"] = os.path.getmtime(f); us.append(u)
        except Exception: pass
    mark_seen(0); seen = _LS["d"] or {}
    act = lambda sec: sum(1 for u in us if now - seen.get(str(u.get("chat_id")), 0) < sec)
    trades = sum(len(u.get("history") or []) for u in us); opens = sum(len(u.get("positions") or {}) for u in us)
    copying = sum(1 for u in us if u.get("copy")); traded = sum(1 for u in us if u.get("history") or u.get("positions"))
    def worth(u): return (u.get("cash") or 0) + sum((p.get("cost") or p.get("usd") or 0) for p in (u.get("positions") or {}).values())
    top = sorted(us, key=worth, reverse=True)[:5]
    cmds = {"user": 0, "owner": 0}; cut = time.strftime("%Y-%m-%d %H:%M", time.localtime(now - 86400))
    try:
        for ln in open(os.path.join(HERE_DIR, "bot.log")):
            if ln[:16] >= cut and " command /" in ln: cmds["owner" if ln.rstrip().endswith("owner") else "user"] += 1
    except Exception: pass
    L = ["📊 <b>Netro Signal stats</b>", "", f"👥 Practice players: <b>{len(us)}</b>",
         f"Active in the last 24h: {act(86400)} · last 7 days: {act(7*86400)} (counted since Oct 22)",
         f"Made at least one fake trade: {traded}", f"Fake trades closed: {trades} · open now: {opens}",
         f"Copying a wallet: {copying}", refs.stats(), f"Commands from players in the last 24h: {cmds['user']} (you: {cmds['owner']})"]
    try: L.append(nudge.stats_line())
    except Exception: pass
    try: L.append(follows.stats_line())
    except Exception: pass
    try: L += ["", usage.summary()]
    except Exception: pass
    if top:
        L += ["", "🏆 <b>Top balances</b> (open trades at cost)"]
        L += [f"{i}. {gate.esc(u.get('name') or 'anon')}: ${worth(u):,.0f}" for i, u in enumerate(top, 1)]
    return gate.Html("\n".join(L))


LAST_POLL = [time.time()]; THREADS = {}; PAY_TG = [None]


def _paid(tg, chat, sp):
    """successful_payment (Stars): grant once per charge id, then thank the buyer."""
    try:
        line = tiers.on_successful_payment(chat, sp)
        if line: tg.send(chat, line)
        if line and chat != gate.cfg().get("owner_chat_id"): tiers.tell_owner(f"⭐ Stars ({sp.get('total_amount')}) from ..{str(chat)[-4:]} ({chat}): {line}")  # Nov 20 2026
    except Exception: log("payment handler error: " + traceback.format_exc().strip().splitlines()[-1])
HEARTBEAT = os.path.join(os.path.dirname(os.path.abspath(__file__)), "bot.heartbeat")


def _watchdog():
    while True:
        time.sleep(30)
        try:  # housekeeping so per-chat dicts can't grow forever
            t = time.time()
            for k in [k for k, v in list(PENDING.items()) if v["exp"] < t]: PENDING.pop(k, None)
            for k in [k for k, q in list(RATE.items()) if not q or t - q[-1] > 3600]: RATE.pop(k, None)
        except Exception: pass
        try:  # background threads: restart orders if it died or stopped ticking; restart process if launches died
            o = THREADS.get("orders")
            if o is not None and (not o.is_alive() or time.time() - orders.BEAT[0] > 900):
                log(f"watchdog: orders thread {'dead' if not o.is_alive() else 'stuck'}, starting a new one")
                THREADS["orders"] = orders.start(THREADS["ord_send"], log, delay=5)
            l = THREADS.get("launches")
            if l is not None and not l.is_alive(): log("watchdog: launches thread died, restarting"); os.execv(sys.executable, [sys.executable] + sys.argv)
            g = THREADS.get("digest")
            if g is not None and not g.is_alive(): log("watchdog: digest thread died, starting a new one"); THREADS["digest"] = digest.start(THREADS["nudge_send"], log, delay=5)
            rc = THREADS.get("recap")
            if rc is not None and not rc.is_alive(): log("watchdog: recap thread died, starting a new one"); THREADS["recap"] = recap.start(THREADS["nudge_send"], log, delay=5)
            n = THREADS.get("nudge")
            if n is not None and not n.is_alive(): log("watchdog: nudge thread died, starting a new one"); THREADS["nudge"] = nudge.start(THREADS["nudge_send"], log, delay=5)
            i = THREADS.get("idle")
            if i is not None and not i.is_alive(): log("watchdog: idle thread died, starting a new one"); THREADS["idle"] = idle.start(THREADS["nudge_send"], log, delay=5)
            w = THREADS.get("devwatch")
            if w is not None and not w.is_alive(): log("watchdog: devwatch thread died, starting a new one"); THREADS["devwatch"] = devwatch.start(THREADS["devwatch_send"], log, delay=5)
            o = THREADS.get("onboard")
            if o is not None and not o.is_alive(): log("watchdog: onboard thread died, starting a new one"); THREADS["onboard"] = onboard.start(THREADS["nudge_send"], log, delay=5)
        except Exception: log("watchdog error: " + traceback.format_exc().strip().splitlines()[-1])
        stuck_poll = time.time() - LAST_POLL[0] > 150
        stuck_job = BUSY and time.time() - min(BUSY.values()) > 600
        if stuck_poll or stuck_job:
            log(f"watchdog: {'polling' if stuck_poll else 'a reply'} stuck, restarting")
            os.execv(sys.executable, [sys.executable] + sys.argv)


def run():
    tg = TG(token()); me = tg.call("getMe", timeout=15); refs.SEND = tg.send
    if not me.get("ok"): sys.exit("getMe failed: check the token.")
    gate.public_wallets(); log(f"practice: migrated {practice.migrate_all()} users to public labels")
    log(f"{NAME} running as @{me['result'].get('username')}, polling"); set_commands(tg, gate.cfg().get("owner_chat_id")); set_profile(tg)
    off = None
    threading.Thread(target=_watchdog, daemon=True).start()
    # Background jobs run in their own daemon threads with their own timeouts; they never touch BUSY, so they can't trip the watchdog
    # or block polling. Every send goes through TG.call (30s timeout, errors logged).
    THREADS["launches"] = launches.start(lambda ch, t, btn, cb: tg.send(ch, t, btn, cb), log)
    THREADS["ord_send"] = (lambda ch, t, cb=None: tg.send(ch, gate.Html(gate.esc(t) + "\n\n<i>🎮 Practice mode · fake money only</i>"), None, cb))
    THREADS["orders"] = orders.start(THREADS["ord_send"], log)
    follows.start(lambda ch, t, btn, cb: tg.send(ch, t, btn, cb), log)
    threading.Thread(target=_win_loop, args=(tg,), daemon=True).start()
    practice.LOG = log
    threading.Thread(target=_tpsl_loop, args=(tg,), daemon=True).start()  # per-trade take-profit / stop-loss, every ~60s
    threading.Thread(target=_remind_loop, args=(tg,), daemon=True).start()  # competition 6h/1h reminders, off unless competition_reminders_enabled
    dexpaid.start(lambda ch, t, btn, cb: tg.send(ch, t, btn, cb), log)  # DEX Paid alerts: poll thread (~75s) + 2 check/send workers
    try:
        import myaccounts; THREADS["myaccounts"] = myaccounts.start(lambda ch, t, btn, cb: tg.send(ch, t, btn, cb), log)  # own signal accounts, Pro/Whale
    except Exception: log("myaccounts start error: " + traceback.format_exc().strip().splitlines()[-1])
    try:
        import pocketq; THREADS["pocketq"] = pocketq.start(log)  # Dec 2026 Netro Pocket: app write-offs run here, in the bot process, via practice.writeoff
    except Exception: log("pocketq start error: " + traceback.format_exc().strip().splitlines()[-1])
    follows.big_start(lambda ch, t, btn, cb: tg.send(ch, t, btn, cb), log)  # Big Follows, own thread, starts ~260s in  # follow alerts (owner + opted-in users), own thread, starts ~200s in
    alerts.start(lambda ch, t, btn, cb: tg.send(ch, t, btn, cb), log)  # one-time Big Follows invite, own thread, 08-21 WAT, ~20/min
    THREADS["fomo"] = fomo.start(lambda ch, t, btn, cb: tg.send(ch, t, btn, cb), log)  # call pumps: 2x/5x/10x after New launch
    THREADS["nudge_send"] = (lambda ch, t, btn, cb: tg.send(ch, t, btn, cb)); THREADS["nudge"] = nudge.start(THREADS["nudge_send"], log, delay=60)  # one-time 24h first-trade nudge, every ~15 min
    THREADS["digest"] = digest.start(THREADS["nudge_send"], log)  # Call pumps daily digest, 20:00 WAT
    THREADS["recap"] = recap.start(THREADS["nudge_send"], log)  # paused-user daily recap, 20:00 WAT, no-op unless RECAP_PAUSED / flag file
    THREADS["idle"] = idle.start(THREADS["nudge_send"], log, delay=30)  # 7-day inactivity pause notices, 08:00-21:00 WAT
    THREADS["devwatch_send"] = (lambda ch, t, cb: tg.send(ch, gate.Html(t), None, cb)); THREADS["devwatch"] = devwatch.start(THREADS["devwatch_send"], log)  # Dec 2026 dev sell alerts, own thread, ~75s, no-op unless DEVWATCH_ENABLED
    THREADS["onboard"] = onboard.start(THREADS["nudge_send"], log, delay=90)  # one 3h first-session reminder, 08:00-21:00 WAT
    PAY_TG[0] = tg; THREADS["usdc"] = tiers.start(lambda ch, t: tg.send(ch, t), log, tg)  # Step 2: USDC order poller, idle with no pending orders
    while True:
        try:
            LAST_POLL[0] = time.time()
            try: open(HEARTBEAT, "w").write(str(time.time()))  # outside supervisor (supervise.sh) restarts us if this goes stale
            except OSError: pass
            d = tg.call("getUpdates", {"offset": off, "timeout": 25, "allowed_updates": ["message", "callback_query", "pre_checkout_query"]}, timeout=(5, 35))
            for u in d.get("result", []):
                off = u["update_id"] + 1
                try:
                    try:
                        src = u.get("message") or u.get("callback_query") or {}
                        ch = (src.get("chat") or (src.get("message") or {}).get("chat") or {}).get("id")
                        if ch and ch > 0: mark_seen(ch); track_usage(ch, u); blocked.clear_blocked(ch)
                    except Exception: pass
                    if "message" in u: handle_message(tg, u["message"])
                    elif "callback_query" in u: handle_callback(tg, u["callback_query"])
                    elif "pre_checkout_query" in u: FAST.submit(tiers.pre_checkout, tg, u["pre_checkout_query"])
                except Exception: log("update error: " + traceback.format_exc().strip().splitlines()[-1])
            if not d.get("ok"): time.sleep(5)
            if BUSY and time.time() - min(BUSY.values()) > 600:
                log("watchdog: a reply was stuck over 10 min, restarting"); os.execv(sys.executable, [sys.executable] + sys.argv)
        except Exception:
            log("poll loop error: " + traceback.format_exc().strip().splitlines()[-1]); time.sleep(5)


def push_cards(scan, scan_file, owner_chat=None, sender=None):
    """Owner verdict cards for new non-test BUYs + practice copy fills. Returns owner messages; practice msgs go via sender."""
    c = gate.cfg(); seen = set(gate.load(SEEN, [])); done = set(); out = []; cache = {}
    for s in scan.get("swaps", []):
        if s.get("side") != "BUY" or gate.is_test(s.get("label")): continue
        key = f"{s['tx']}:{s['token']}"; tk = (s["wallet"], s["token"])
        if key in seen or tk in done: seen.add(key); continue
        seen.add(key); done.add(tk)
        g = cache.get(s["token"]) or gate.gate(s["token"], s["chain"], s["label"], scan_file); cache[s["token"]] = g
        if len(out) >= c.get("push_max_cards", 10): continue
        out.append((gate.card_text(g, alert_header(scan, s)), g["buttons"], None))
    gate.atomic_dump(sorted(seen), SEEN)
    for s in scan.get("swaps", []):  # gate verdicts for copy fills, incl. tokens already carded earlier
        if s["side"] == "BUY" and not gate.is_test(s.get("label")) and s["token"] not in cache:
            if any((practice.get(int(f[:-5])) or {}).get("copy", {}) and practice.get(int(f[:-5]))["copy"]["address"].lower() == s["wallet"].lower() for f in os.listdir(practice.DIR)):
                cache[s["token"]] = gate.gate(s["token"], s["chain"], s["label"], scan_file, narrative=False)
    closes = {}; fills = practice.copy_fills(scan, cache, closes)
    if sender:
        for chat, msgs in fills.items(): sender(chat, "\n\n".join(msgs), [practice.share_btn(closes[chat])] if chat in closes else None)
    log(f"push: {len(out)} owner cards, copy fills for {len(fills)} users")
    return out if sender else out + [("[practice] " + "\n".join(m), None, None) for _, m in fills.items()]


def alert_header(scan, s):
    same = [x for x in scan.get("swaps", []) if x["side"] == "BUY" and x["wallet"] == s["wallet"] and x["token"] == s["token"]]
    usd = sum(x.get("usd") or 0 for x in same); n = len(same); span = max(x["time"] for x in same) - min(x["time"] for x in same)
    sym = gate.esc((s.get("symbol") or "?").lstrip("$"))
    amt = f"{gate.usd_short(usd)} of " if usd else ""
    when = "" if n == 1 else f" ({n} buys in {max(1, round(span/60))} min)" if span >= 60 else f" ({n} buys in {span}s)"
    t = s.get("time_wat", "").split(" ")[1] if " " in s.get("time_wat", "") else ""
    return f"👀 <b>{gate.esc(s['label'])}</b> just bought {amt}${sym}{when}" + (f" · {t} WAT" if t else "")


def push(scan_file):
    tg = TG(token()); owner = gate.cfg().get("owner_chat_id")
    cards = push_cards(gate.load(scan_file, {}), scan_file, sender=lambda ch, t, cb=None: tg.send(ch, gate.Html(gate.esc(t) + "\n\n<i>🎮 Practice mode · fake money only</i>"), None, cb))
    if owner:
        for t, b, cb in cards: tg.send(owner, t, b, cb)
    elif cards: log("no owner yet: owner cards not sent")



# ---- Win cards ----
def win_share(d):
    """(caption, rows) for a win card: Share on X / Telegram (URL buttons) + Menu."""
    from urllib.parse import quote
    pct = f"+{d['pct']:,.0f}%" if d["pct"] >= 100 else f"+{d['pct']:.1f}%"
    sym = str(d["symbol"]).lstrip("$")
    text = f"Just hit {pct} on ${sym} practicing on @netrosignal_bot 🦊"
    x = "https://x.com/intent/post?text=" + quote(f"{text}\n{d['ref']}")
    t = f"https://t.me/share/url?url={quote(d['ref'])}&text={quote(text)}"
    cap = gate.Html(f"🏆 {pct} on ${gate.esc(sym)}! Save this image and attach it when you share. <i>Practice trade, fake money.</i>")
    return cap, [[{"text": "📤 Share on X", "url": x}], [{"text": "📲 Share on Telegram", "url": t}], [{"text": menu.HOME[0], "callback_data": menu.HOME[1]}]]


def win_photo(d, chat=None):
    if chat is not None and tiers.show_badge(chat): d = dict(d, whale=True)
    cap, kb = win_share(d); return Photo(card.win_card(d), cap, kb=kb)


def wincard(chat):
    """/wincard: card for the player's best closed trade."""
    d, err = practice.best_win(chat)
    if err: return [(err, None, [("📊 Portfolio", "m:port")])]
    return [(win_photo(d, chat), None, None)]


def _win_loop(tg):
    time.sleep(10)
    while True:
        try:
            for chat, d in practice.take_wins():
                try: tg.out(chat, win_photo(d, chat))
                except Exception: log("win card error: " + traceback.format_exc().strip().splitlines()[-1])
        except Exception: log("win loop error: " + traceback.format_exc().strip().splitlines()[-1])
        time.sleep(6)


def _remind_loop(tg):
    time.sleep(90)
    while True:
        try:
            ids, msg = practice.due_reminders()
            if ids: log(f"competition reminder: sending to {len(ids)} players")
            for ch in ids:
                try: tg.send(ch, msg, None, None); time.sleep(0.05)
                except Exception: log("remind send error: " + traceback.format_exc().strip().splitlines()[-1])
        except Exception: log("remind loop error: " + traceback.format_exc().strip().splitlines()[-1])
        time.sleep(60)


TPSL_STATE = {"runs": 0, "last": 0}


def _tpsl_loop(tg):
    time.sleep(30)
    while True:
        t0 = time.time()
        try:
            hits = practice.check_tpsl()
            TPSL_STATE["runs"] += 1; TPSL_STATE["last"] = t0
            if TPSL_STATE["runs"] == 1: log("tpsl: executor started")
            for chat, msg, idx in hits:
                try: tg.send(chat, gate.Html(gate.esc(msg) + "\n\n<i>🎮 Practice mode · fake money only</i>"), None, [practice.share_btn(idx), ("📊 Portfolio", "m:port"), menu.HOME])
                except Exception: log("tpsl send error: " + traceback.format_exc().strip().splitlines()[-1])
            while practice.AUTO_NOTICES:  # Nov 28 2026 owner auto_buy promote notices
                chat, msg = practice.AUTO_NOTICES.pop(0)
                try: tg.send(chat, gate.Html(gate.esc(msg) + "\n\n<i>🎮 Practice mode · fake money only</i>"), None, [("📊 Portfolio", "m:port"), menu.HOME])
                except Exception: log("autobuy notice send error: " + traceback.format_exc().strip().splitlines()[-1])
            if hits: log(f"tpsl: {sum('Take-profit' in m for _, m, _ in hits)} take-profit, {sum('Stop-loss' in m for _, m, _ in hits)} stop-loss sells in {time.time()-t0:.1f}s")
        except Exception: log("tpsl loop error: " + traceback.format_exc().strip().splitlines()[-1])
        time.sleep(max(5, 60 - (time.time() - t0)))


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter); sub = ap.add_subparsers(dest="cmd", required=True)
    sub.add_parser("run"); sub.add_parser("set-commands"); p = sub.add_parser("push"); p.add_argument("--scan-file", default=gate.SCAN)
    a = ap.parse_args()
    if a.cmd == "run": run()
    elif a.cmd == "push": push(a.scan_file)
    else: tg = TG(token()); set_commands(tg, gate.cfg().get("owner_chat_id")); set_profile(tg)


if __name__ == "__main__": main()
