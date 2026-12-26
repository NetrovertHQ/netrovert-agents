"""Launch alerts ("sniping" without keys): find brand-new tokens on free sources, run our safety check, and tell
subscribers about the ones that pass the basics. Nobody's money moves: the card only has links to swap in your own wallet
and a Practice snipe button for fake money.
Sources (free): DexScreener latest token profiles + boosts, GeckoTerminal new pools, pump.fun graduations (unofficial, best effort)."""
import random
import json, os, threading, time, traceback
from concurrent.futures import ThreadPoolExecutor, wait
import requests
import gate, gt, dashlog, birdeye, noise

HERE = gate.HERE
SUBS = os.path.join(HERE, "launch_subs.json"); SEEN = os.path.join(HERE, "launch_seen.json"); CACHE = os.path.join(HERE, "launch_cache.json")
SHORT = {"sol": "solana", "rh": "robinhood", "hype": "hyperevm", "base": "base", "ely": "elysium"}
LONG = {v: k for k, v in SHORT.items()}
GT_NET = {"solana": "solana", "robinhood": "robinhood", "hyperevm": "hyperevm", "base": "base", "elysium": "elysium"}
S = requests.Session(); S.headers["User-Agent"] = "netro-signal/1.0"
LOCK = threading.RLock(); STATE = {"last_cycle": None, "last_stats": None}
_GT_SRC = set()  # (chain, token_lower) surfaced by GeckoTerminal new_pools
_BE_NEW = {"t": 0, "items": set(), "src": set()}  # Birdeye new_listing cache (5 min)


def _birdeye_candidates():
    """solana / base / robinhood new listings, at most once every 5 min. Empty while owner-only."""
    if not birdeye.allowed():
        return set()
    now = time.time()
    if now - _BE_NEW["t"] < 300:
        return _BE_NEW["items"]
    out, src = set(), set()
    for chain in ("solana", "base", "robinhood"):
        try:
            rows = birdeye.new_listing(chain) or []
        except Exception:
            rows = []
        for addr in rows:
            if not addr:
                continue
            out.add((chain, addr))
            src.add((chain, addr.lower()))
    _BE_NEW.update(t=now, items=out, src=src)
    return out


def cfg():
    c = gate.cfg()
    return {"every_s": c.get("launch_every_s", 180), "max_checks": c.get("launch_max_checks", 15), "min_liq": c.get("launch_min_liq_usd", 30000),
            "max_age_min": c.get("launch_max_age_min", 60), "per_hour": c.get("launch_max_per_hour", 6),
            "min_age_min": c.get("launch_min_age_min", 10)}


def _get(url, timeout=12):
    try:
        r = S.get(url, timeout=timeout)
        return r.json() if r.status_code == 200 else None
    except Exception: return None


def _save(p, o):
    tmp = p + ".tmp"; json.dump(o, open(tmp, "w")); os.replace(tmp, p)


# ---------------- subscriptions ----------------
def subs():
    return gate.load(SUBS, {})


def sub_of(chat):
    s = subs().get(str(chat)); owner = gate.cfg().get("owner_chat_id")
    if s is None: s = {"on": chat == owner, "chains": list(SHORT.values()), "per_hour": cfg()["per_hour"], "sent": []}
    return s


def put_sub(chat, s):
    with LOCK:
        a = subs(); a[str(chat)] = s; _save(SUBS, a)


def command(chat, args):
    s = sub_of(chat); names = ", ".join(LONG.get(c, c) for c in s["chains"])
    if not args:
        return (f"🚀 Launch alerts are {'on' if s['on'] else 'off'} for you ({names}, up to {s['per_hour']} an hour).\n\n"
                "I look for brand-new tokens every few minutes, run our safety check, and only tell you about ones that aren't a clear rug, "
                f"have at least ${cfg()['min_liq']:,} in the pool and are under an hour old.\n\n"
                "/launches on or /launches off\n/launches chains sol rh hype base ely (pick any)\n/launches max 3 (alerts per hour)")
    a = args[0].lower()
    if a in ("on", "off"):
        s["on"] = a == "on"; put_sub(chat, s)
        if s["on"]:
            try:
                import onboard
                onboard.mark_alert(chat)
            except Exception:
                pass
        return ("🚀 Launch alerts on. You'll get new tokens on " + names + ". New tokens are very risky, so start with /practice money.") if s["on"] else "🔕 Launch alerts off."
    if a == "chains":
        ch = [SHORT.get(x.lower(), gate.norm_chain(x)) for x in args[1:]]
        bad = [x for x, c in zip(args[1:], ch) if c not in LONG]
        if not ch or bad: return "Pick from: sol, rh, hype, base, ely. Like /launches chains sol base ely"
        s["chains"] = list(dict.fromkeys(ch)); put_sub(chat, s)
        return "👍 Launch alerts will cover " + ", ".join(LONG[c] for c in s["chains"]) + "." + ("" if s["on"] else " Turn them on with /launches on")
    if a == "max":
        try: n = int(args[1]); assert 1 <= n <= 20
        except Exception: return "Pick a number from 1 to 20, like /launches max 3"
        s["per_hour"] = n; put_sub(chat, s); return f"👍 At most {n} launch alerts an hour."
    return "Try /launches on, /launches off, /launches chains sol base, or /launches max 3"


# ---------------- finding launches ----------------
def candidates():
    """{(chain, token)} from all free sources, chains we cover only."""
    out = set()
    for url in ("https://api.dexscreener.com/token-profiles/latest/v1", "https://api.dexscreener.com/token-boosts/latest/v1"):
        for x in _get(url) or []:
            if x.get("chainId") in GT_NET and x.get("tokenAddress"): out.add((x["chainId"], x["tokenAddress"]))
    for chain, net in GT_NET.items():
        j = gt.get_json(f"https://api.geckoterminal.com/api/v2/networks/{net}/new_pools?page=1", ttl=gt.PRICE_TTL, wait=0) or {}  # alerts: never queue; Dex sources still run
        quotes = {"solana": {"So" + "1" * 40 + "2"}}.get(chain, set())  # wrapped SOL mint, public
        for p in j.get("data") or []:
            try: base = p["relationships"]["base_token"]["data"]["id"].split("_", 1)[1]
            except Exception: continue
            if base not in quotes:
                out.add((chain, base)); _GT_SRC.add((chain, base.lower()))
                if len(_GT_SRC) > 5000: _GT_SRC.clear()
        time.sleep(2.5)  # let the shared gt bucket refill (25/min) between networks
    out |= _birdeye_candidates()
    pf = _get("https://frontend-api-v3.pump.fun/coins?sort=last_trade_timestamp&limit=50&complete=true&order=DESC") or []
    pf = pf if isinstance(pf, list) else pf.get("coins", [])
    for c in pf:
        if c.get("mint") and c.get("created_timestamp", 0) / 1000 > time.time() - 6 * 3600: out.add(("solana", c["mint"]))
    return out


def market(chain, tokens):
    """DexScreener best pair per token: {token: (liq_usd, age_min, symbol)}."""
    out = {}; tokens = list(tokens)
    for i in range(0, len(tokens), 30):
        for p in _get(f"https://api.dexscreener.com/tokens/v1/{chain}/" + ",".join(tokens[i:i + 30])) or []:
            t = next((x for x in tokens if x.lower() == (p.get("baseToken") or {}).get("address", "").lower()), None)
            if not t: continue
            liq = (p.get("liquidity") or {}).get("usd") or 0; born = p.get("pairCreatedAt")
            if t not in out or liq > out[t][0]:
                out[t] = (liq, (time.time() * 1000 - born) / 60000 if born else None, (p.get("baseToken") or {}).get("symbol"))
    return out


SCAN_SLOTS = threading.BoundedSemaphore(2)  # launch scans use at most 2 of the 5 gate.TC_SLOTS; users always keep 3


def check(chain, token):
    with SCAN_SLOTS: tc = gate.token_check(token, chain, narrative=False)
    return tc, gate.gate(token, chain, tc=tc, narrative=False)


def taxes(tc):
    s = tc.get("security") or {}
    b, sl = s.get("buy_tax"), s.get("sell_tax")
    if tc.get("chain") == "solana": return None  # Solana tokens don't have buy/sell taxes like EVM ones
    if b is None and sl is None: return "Taxes: not reported yet, so check before you buy"
    f = lambda x: "?" if x is None else f"{x:.0f}%"
    return f"Taxes: buy {f(b)} · sell {f(sl)}"


def age_words(m):
    return f"{max(1, round(m))} min old" if m is not None else "age unknown"


def card(chain, token, tc, g, liq, age):
    sym = gate.esc((g.get("symbol") or "?").lstrip("$"))
    L = [f"<b>{gate.PLAIN[g['verdict']]}</b>", f"🚀 <b>New launch: ${sym}</b> on {gate.esc(gate.chain_name(chain))}",
         f"{age_words(age)} · {gate.usd_short(liq)} in the pool"]
    if chain in getattr(gate, "LIMITED_SAFETY", ()):
        L.append(f"⚠️ <i>{gate.esc(gate.LIMITED_SAFETY_NOTE)}</i>")
    L += [f"<code>{gate.esc(token)}</code>", "",
         f"{gate.ICON[g['verdict']]} <b>{'Looks clean so far' if g['verdict'] == 'BUY' else 'Careful'}</b>"]
    L += [f"• {gate.esc(r)}" for r in g["reasons"][:3]]
    tx = taxes(tc)
    if tx: L.append(f"• {tx}")
    L += ["", f"<b>Suggested max:</b> ${g['size_cap_usd']} (you pick the size). Brand-new tokens can still go to zero fast."]
    if chain == "solana": L.append(gate.MEV_LINE)
    L += ["", "<i>Netro Signal by Netrovert · you buy in your own wallet, we never touch your funds</i>"]
    if (chain, (token or "").lower()) in _BE_NEW.get("src", set()):
        L.append('<i>Data by <a href="https://birdeye.so/data-api?utm_source=partner&amp;utm_medium=tg&amp;utm_campaign=netrosignal">Birdeye</a></i>')  # Kate UTM link, 26 Dec 2026
    if (chain, (token or "").lower()) in _GT_SRC:
        L.append(birdeye.GT_CREDIT)
    cred = gate.rugcheck_credit_html(g, chain)
    if cred:
        L.append(cred.strip())
    cb = [("🎮 Practice snipe ($50)", f"ls:ln:{LONG.get(chain, chain)}:{token}")]
    try:
        import practice
        if not practice.price(token, chain): cb = []
    except Exception: cb = []
    return gate.Html("\n".join(L)), g["buttons"], cb


_YOUNG = {}  # Nov 20 2026: key -> (chain, token, first seen); too-young tokens are re-checked on later cycles


def cycle(send=None, dry=False):
    """One scan. send(chat, text, buttons, callbacks). Returns stats."""
    c = cfg(); st = {"candidates": 0, "fresh": 0, "checked": 0, "alertable": 0, "sent": 0, "errors": 0}
    seen = gate.load(SEEN, {}); cache = gate.load(CACHE, {}); now = time.time()
    seen = {k: v for k, v in seen.items() if now - v < 3 * 86400}; cache = {k: v for k, v in cache.items() if now - v["t"] < 3600}
    for k0, v0 in list(_YOUNG.items()):
        if now - v0[2] > c["max_age_min"] * 60 + 600: _YOUNG.pop(k0, None)
    cands = {(ch, t) for ch, t in (candidates() | {(v[0], v[1]) for v in _YOUNG.values()}) if f"{ch}:{t.lower()}" not in seen}; st["candidates"] = len(cands)
    fresh = []
    by_chain = {}
    for ch, t in cands: by_chain.setdefault(ch, []).append(t)
    for ch, ts in by_chain.items():
        m = market(ch, ts)
        for t in ts:
            liq, age, sym = m.get(t, (0, None, None))
            key = f"{ch}:{t.lower()}"
            if age is not None and age > c["max_age_min"]: seen[key] = now; continue  # too old: never alert
            if age is not None and age < c["min_age_min"]:  # Nov 20 2026: too new to trust yet; look again next cycle
                _YOUNG.setdefault(key, (ch, t, now)); continue
            _YOUNG.pop(key, None)
            if liq >= c["min_liq"] and age is not None: fresh.append((ch, t, liq, age))
    fresh.sort(key=lambda x: -x[2]); st["fresh"] = len(fresh)
    results = []
    todo = [x for x in fresh if f"{x[0]}:{x[1].lower()}" not in cache][:c["max_checks"]]
    with ThreadPoolExecutor(max_workers=2) as ex:
        futs = {ex.submit(check, ch, t): (ch, t, liq, age) for ch, t, liq, age in todo}
        done, _ = wait(futs, timeout=300)
        for f in done:
            ch, t, liq, age = futs[f]
            try: tc, g = f.result()
            except Exception: st["errors"] += 1; continue
            st["checked"] += 1
            cache[f"{ch}:{t.lower()}"] = {"t": now, "verdict": g["verdict"], "symbol": g.get("symbol"), "cap": g.get("size_cap_usd"), "token": t, "tc": tc.get("verdict"), "rugcheck_ok": bool(g.get("rugcheck_ok"))}
            seen[f"{ch}:{t.lower()}"] = now
            if not dry:  # Oct 30 2026: Call pump covers every scanned token, not only alerted ones; price taken now
                try:
                    import fomo
                    fomo.record(ch, t, g.get("symbol"), verdict="SKIP" if (tc.get("verdict") == "KILL" or g["verdict"] == "SKIP") else g["verdict"])
                except Exception:
                    pass
            if tc.get("verdict") == "KILL" or g["verdict"] == "SKIP": continue
            results.append((ch, t, tc, g, liq, age))
    st["alertable"] = len(results); cards = []; cmeta = []
    for ch, t, tc, g, liq, age in results:
        txt, btn, cb = card(ch, t, tc, g, liq, age); cards.append((ch, txt, btn, cb))
        cmeta.append({"token": t, "symbol": g.get("symbol"), "chain": ch, "verdict": g.get("verdict"), "_liq": liq, "_age": age})
    if not dry and send and cards:
        a = subs(); owner = gate.cfg().get("owner_chat_id")
        chats = set(int(k) for k in a) | ({owner} if owner else set())
        for chat in chats:
            s = sub_of(chat)
            if not s["on"]: continue
            try:
                import idle
                if idle.is_paused(chat): continue
            except Exception:
                pass
            s["sent"] = [x for x in s.get("sent", []) if now - x < 3600]
            for (ch, txt, btn, cb), mt in zip(cards, cmeta):
                if ch not in s["chains"] or len(s["sent"]) >= s["per_hour"]: continue
                if not noise.launch_ok(chat, mt.get("_liq"), mt.get("_age")): continue  # Nov 20 2026 per-user filters
                ok, note = noise.allow(chat, skip_rule=False)
                if not ok:
                    if note:
                        try: send(chat, note, None, None)
                        except Exception: pass
                    continue
                try:
                    d = send(chat, txt, btn, cb); s["sent"].append(now); st["sent"] += 1
                    if dashlog.sent_ok(d): dashlog.log_send(chat, "launches", **{k: v for k, v in mt.items() if not k.startswith("_")})
                except Exception: st["errors"] += 1
            put_sub(chat, s)
    # Auto fake-buy (practice only): BUY launches only; off by default per user
    st["autofake"] = 0
    if not dry:
        try:
            import practice
            for ch, t, tc, g, liq, age in results:
                if g.get("verdict") != "BUY":
                    continue
                n, _ = practice.autofake_fanout_launch(t, ch, g.get("symbol"), send=send, dry=False)
                st["autofake"] += n
        except Exception:
            pass
    # Nov 28 2026: owner-only practice auto-buy on BUY launches (config auto_buy; off unless active)
    if not dry:
        try:
            import practice
            for ch, t, tc, g, liq, age in results:
                if g.get("verdict") == "BUY":
                    practice.autobuy_try(t, ch, "launch", send=send)
        except Exception:
            pass
    _save(SEEN, seen); _save(CACHE, cache)
    st["cards"] = cards
    return st


def loop(send, log):
    time.sleep(20)  # orders start at 110s, so the two scans start ~90s apart
    while True:
        t0 = time.time()
        try:
            st = cycle(send); STATE["last_cycle"] = time.time(); STATE["last_stats"] = {k: v for k, v in st.items() if k != "cards"}
            log("launches: " + ", ".join(f"{k}={v}" for k, v in STATE["last_stats"].items()))
        except Exception:
            log("launches error: " + traceback.format_exc().strip().splitlines()[-1])
        time.sleep(max(30, cfg()["every_s"] - (time.time() - t0)) + random.uniform(0, 10))  # jitter so we don't lock-step with orders


def start(send, log):
    th = threading.Thread(target=loop, args=(send, log), daemon=True, name="launches"); th.start(); return th


def saved_verdict(chain, token):
    """Verdict the launch scan stored when the alert went out (kept 1h), or None."""
    return gate.load(CACHE, {}).get(f"{chain}:{token.lower()}")
