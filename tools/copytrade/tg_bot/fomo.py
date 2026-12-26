"""Called-it FOMO alerts: when a New launch we flagged later hits 2x / 5x / 10x / 25x / 50x / 100x, ping users.
Auto-on for everyone (seen_users + owner). Opt out in Menu → Alerts. Ups only, each milestone once."""
import json, os, random, threading, time, traceback
import gate, gt, birdeye

HERE = gate.HERE
CALLS_P = os.path.join(HERE, "fomo_calls.json")
SUBS_P = os.path.join(HERE, "fomo_subs.json")  # {"off": {chat: t}, "min": {chat: 5|10|"digest"}}; missing = ON, all levels (2x)
HITS_P = os.path.join(HERE, "fomo_hits.json")  # {"YYYY-MM-DD" (WAT): {chain:token: {sym, chain, token, mult, mc, t}}} for the daily digest
CHOICES = (2, 5, 10, "digest")  # Call pumps frequency, missing = 2
EXPIRED_P = os.path.join(HERE, "fomo_expired.json")  # Oct 31 2026: dead calls moved here (undo: move back into fomo_calls.json)
FB_P = os.path.join(HERE, "fomo_fb.json")  # {"n": {chat: int}, "votes": [{t, chat, v}]}
FB_ROW = [("👍 Useful", "cf:u"), ("👎 Too many", "cf:t"), ("🔕 Off", "cf:o")]
TIP_ROW = [("🚀 New launches", "cf:l")]  # only shown when New launches is OFF
LOCK = threading.RLock()
LEVELS = (2, 5, 10, 25, 50, 100)
MAX_AGE_S = 48 * 3600  # only check calls under 48h old
EVERY_S = 180  # ~3 min between checks (Oct 30 2026: was 10 min; Dex batch 30 tokens/req keeps us far under ~300/min)
GT_GAP = 2.5    # seconds between our GeckoTerminal calls (free tier ~30/min shared with the rest of the bot)
LEGACY_PER_CYCLE = 8   # old calls (no pair) upgraded per cycle; 2 GT calls each
VERIFY_PER_CYCLE = 4   # new Dex-priced calls re-based to the pool's call-minute price (1 GT call each)
RATE = 25      # Telegram sends per second, global for this fanout
WORKERS = 6    # parallel senders
MIN_LIQ = 5000 # pair liquidity (USD) needed at call and at ping
MAX_OFF = 1.5  # baseline vs second source / MC ratio tolerance
DEAD_LIQ = 1000       # Oct 31 2026: pool under $1k (or gone) counts as dead for the unreadable clock
EXPIRE_S = 4 * 3600   # expire a call only after it stayed dead this long (clock resets on any good read)
GT_CONFIRM_BATCHES = 4  # GeckoTerminal multi-pool reads (30 pools each) per cycle before expiring (429 = defer, never dead)
MSG = {
    2: "👀 ${sym} just 2x'd since we called it. Still early?",
    5: "🔥 ${sym} is 5x from when Netro Signal flagged it. You saw it first.",
    10: "🚀 ${sym} hit 10x since the call. This is the one that got away, or the one you caught.",
    25: "⚡ ${sym} is 25x since we called it. This one kept running.",
    50: "🏆 ${sym} just hit 50x from the call. Rare one.",
    100: "👑 ${sym} is 100x since Netro Signal flagged it. Absolute monster.",
}

# Softened copy for users who never got the original New launch ping.
MSG_SOFT = {
    2: "👀 ${sym} just 2x'd from our call. Still early?",
    5: "🔥 ${sym} is 5x from when Netro Signal flagged it.",
    10: "🚀 ${sym} hit 10x from the call.",
    25: "⚡ ${sym} is 25x from the call. This one kept running.",
    50: "🏆 ${sym} just hit 50x from the call. Rare one.",
    100: "👑 ${sym} is 100x from when Netro Signal flagged it. Absolute monster.",
}

SHORT = {"solana": "sol", "robinhood": "rh", "hyperevm": "hype", "base": "base"}
STATE = {"last_cycle": None, "last_stats": None}


def _calls():
    return gate.load(CALLS_P, {})


def _save_calls(d):
    gate.atomic_dump(d, CALLS_P)


def _subs():
    s = gate.load(SUBS_P, None) or {}
    s.setdefault("off", {})
    return s


def _save_subs(s):
    gate.atomic_dump(s, SUBS_P)


def is_on(chat, owner=False):
    """Default ON for everyone. Explicit opt-out in fomo_subs.json off{} turns it off."""
    return str(chat) not in _subs().get("off", {})


def set_on(chat, on):
    with LOCK:
        s = _subs(); k = str(chat)
        if on: s["off"].pop(k, None)
        else: s["off"][k] = time.time()
        _save_subs(s)


def level_of(chat):
    """2 (all), 5, 10, 'digest' or 'off'. Missing = 2, so nobody's alerts change by default."""
    s = _subs(); k = str(chat)
    if k in s.get("off", {}): return "off"
    v = (s.get("min") or {}).get(k, 2)
    return v if v in CHOICES else 2


def set_level(chat, v):
    """v in 2|5|10|'digest'|'off'. Off = the old off. Any other choice turns Call pumps back on."""
    if v == "off": return set_on(chat, False)
    if v not in CHOICES: return
    with LOCK:
        s = _subs(); k = str(chat); s["off"].pop(k, None); m = s.setdefault("min", {})
        if v == 2: m.pop(k, None)
        else: m[k] = v
        _save_subs(s)


def wants_live(chat, level, subs=None):
    """True if this chat should get a live card for a hit at this level."""
    s = subs or _subs(); k = str(chat)
    if k in s.get("off", {}): return False
    v = (s.get("min") or {}).get(k, 2)
    if v == "digest": return False
    return level >= (v if v in (2, 5, 10) else 2)


def digest_chats(subs=None):
    s = subs or _subs()
    return [int(k) for k, v in (s.get("min") or {}).items() if v == "digest" and k not in s.get("off", {}) and k.lstrip("-").isdigit()]


def level_counts(chats=None):
    """For /metrics: how many users on each setting (chats = everyone we know)."""
    s = _subs(); out = {"all": 0, "5x": 0, "10x": 0, "digest": 0, "off": 0}
    for c in (chats if chats is not None else recipients_all()):
        v = ("off" if str(c) in s["off"] else (s.get("min") or {}).get(str(c), 2))
        out[{2: "all", 5: "5x", 10: "10x", "digest": "digest", "off": "off"}.get(v, "all")] += 1
    return out


def note_hit(rec, mult, mc, now=None):
    """Remember today's best multiple per token (WAT day) for the 8pm digest."""
    from datetime import datetime
    now = now or time.time(); day = datetime.fromtimestamp(now, gate.LAGOS).strftime("%Y-%m-%d")
    key = f"{rec.get('chain')}:{(rec.get('token') or '').lower()}"
    with LOCK:
        h = gate.load(HITS_P, None) or {}
        for d in sorted(h)[:-3]: h.pop(d, None)  # keep 3 days
        dd = h.setdefault(day, {}); old = dd.get(key)
        if not old or mult > old.get("mult", 0):
            dd[key] = {"sym": (rec.get("symbol") or "?").lstrip("$"), "chain": rec.get("chain"), "token": rec.get("token"), "mult": round(float(mult), 2), "mc": mc, "t": now}
        gate.atomic_dump(h, HITS_P)


def _fb():
    d = gate.load(FB_P, None) or {}
    d.setdefault("n", {})
    d.setdefault("votes", [])
    return d


def _save_fb(d):
    gate.atomic_dump(d, FB_P)


def note_send(chat):
    """Bump this chat's Call pump send count. Returns the new count (1, 2, 3, ...)."""
    with LOCK:
        d = _fb(); k = str(chat)
        n = int(d["n"].get(k, 0) or 0) + 1
        d["n"][k] = n
        _save_fb(d)
        return n


def vote(chat, v):
    """Record feedback. v is useful | too_many | off. Off also turns Call pumps off for that chat."""
    if v not in ("useful", "too_many", "off"):
        return
    with LOCK:
        d = _fb()
        try:
            cid = int(chat)
        except (TypeError, ValueError):
            cid = chat
        d["votes"].append({"t": time.time(), "chat": cid, "v": v})
        _save_fb(d)
    # Nov 2026: Too many / Off no longer turn off right away; bot.py shows the catch screen (5x / digest / turn off anyway)


def command(chat, args, owner=False):
    """Optional /callpumps on|off. Main path is Menu → Alerts."""
    a = [x.lower() for x in (args or [])]
    if a and a[0] in ("on", "off"):
        set_on(chat, a[0] == "on")
        if a[0] == "on":
            try:
                import onboard
                onboard.mark_alert(chat)
            except Exception:
                pass
        return ("📈 Call pumps on. I'll ping you when a launch we flagged hits 2x, 5x, 10x, 25x, 50x or 100x."
                if is_on(chat) else "🔕 Call pumps off. Turn back on anytime in Menu → Alerts.")
    on = is_on(chat, owner)
    return (f"📈 Call pumps alerts are {'on' if on else 'off'} for you.\n\n"
            "When Netro Signal flags a new launch, I remember the price. If it later hits 2x, 5x, 10x, 25x, 50x or 100x, I ping you.\n\n"
            "/callpumps on or /callpumps off\nOr tap it in Menu → Alerts.")


def _dex_pairs(chain, tokens):
    """Batch DexScreener tokens/v1 (30 per call). Returns {token_lower: [pairs on that chain]}. Missing on error."""
    import practice
    out = {}
    failed = set()
    _dex_pairs.failed = failed  # tokens whose batch request failed (429/error): unknown, not dead
    toks = list(dict.fromkeys(t for t in tokens if t))
    for i in range(0, len(toks), 30):
        grp = toks[i:i + 30]
        try:
            r = practice.S.get(f"https://api.dexscreener.com/tokens/v1/{chain}/" + ",".join(grp), timeout=20)
            if r.status_code == 429:
                time.sleep(10); r = practice.S.get(f"https://api.dexscreener.com/tokens/v1/{chain}/" + ",".join(grp), timeout=20)
            if r.status_code != 200: failed.update(x.lower() for x in grp)
            ps = r.json() if r.status_code == 200 else []
        except Exception:
            failed.update(x.lower() for x in grp); ps = []
        for p in ps or []:
            try:
                if p.get("chainId") != chain or not p.get("priceUsd"): continue
                out.setdefault(p["baseToken"]["address"].lower(), []).append(p)
            except Exception:
                continue
        time.sleep(0.25)  # Dex allows ~300/min
    return out


_GT_LK = threading.Lock(); _GT_NEXT = [0.0]


def _gt_get(url, params=None, ttl=gt.PRICE_TTL, wait=20.0):
    """One GeckoTerminal GET via the shared gt.py limiter/cache. None on error/429/no slot."""
    return gt.get_json(url, params, ttl=ttl, wait=wait, timeout=10)


def _gt_net(chain):
    try:
        import practice
        return practice.GT_PRICE_NET.get(chain)
    except Exception:
        return None


def _gt_pool_px(chain, pair):
    """Live price of this exact pool from GeckoTerminal (base token USD). None if unknown."""
    net = _gt_net(chain)
    if not net or not pair: return None
    j = _gt_get(f"https://api.geckoterminal.com/api/v2/networks/{net}/pools/{pair}", wait=0)  # alert path: never queue
    try:
        px = float(((j or {}).get("data") or {}).get("attributes", {}).get("base_token_price_usd") or 0)
        return px if px > 0 else None
    except (TypeError, ValueError):
        return None


def _gt_pools_state(chain, pairs):
    """GeckoTerminal multi-pool read (<= 30 pools, 1 request). {pair_lower: 'alive'|'dead'}; pools missing from
    a good answer are 'dead'. None on 429/error/no GT network (unknown: never counts as dead)."""
    import practice
    net = _gt_net(chain)
    if not net or not pairs: return None
    try:
        r = gt.get(f"https://api.geckoterminal.com/api/v2/networks/{net}/pools/multi/" + ",".join(pairs), ttl=300, wait=20.0, timeout=15)
        if r is None: return None
        if r.status_code == 404: return {x.lower(): "dead" for x in pairs}
        if r.status_code != 200: return None
        out = {x.lower(): "dead" for x in pairs}
        for it in r.json().get("data") or []:
            a = it.get("attributes") or {}
            ad = (a.get("address") or "").lower()
            if ad in out: out[ad] = "dead" if float(a.get("reserve_in_usd") or 0) < DEAD_LIQ else "alive"
        return out
    except Exception:
        return None


def _expire(keys, now, log):
    """Move dead calls to fomo_expired.json (kept for undo), drop them from fomo_calls.json."""
    if not keys: return 0
    with LOCK:
        cur = _calls(); ex = gate.load(EXPIRED_P, {})
        n = 0
        for k in keys:
            if k in cur:
                r = cur.pop(k); r["expired_at"] = now; r["expire_why"] = "unreadable >= %dh, Dex dead + GT dead" % (EXPIRE_S // 3600)
                ex[k] = r; n += 1
        if n: gate.atomic_dump(ex, EXPIRED_P); _save_calls(cur)
    return n


def _be_px_at(chain, pair, t):
    """Birdeye 1m pair OHLCV price at epoch t, or None."""
    if not birdeye.allowed() or not pair or not t:
        return None
    try:
        cs = birdeye.ohlcv_pair(chain, pair, typ="1m", time_from=int(t) - 600, time_to=int(t) + 60) or []
        c = [x for x in cs if x["t"] <= t]
        if not c or t - c[-1]["t"] > 600:
            return None
        x = c[-1]
        px = float(x["o"] if t - x["t"] < 60 else x["c"])
        return px if px > 0 else None
    except Exception:
        return None


def _be_high_since(chain, pair, t):
    """Highest Birdeye 15m close/high since epoch t, or None."""
    if not birdeye.allowed() or not pair or not t:
        return None
    try:
        cs = birdeye.ohlcv_pair(chain, pair, typ="15m", time_from=int(t) - 900, time_to=int(time.time())) or []
        hs = [float(x["h"]) for x in cs if x["t"] + 900 > t and x.get("h")]
        return max(hs) if hs else None
    except Exception:
        return None


def _px_at(chain, pair, t):
    """(price, src) at epoch t. Birdeye first when allowed, else GeckoTerminal."""
    px = _be_px_at(chain, pair, t)
    if px:
        return px, "birdeye_ohlcv"
    px = _gt_px_at(chain, pair, t)
    return (px, "gt_ohlcv") if px else (None, None)


def _gt_px_at(chain, pair, t):
    """Pool price at epoch t from 1-minute OHLCV (open of the candle containing t). None if no data."""
    net = _gt_net(chain)
    if not net or not pair: return None
    j = _gt_get(f"https://api.geckoterminal.com/api/v2/networks/{net}/pools/{pair}/ohlcv/minute",
                {"aggregate": 1, "limit": 5, "before_timestamp": int(t) + 60, "currency": "usd", "token": "base"}, ttl=gt.STATIC_TTL)  # past candles don't change
    try:
        L = sorted(j["data"]["attributes"]["ohlcv_list"])
        c = [x for x in L if x[0] <= t]
        if not c or t - c[-1][0] > 600: return None  # no trade within 10 min of the call: no trustworthy baseline
        x = c[-1]
        return float(x[1] if t - x[0] < 60 else x[4]) or None
    except Exception:
        return None


def _gt_high_since(chain, pair, t):
    """Highest pool price since epoch t (15-minute candles, covers ~10 days). None if no data."""
    net = _gt_net(chain)
    j = _gt_get(f"https://api.geckoterminal.com/api/v2/networks/{net}/pools/{pair}/ohlcv/minute",
                {"aggregate": 15, "limit": 1000, "currency": "usd", "token": "base"}, ttl=300)
    try:
        L = j["data"]["attributes"]["ohlcv_list"]
        hs = [float(x[2]) for x in L if x[0] + 900 > t]
        return max(hs) if hs else None
    except Exception:
        return None


def _liq(p):
    return float((p.get("liquidity") or {}).get("usd") or 0)


def _mc(p):
    try:
        v = float(p.get("marketCap") or p.get("fdv") or 0)
        return v if v > 0 else None
    except (TypeError, ValueError):
        return None


def record(chain, token, symbol=None, call_px=None, verdict=None):
    """Remember a New launch call on one specific Dex pair (pair, price, MC, liquidity).
    Skip if no Dex pair with >= MIN_LIQ, or if a second source disagrees with that pair's price by >1.5x."""
    key = f"{chain}:{(token or '').lower()}"
    if not chain or not token: return False
    with LOCK:
        d0 = _calls()
        if key in d0:  # Oct 31 2026: old call saved without a verdict: store it now so the SKIP label is reliable
            if verdict and not d0[key].get("verdict"):
                d0[key]["verdict"] = verdict; d0[key]["verdict_late"] = time.time(); _save_calls(d0)
            return False
    ps = _dex_pairs(chain, [token]).get(token.lower()) or []
    if not ps: return False
    p = max(ps, key=_liq)
    px = float(p["priceUsd"]); liq = _liq(p)
    if px <= 0 or liq < MIN_LIQ: return False
    dex_px = px; src = "dex"
    gpx = None
    if birdeye.allowed():
        try:
            gpx = birdeye.price(chain, token, wait=0)
        except Exception:
            gpx = None
        if gpx and 0.2 <= gpx / dex_px <= 5:
            px = gpx; src = "birdeye"
    if src == "dex":
        gpx = _gt_pool_px(chain, p.get("pairAddress"))  # Oct 30 2026: Dex priceUsd lags 1-2 min on fast launches
        if gpx and 0.2 <= gpx / dex_px <= 5:
            px = gpx; src = "gt_pool"
        else:
            try:  # no pool reading: old cross-check with GeckoTerminal token price (cached, rate-limited in practice)
                import practice
                g = practice._gt_price(token, chain, wait=0)  # alert path: never queue
                if g and g[0] > 0 and not (1 / MAX_OFF <= px / float(g[0]) <= MAX_OFF): return False
            except Exception:
                pass
    mc = _mc(p)
    if mc and src in ("gt_pool", "birdeye"): mc = mc * px / dex_px  # same supply, MC at the pool price we used
    sym = (symbol or p["baseToken"].get("symbol") or "?").lstrip("$")
    with LOCK:
        d = _calls()
        if key in d: return False
        d[key] = {"chain": chain, "token": token, "symbol": sym, "call_px": px, "pair": p.get("pairAddress"),
                  "call_mc": mc, "call_liq": liq, "t": time.time(), "hit": [], "v": 2, "px_src": src, "dex_px": dex_px, "verdict": verdict}
        _save_calls(d)
    return True


def _seen_chats():
    s = gate.load(os.path.join(HERE, "seen_users.json"), [])
    out = []
    for k in s:
        k = str(k)
        if k.lstrip("-").isdigit() and not k.startswith("-"):
            out.append(int(k))
    return out


def recipients(owner=None):
    """Everyone in seen_users (and owner), minus opt-outs. Private chats only."""
    if owner is None: owner = gate.cfg().get("owner_chat_id")
    chats = set(_seen_chats())
    if owner: chats.add(int(owner) if str(owner).lstrip("-").isdigit() else owner)
    off = set(_subs().get("off", {}))
    return [c for c in chats if str(c) not in off]


def recipients_all(owner=None):
    if owner is None: owner = gate.cfg().get("owner_chat_id")
    chats = set(_seen_chats())
    if owner: chats.add(int(owner) if str(owner).lstrip("-").isdigit() else owner)
    return sorted(chats, key=str)


def recipients_for(level, owner=None):
    """Live card recipients for a hit at this level: not off, not digest, min <= level, not paused."""
    s = _subs()
    out = [c for c in recipients(owner) if wants_live(c, level, s)]
    try:
        import idle
        out = [c for c in out if not idle.is_paused(c)]
    except Exception:
        pass
    return out



def _launches_on(chat):
    """True if this chat has New launches subscribed (explicit on). Missing/never = off for non-owner."""
    try:
        import launches
        return bool(launches.sub_of(chat).get("on"))
    except Exception:
        return False


def enable_launches(chat):
    """Turn New launches on with existing chains/max defaults. Idempotent. Returns True if newly enabled."""
    import launches
    s = launches.sub_of(chat)
    was = bool(s.get("on"))
    if not was:
        s["on"] = True
        launches.put_sub(chat, s)
    return not was


def _mcs(x):
    try:
        import practice
        return practice.mc_fmt(x) or "?"
    except Exception:
        return "?"


def _card(rec, level, launches_on=True, mc_now=None):
    sym = gate.esc((rec.get("symbol") or "?").lstrip("$"))
    chain = rec.get("chain") or ""
    token = rec.get("token") or ""
    body = (MSG if launches_on else MSG_SOFT)[level].replace("${sym}", f"${sym}")
    skip = rec.get("verdict") == "SKIP"
    L = [body, ""]
    if skip: body = body.replace(" Still early?", "")
    if skip: L = [body, "⚠️ We marked this SKIP. It pumped anyway. High risk.", ""]
    if rec.get("call_mc") and mc_now:
        L.append(f"MC at call {_mcs(rec['call_mc'])} → MC now {_mcs(mc_now)}")
    L += [f"on {gate.esc(gate.chain_name(chain))}", f"<code>{gate.esc(token)}</code>"]
    short = SHORT.get(chain, chain[:4])
    cb = []
    ls = f"ls:cp:{short}:{token}"
    if len(ls) <= 64 and not skip:
        cb.append(("🎮 Practice snipe ($50)", ls))  # pair is live with >= MIN_LIQ, checked just before send
    cb.append(("📊 Portfolio", "m:port"))
    if str(rec.get("px_src") or "").startswith("birdeye"):
        L.append('<i>Data by <a href="https://birdeye.so/data-api?utm_source=partner&amp;utm_medium=tg&amp;utm_campaign=netrosignal">Birdeye</a></i>')  # Kate UTM link, 26 Dec 2026
    elif str(rec.get("px_src") or "").startswith("gt"):
        L.append(birdeye.GT_CREDIT)
    return gate.Html("\n".join(L)), None, [cb]


class _Rate:
    """Simple global limiter: at most RATE sends per second across workers."""
    def __init__(self, n):
        self.gap = 1.0 / n; self.next = time.time(); self.lk = threading.Lock()
    def wait(self):
        with self.lk:
            now = time.time(); t = max(now, self.next); self.next = t + self.gap
        d = t - time.time()
        if d > 0: time.sleep(d)


def _fanout(send, rec, level, chats, log, mc_now=None):
    """Send one card per chat, WORKERS in parallel, capped at RATE/s. Launches-off users get softened copy
    + New launches tip button. Every 5th send count still gets the Useful/Too many/Off feedback row."""
    from concurrent.futures import ThreadPoolExecutor
    rl = _Rate(RATE)
    cards = {lon: _card(rec, level, launches_on=lon, mc_now=mc_now) for lon in (True, False)}

    def one(c):
        try:
            try:
                import noise  # Nov 20 2026: hide SKIP pumps by default + daily cap
                ok_n, note = noise.allow(c, rec.get("verdict"))
                if not ok_n:
                    if note: send(c, note, None, None)
                    return 0
            except Exception: pass
            lon = _launches_on(c)
            txt, btn, cb = cards[lon]
            cnt = note_send(c)
            rows = list(cb) if cb else []
            if not lon: rows = rows + [list(TIP_ROW)]
            if cnt % 5 == 0: rows = rows + [list(FB_ROW)]
            rl.wait()
            d = send(c, txt, btn, rows)
            ok = 1 if (not isinstance(d, dict) or d.get("ok", True)) else 0
            if ok:
                try:
                    import dashlog
                    dashlog.log_send(c, "call_pumps", rec.get("token"), rec.get("symbol"), rec.get("chain"), rec.get("verdict"), level=level, call_ts=rec.get("t"))
                except Exception: pass
            return ok
        except Exception:
            return 0
    with ThreadPoolExecutor(max_workers=WORKERS, thread_name_prefix="fomo-send") as ex:
        return sum(ex.map(one, chats))


def _pair_now(rec, ps):
    """Same pair as the call, from a batch result. None if gone."""
    pa = (rec.get("pair") or "").lower()
    for p in ps or []:
        if (p.get("pairAddress") or "").lower() == pa: return p
    return None


MAX_MULT, MAX_MC_LIQ = 1000, 1000


def _ok_move(rec, p):
    """(mult, mc_now) if this pair reading is trustworthy, else None."""
    if not p: return None
    try: px = float(p["priceUsd"])
    except Exception: return None
    call_px = float(rec.get("call_px") or 0)
    if px <= 0 or call_px <= 0 or _liq(p) < MIN_LIQ: return None
    mult = px / call_px
    if mult > MAX_MULT: return None  # Oct 31 2026: rugged/drained pools print absurd multiples (Brilliant x21.8M)
    mc_now, mc0 = _mc(p), rec.get("call_mc")
    if mc_now and mc_now / max(_liq(p), 1) > MAX_MC_LIQ: return None  # MC can't be 1000x the pool
    if mc_now and mc0:  # price move must agree with MC move (catches wrong baselines / supply quirks)
        mm = mc_now / mc0
        if not (1 / MAX_OFF <= mult / mm <= MAX_OFF): return None
    return mult, mc_now


def cycle(send=None, dry=False, log=print, pairs_fn=None):
    """Check open calls (< 48h, v2 with a pair) for 2x..100x on the SAME pair as the call.
    Sends only the highest newly reached level, after a fresh re-read. pairs_fn(chain, tokens) for tests.
    dry=True: no sends, no state change; st['would'] lists what would alert."""
    now = time.time()
    st = {"open": 0, "legacy": 0, "checked": 0, "unreadable": 0, "hits": 0, "sent": 0, "dropped": 0, "skipped": 0, "errors": 0, "autofake": 0, "upgraded": 0, "expired": 0, "secs": 0}
    would = []
    bad_set, bad_clear, to_check = {}, set(), []
    with LOCK:
        d = _calls()
        keep = {k: r for k, r in d.items() if now - r.get("t", 0) <= MAX_AGE_S and 100 not in (r.get("hit") or [])}
        st["dropped"] = len(d) - len(keep)
        if not dry and len(keep) != len(d): _save_calls(keep)
        d = keep
    live = {k: r for k, r in d.items() if r.get("pair") and r.get("v") == 2}
    st["legacy"] = len(d) - len(live)  # old calls without a pair: never alert (no trustworthy baseline)
    st["open"] = len(live)
    if not live: return st
    get = pairs_fn or _dex_pairs
    by = {}
    for k, r in live.items(): by.setdefault(r["chain"], []).append(r["token"])
    batch = {}
    for ch, toks in by.items():
        for t, ps in get(ch, toks).items(): batch[(ch, t)] = ps
    owner = gate.cfg().get("owner_chat_id")
    chats = None
    failed = getattr(get, "failed", set()) if get is _dex_pairs else set()
    for k, rec in list(live.items()):
        try:
            pnow = _pair_now(rec, batch.get((rec["chain"], rec["token"].lower())))
            m = _ok_move(rec, pnow)
            if not m:
                st["unreadable"] += 1  # pair gone, liq < MIN_LIQ, or price/MC disagree
                if rec["token"].lower() in failed: continue  # fetch failed (429/error): unknown, clock untouched
                if pnow is None or _liq(pnow) < DEAD_LIQ:  # truly dead on Dex: start/keep the clock
                    bs = rec.get("bad_since")
                    if not bs: bad_set[k] = now
                    elif now - bs >= EXPIRE_S: to_check.append(k)
                elif rec.get("bad_since"): bad_clear.add(k)  # pool still there: not dead, reset
                continue
            if rec.get("bad_since"): bad_clear.add(k)  # readable again: reset the clock
            st["checked"] += 1
            hit = list(rec.get("hit") or [])
            new = [lv for lv in LEVELS if lv not in hit and m[0] >= lv]
            if not new: continue
            if rec.get("px_src") == "dex" and not dry:  # Oct 31 2026: re-base a Dex-lagged start price to the pool's call-minute price before alerting
                base, bsrc = _px_at(rec["chain"], rec.get("pair"), float(rec["t"]))
                old = float(rec.get("call_px") or 0)
                if base and old > 0 and 0.2 <= base / old <= 5:
                    with LOCK:
                        cur = _calls()
                        if k in cur and not cur[k].get("hit"):
                            cur[k]["call_px"] = base; cur[k]["px_src"] = bsrc; cur[k]["px_verified"] = now
                            if cur[k].get("call_mc"): cur[k]["call_mc"] = cur[k]["call_mc"] * base / old
                            _save_calls(cur); rec = dict(cur[k])
                    m = _ok_move(rec, _pair_now(rec, batch.get((rec["chain"], rec["token"].lower()))))
                    if not m: continue
                    new = [lv for lv in LEVELS if lv not in hit and m[0] >= lv]
                    if not new: continue
            # fresh re-read right before sending
            m2 = _ok_move(rec, _pair_now(rec, get(rec["chain"], [rec["token"]]).get(rec["token"].lower())))
            if not m2: st["skipped"] += 1; continue
            new = [lv for lv in new if m2[0] >= lv]
            if not new: st["skipped"] += 1; continue
            top = max(new); st["hits"] += 1
            would.append(f"${rec.get('symbol', '?')} {top}x (x{m2[0]:.2f}, MC {_mcs(rec.get('call_mc'))} → {_mcs(m2[1])})")
            if dry or not send: continue
            chats = recipients_for(top, owner)  # Nov 2026: per-user min level; digest users get no live card
            # mark first so a crash mid-fanout never double-pings
            with LOCK:
                cur = _calls()
                if k in cur:
                    cur[k]["hit"] = sorted(set(hit) | set(new)); _save_calls(cur)
            try: note_hit(rec, m2[0], m2[1])
            except Exception: pass
            n = _fanout(send, rec, top, chats, log, mc_now=m2[1])
            st["sent"] += n
            log(f"fomo: token ${rec.get('symbol', '?')} {top}x (call=${float(rec['call_px']):g} now x{m2[0]:.2f} mc {rec.get('call_mc')}->{m2[1]}) -> {n} users")
            if 2 in new:  # auto fake-buy at first 2x only, Dex MC under $500k (practice only)
                try:
                    import practice
                    an, _ = practice.autofake_fanout_call2x(rec["token"], rec.get("chain"), m2[1], rec.get("symbol"), send=send, dry=False)
                    st["autofake"] += an
                    if an: log(f"fomo autofake: ${rec.get('symbol', '?')} 2x mc={m2[1]} -> {an} users")
                except Exception:
                    pass
        except Exception:
            st["errors"] += 1
            log("fomo check error: " + traceback.format_exc().strip().splitlines()[-1])
    if not dry and (bad_set or bad_clear):
        with LOCK:
            cur = _calls()
            for k, t in bad_set.items():
                if k in cur and not cur[k].get("bad_since"): cur[k]["bad_since"] = t
            for k in bad_clear:
                if k in cur: cur[k].pop("bad_since", None)
            _save_calls(cur)
    dead = []
    due = sorted(to_check, key=lambda k: live[k].get("bad_since") or 0)
    nodex = [k for k in due if not _gt_net(live[k]["chain"])]
    dead += nodex  # Dex is the only source for this chain
    groups = {}
    for k in due:
        if k not in nodex: groups.setdefault(live[k]["chain"], []).append(k)
    asks = 0
    for ch, ks in groups.items():
        for i in range(0, len(ks), 30):
            if asks >= GT_CONFIRM_BATCHES: break
            grp = ks[i:i + 30]; asks += 1
            g = _gt_pools_state(ch, [live[k]["pair"] for k in grp])
            if g is None: asks = GT_CONFIRM_BATCHES; break  # GT busy (429/error): retry next cycle, never dead
            alive = []
            for k in grp:
                if g.get(live[k]["pair"].lower()) == "alive": alive.append(k)
                else: dead.append(k)  # 404/absent from GT's answer, or reserve < DEAD_LIQ
            if alive and not dry:  # GT can still read it: reset the clock
                with LOCK:
                    cur = _calls()
                    for k in alive:
                        if k in cur: cur[k].pop("bad_since", None)
                    _save_calls(cur)
    if dry: st["would_expire"] = dead; st["due"] = len(to_check)
    else: st["expired"] = _expire(dead, now, log)
    if not dry:
        try: st["upgraded"] = upgrade_legacy(d, now, get)
        except Exception: log("fomo legacy upgrade error: " + traceback.format_exc().strip().splitlines()[-1])
    if dry: st["would"] = would
    st["secs"] = round(time.time() - now)
    return st


def upgrade_legacy(d, now, get=None, n=LEGACY_PER_CYCLE):
    """Old calls saved without a pair (pre-v2) never got checked. Give them a pair and an honest start price:
    the pool's price at the call minute (GeckoTerminal 1m OHLCV). Levels already passed since the call are
    marked hit silently, so nobody gets a late ping for an old move. Newest first, n per cycle."""
    get = get or _dex_pairs
    done = verify_new(d, now)
    leg = [(k, r) for k, r in d.items() if not (r.get("pair") and r.get("v") == 2) and r.get("up_tries", 0) < 2]
    leg.sort(key=lambda kr: -(kr[1].get("t") or 0)); leg = leg[:n]
    if not leg: return done
    by = {}
    for k, r in leg: by.setdefault(r["chain"], []).append(r["token"])
    batch = {}
    for ch, toks in by.items():
        for t, ps in get(ch, toks).items(): batch[(ch, t)] = ps
    upd = {}
    for k, r in leg:
        ps = [p for p in batch.get((r["chain"], r["token"].lower())) or [] if _liq(p) >= MIN_LIQ]
        new = None
        if ps:
            p = max(ps, key=_liq); pair = p.get("pairAddress"); t = float(r.get("t") or 0)
            base, bsrc = _px_at(r["chain"], pair, t) if t else (None, None)
            hi = (_be_high_since(r["chain"], pair, t) if bsrc and str(bsrc).startswith("birdeye") else _gt_high_since(r["chain"], pair, t)) if base else None
            try: px_now = float(p["priceUsd"])
            except Exception: px_now = 0
            if base and px_now > 0:
                peak = max(hi or 0, px_now) / base
                mc_now = _mc(p)
                new = {"pair": pair, "legacy_px": r.get("call_px"), "call_px": base, "call_mc": (mc_now * base / px_now) if mc_now else None,
                       "call_liq": None, "v": 2, "px_src": (bsrc + "_upgrade") if bsrc else "gt_ohlcv_upgrade", "upgraded": now,
                       "hit": sorted(set(r.get("hit") or []) | {lv for lv in LEVELS if peak >= lv})}
        upd[k] = new
    with LOCK:
        cur = _calls()
        for k, new in upd.items():
            if k not in cur: continue
            if new: cur[k].update(new); done += 1
            else: cur[k]["up_tries"] = cur[k].get("up_tries", 0) + 1
        _save_calls(cur)
    return done


def loop(send, log):
    time.sleep(50 + random.uniform(0, 10))  # after launches (20s) / dexpaid (40s)
    while True:
        t0 = time.time()
        try:
            st = cycle(send, log=log)
            STATE["last_cycle"] = time.time(); STATE["last_stats"] = st
            log("fomo: " + ", ".join(f"{k}={v}" for k, v in st.items()))
        except Exception:
            log("fomo error: " + traceback.format_exc().strip().splitlines()[-1])
        time.sleep(max(60, EVERY_S - (time.time() - t0)) + random.uniform(0, 15))


def start(send, log):
    th = threading.Thread(target=loop, args=(send, log), daemon=True, name="fomo"); th.start(); return th


def verify_new(d, now, n=VERIFY_PER_CYCLE):
    """New calls priced from Dex (GT hadn't indexed the pool yet) get re-based to the pool's price in the
    call minute from GT 1m OHLCV, once GT has it (3 min to 3 h after the call). Only before any alert went out."""
    todo = [(k, r) for k, r in d.items() if r.get("v") == 2 and r.get("px_src") == "dex" and not r.get("hit")
            and 180 <= now - (r.get("t") or 0) <= 3 * 3600 and r.get("vf_tries", 0) < 4]
    todo.sort(key=lambda kr: kr[1].get("t") or 0); todo = todo[:n]
    res = {}
    for k, r in todo:
        res[k] = _px_at(r["chain"], r.get("pair"), float(r["t"]))
    done = 0
    with LOCK:
        cur = _calls()
        for k, got in res.items():
            r = cur.get(k)
            if not r or r.get("hit"): continue
            base, bsrc = got if isinstance(got, tuple) else (got, "gt_ohlcv")
            old = float(r.get("call_px") or 0)
            if base and old > 0 and 0.2 <= base / old <= 5:
                r["call_px"] = base; r["px_src"] = bsrc or "gt_ohlcv"; r["px_verified"] = now
                if r.get("call_mc"): r["call_mc"] = r["call_mc"] * base / old
                done += 1
            else:
                r["vf_tries"] = r.get("vf_tries", 0) + 1
        if res: _save_calls(cur)
    return done
