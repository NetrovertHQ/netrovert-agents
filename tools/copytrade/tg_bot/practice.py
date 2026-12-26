import statistics
import re
"""Practice mode for Netro Signal: fake money only, open to anyone. Never touches real funds or keys.
Per-user data: practice/users/<chat_id>.json. Prices: DexScreener (free). Gate: token_check (Rugcheck/GoPlus/DexScreener, no Helius)."""
import json, os, threading, time, uuid
from datetime import datetime, timezone
import requests
import gate, cache, gt, birdeye
import cgsnap

DIR = os.path.join(gate.HERE, "practice", "users"); os.makedirs(DIR, exist_ok=True)
LOCK = threading.RLock(); S = requests.Session(); S.headers["User-Agent"] = "netro-signal/1.0"
INTRO = ("🎮 You've got $1,000 of fake money to practice with.\n"
         "It's not real: nothing is bought on-chain and no wallet is connected.\n"
         "Prices are live and each trade costs a 3% fake fee, just like the real thing.")


def path(cid): return os.path.join(DIR, f"{cid}.json")
def get(cid): return gate.load(path(cid), None)
def put(u):
    with LOCK: gate.atomic_dump(u, path(u["chat_id"]), indent=1)
def fee(): return gate.cfg().get("practice_fee_pct", 3) / 100
def money(x): return f"-${abs(x):,.2f}" if x < 0 else f"${x:,.2f}"
def qty_fmt(q):
    """Compact token qty for beginner copy (30.4M, 12,345, 0.012)."""
    q = float(q or 0)
    if abs(q) >= 1_000_000: return f"{q/1_000_000:.2f}M".rstrip("0").rstrip(".")
    if abs(q) >= 10_000: return f"{q:,.0f}"
    if abs(q) >= 1: return f"{q:,.4g}"
    return f"{q:.4g}"
def now(): return datetime.now(gate.LAGOS).strftime("%d %b %H:%M WAT")


CHAIN_SHORT = {
    "solana": "sol", "robinhood": "rh", "base": "base", "hyperevm": "hype",
    "ethereum": "eth", "bsc": "bnb", "arbitrum": "arb", "polygon": "poly", "ink": "ink",
    "elysium": "ely",
}
CHAIN_NAME = {
    "solana": "Solana", "robinhood": "Robinhood", "base": "Base", "hyperevm": "HyperEVM",
    "ethereum": "Ethereum", "bsc": "BNB", "arbitrum": "Arbitrum", "polygon": "Polygon", "ink": "Ink",
    "elysium": "Elysium",
}


def short_ca(token):
    t = token or ""
    if t.lower().startswith("0x") and len(t) > 12:
        return t[:6] + "…" + t[-4:]
    if len(t) > 12:
        return t[:4] + "…" + t[-4:]
    return t


def chain_short(chain):
    return CHAIN_SHORT.get(chain or "", (chain or "?")[:6])


def chain_name(chain):
    return CHAIN_NAME.get(chain or "", chain or "?")


def pos_tag(token, p):
    """Human label: $SYM (RH · shortCA). Short chain codes keep lines tight."""
    sym = (p.get("symbol") or "?").lstrip("$")
    return f"${sym} ({chain_short(p.get('chain')).upper()} · {short_ca(token)})"


def pos_tag_html(token, p):
    """Portfolio line label: full CA in <code> so Telegram tap-to-copy works (same pattern as gate/fomo cards)."""
    sym = gate.esc((p.get("symbol") or "?").lstrip("$"))
    ch = gate.esc(chain_short(p.get("chain")).upper())
    return f"${sym} ({ch} · <code>{gate.esc(token)}</code>)"


def sell_btn_label(token, p):
    """Compact button text (Telegram length limits)."""
    sym = (p.get("symbol") or "?")[:8].lstrip("$")
    return f"💸 ${sym} · {chain_short(p.get('chain'))} {short_ca(token)}"



def _pairs(token):
    try: return S.get(f"https://api.dexscreener.com/latest/dex/tokens/{token}", timeout=15).json().get("pairs") or []
    except Exception: return None


GT_PRICE_NET = {"solana": "solana", "robinhood": "robinhood", "base": "base", "hyperevm": "hyperevm", "ethereum": "eth", "bsc": "bsc", "elysium": "elysium"}
GT_TOK = cache.TTL(60, miss_ttl=60)   # GeckoTerminal token info per (net, token); misses cached too so the ~30/min limit holds
GT_MIN_RESERVE = 1000


def _gt_token(net, token, fresh=False, wait=3.0):
    """GeckoTerminal token attributes, {} if GT doesn't know it, None on error/429/timeout/no slot.
    Goes through gt.py (shared limiter + 30s cache). fresh=True skips the cache (practice fills); wait=0 never queues (alerts)."""
    try:
        r = gt.get(f"https://api.geckoterminal.com/api/v2/networks/{net}/tokens/{token}", ttl=gt.PRICE_TTL, wait=wait, fresh=fresh, timeout=8)
        if r is None: return None
        if r.status_code == 404: return {}
        if r.status_code != 200: return None
        return (r.json().get("data") or {}).get("attributes") or {}
    except Exception: return None


def _gt_nets(token, chain):
    if chain: return [chain] if chain in GT_PRICE_NET else []
    return ["robinhood", "base", "ethereum", "bsc"] if token.lower().startswith("0x") else ["solana"]


def _gt_price(token, chain=None, fresh=False, wait=3.0):
    for ch in _gt_nets(token, chain):
        a = _gt_token(GT_PRICE_NET[ch], token, fresh=fresh, wait=wait)
        if not a: continue
        try: px = float(a.get("price_usd") or 0); res = float(a.get("total_reserve_in_usd") or 0)
        except (TypeError, ValueError): continue
        if px > 0 and res >= GT_MIN_RESERVE: return px, a.get("symbol") or "?", ch
    return None


CROSS_CHECK_PCT = 9900.0   # Nov 21 2026: sells at 100x+ must agree with another pool (DCTY/TTWO $135 print)


def _best_pair(ps):
    """Nov 21 2026: best-liquidity pair, preferring SOL/USDC/USDT (QUOTES) pools with >= $1k liquidity.
    Pools quoted in odd tokens (e.g. tokenized stocks) can misprice both price and liquidity together."""
    liq = lambda x: (x.get("liquidity") or {}).get("usd") or 0
    good = [x for x in ps if x["quoteToken"]["address"] in QUOTES or x["quoteToken"]["address"].lower() in QUOTES]
    good = [x for x in good if liq(x) >= 1000] or good
    return max(good or ps, key=liq) if (good or ps) else None


def _px_agrees(token, chain, px, cache_only=False):
    """True unless other live pools (>= $1k liquidity) put this token at under half of px."""
    try:
        ps = (_pairs_cached(token) if cache_only else cache.PAIRS.get(token.lower(), lambda: _pairs(token))) or []
        ps = [x for x in ps if x.get("priceUsd") and x["baseToken"]["address"].lower() == token.lower() and (not chain or x["chainId"] == chain)]
        b = _best_pair(ps) if ps else None
        others = [float(x["priceUsd"]) for x in ps if x is not b and ((x.get("liquidity") or {}).get("usd") or 0) >= 1000]
        if not others: return True
        return px <= statistics.median(others) * 2
    except Exception: return True


def price_quote(token, chain=None, cache_only=False, prefer="dex", chat=None, dex_only=False):
    """(price_usd, symbol, chain, src) or None. src is dex, birdeye, or gt.
    Default prefer='dex' keeps the 60s TP/SL poll and portfolio warm off Birdeye.
    Fill paths pass prefer='birdeye' (still Dex for pool depth / MC). cache_only never networks."""
    if cache_only:
        ps = _pairs_cached(token)
    else:
        ps = cache.PAIRS.get(token.lower(), lambda: _pairs(token))
    ps = [p for p in (ps or []) if p.get("priceUsd") and p["baseToken"]["address"].lower() == token.lower() and (not chain or p["chainId"] == chain)]
    dex = None
    if ps:
        p = _best_pair(ps)
        dex = (float(p["priceUsd"]), p["baseToken"]["symbol"], p["chainId"], "dex")
    use_be = (not cache_only) and (not dex_only) and birdeye.allowed(chat)
    be_chain = chain or (dex[2] if dex else None)
    if prefer == "birdeye" and use_be and be_chain and birdeye.xchain(be_chain):
        px = birdeye.price(be_chain, token)
        if px:
            sym = dex[1] if dex else (birdeye.meta_symbol(be_chain, token) or "?")
            ch = dex[2] if dex else be_chain
            return px, sym, ch, "birdeye"
    if dex:
        return dex
    if dex_only:
        return None  # Nov 20 2026: TP/SL loop. No Dex pool = no sell depth, so skip Birdeye / Gecko
    if cache_only:
        return None  # do not fall through to Gecko / Birdeye under LOCK
    if use_be:
        chains = [be_chain] if be_chain else _gt_nets(token, chain)
        for ch in chains:
            if not birdeye.xchain(ch):
                continue
            px = birdeye.price(ch, token)
            if px:
                sym = birdeye.meta_symbol(ch, token) or "?"
                return px, sym, ch, "birdeye"
    try:
        g = _gt_price(token, chain, fresh=True, wait=5.0)
        return (g[0], g[1], g[2], "gt") if g else None
    except Exception:
        return None


def price(token, chain=None, cache_only=False, prefer="dex", chat=None, dex_only=False):
    """Best-liquidity DexScreener pair, else Birdeye (if allowed) or GeckoTerminal.
    Returns (price_usd, symbol, chain) or None. Extra kwargs are ignored by price(*pair) callers.
    cache_only=True: never network / never wait on inflight (safe to call under practice.LOCK)."""
    q = price_quote(token, chain, cache_only=cache_only, prefer=prefer, chat=chat, dex_only=dex_only)
    return (q[0], q[1], q[2]) if q else None


def with_credit(msg, src, html=False):
    """Append a small Data by Birdeye line when this receipt was priced by Birdeye."""
    extra = birdeye.credit_html(src)
    if not extra:
        return msg
    if not (html or isinstance(msg, gate.Html)) and "<" in extra:
        # credit carries an HTML link: escape the plain receipt text and send as HTML (26 Dec 2026)
        return gate.Html(gate.esc(str(msg).rstrip()) + extra)
    body = (str(msg).rstrip() + extra)
    if html or isinstance(msg, gate.Html) or "<" in body:
        return gate.Html(body)
    return body


def no_price_msg(token, chain=None):
    """Explain why there's no price: bad address, still bonding, or not listed on Dex yet."""
    ps = cache.PAIRS.get(token.lower(), lambda: _pairs(token)) or []
    sym = None
    for p in ps:
        for side in ("baseToken", "quoteToken"):
            if (p.get(side) or {}).get("address", "").lower() == token.lower(): sym = p[side].get("symbol")
    if not sym:
        for ch in _gt_nets(token, chain):
            a = _gt_token(GT_PRICE_NET[ch], token)
            if a: sym = a.get("symbol") or "?"; break
    if sym:
        return (f"😕 ${gate.esc(sym.lstrip('$'))} isn't on Dex yet — still bonding or no live pool. "
                f"Wait until DexScreener lists it, then try again.")
    return ("😕 Couldn't find that token on Dex yet. Double-check the address "
            "(Solana addresses are case-sensitive). If it's still bonding / not listed "
            "on DexScreener, wait until it graduates, then try again.")


def px_fmt(x):
    return f"${x:,.2f}" if x >= 1 else f"${x:.4f}" if x >= 0.01 else f"${x:.3g}"


def mc_fmt(x):
    """Human market cap for buy receipts: $2.1M, $845K, $12.4K, $980, $1.2B. None if missing/invalid."""
    try:
        x = float(x)
    except (TypeError, ValueError):
        return None
    if not x or x <= 0:
        return None
    def _h(n, suf):
        s = f"{n:.1f}".rstrip("0").rstrip(".")
        return f"${s}{suf}"
    if x >= 1e9:
        return _h(x / 1e9, "B")
    if x >= 1e6:
        return _h(x / 1e6, "M")
    if x >= 1e3:
        return _h(x / 1e3, "K")
    return f"${x:,.0f}"


def mcap_for(token, chain=None, cache_only=False):
    """Dex best-pair marketCap (fallback fdv), same pair pick as price(). None on Gecko-only / miss."""
    try:
        ps = (_pairs_cached(token) if cache_only else cache.PAIRS.get(token.lower(), lambda: _pairs(token))) or []
        ps = [p for p in ps if p.get("priceUsd") and p["baseToken"]["address"].lower() == token.lower()
              and (not chain or p["chainId"] == chain)]
        if not ps:
            return None
        best = _best_pair(ps)
        mc = best.get("marketCap") or best.get("fdv")
        mc = float(mc) if mc is not None else None
        return mc if mc and mc > 0 else None
    except Exception:
        return None


def buy_px_line(px, mc=None, *, preview=False):
    """Receipt: at $x · MC $y (fee included). Preview: at $x · MC $y + 3% fee. Omits MC when unknown."""
    base = f"at {px_fmt(px)}"
    mcs = mc_fmt(mc)
    if mcs:
        base += f" · MC {mcs}"
    if preview:
        return f"{base} + 3% fee"
    return f"{base} (fee included)"


def need(cid):
    u = get(cid)
    return u if u else None


def start(cid, name=""):
    u = get(cid)
    if u: return (f"🎮 You're already set up with {money(u['cash'])} in fake cash. /portfolio shows your bag, /fumbles shows what you sold too early, /reset starts over.",
                  None, [("😭 Fumbled trades", "pf:")])
    c = gate.cfg(); amt = c.get("practice_start_usd", 1000)
    try:  # Nov 21 2026: a Whale with no practice account yet starts at the Whale balance
        import tiers
        if tiers.enforce(cid) and tiers.is_whale(cid): amt = tiers.WHALE_START
    except Exception: pass
    u = {"chat_id": cid, "name": name, "start": amt, "cash": amt,
                         "positions": {}, "history": [], "stoploss_pct": None, "copy": None, "copygate": True, "pending": {}, "created": now()}
    put(u)
    try: import refs; refs.joined(cid)
    except Exception: pass
    return INTRO + "\n\nTry it: /buy <token address> 50"


FEE_RATE = 0.01  # Nov 1 2026: simulated 1% bot fee, RECORD ONLY (never deducted from cash/PnL)


def _fee_track(u, side, usd, why):
    """Stamp fee_usd on the last history row and bump practice/fees_total.json. Never raises."""
    try:
        import ledger
        row = u["history"][-1]; cost = None
        if side == "SELL" and row.get("pl") is not None:
            try: cost = float(row.get("usd", usd)) - float(row["pl"])
            except Exception: cost = None
        f = ledger.fee_for(usd, why, cost); row["fee_usd"] = f
        if f and not is_auto(why): threading.Thread(target=ledger.record_fee, args=(side, ledger.fee_base(usd, cost), f, u.get("chat_id"), why), daemon=True).start()
    except Exception:
        pass


def _buy(u, token, usd, px, sym, chain, why, tags=None):
    sym = (sym or "?").lstrip("$") or sym  # some DexScreener symbols already start with $; we add our own
    if usd > u["cash"] + 1e-9: return None, f"Not enough fake cash. You have {money(u['cash'])}."
    if token not in u["positions"]:  # Nov 28 2026: owner auto_buy bags have their own cap (auto_buy.max_open)
        if is_auto(why):
            if _ab_open(u) >= int(_ab_cfg().get("max_open") or 60): return None, "Auto-buy open limit reached."
        elif sum(1 for x in u["positions"].values() if not x.get("auto")) >= gate.cfg().get("practice_max_positions", 30): return None, "You've got a lot of positions open. Sell a few first."
    fill = px * (1 + fee()); qty = usd / fill
    p = u["positions"].setdefault(token, {"symbol": sym, "chain": chain, "qty": 0, "cost": 0, "opened": now(), "ts": time.time(), "via": why})
    # Layout B: store Dex MC at first fill only (no rewrite of older positions / no migration)
    if p.get("entry_mc") is None:
        mc = mcap_for(token, chain, cache_only=True)
        if mc:
            p["entry_mc"] = mc
    p["qty"] += qty; p["cost"] += usd; u["cash"] -= usd
    row = {"t": now(), "side": "BUY", "token": token, "symbol": sym, "usd": round(usd, 2), "px": fill, "via": why}
    try:  # dashboard tags (Nov 2026): additive, optional; never blocks a fill
        import dashlog
        tg = dashlog.clean_tags(tags); tg.setdefault("alert_type", dashlog.via_type(why))
        row["ts"] = round(time.time(), 3); row.update(tg)
        if p.get("qty") == qty:  # first fill of this bag: carry tags onto the open position
            for k, v in tg.items(): p.setdefault(k, v)
    except Exception:
        pass
    u["history"].append(row)
    _fee_track(u, "BUY", usd, why)
    try:
        import onboard
        onboard.mark_traded(u["chat_id"])
    except Exception:
        pass
    try: import refs; threading.Thread(target=refs.traded, args=(u["chat_id"],), daemon=True).start()
    except Exception: pass
    return p, None


def _sell(u, token, pct, px, why):
    p = u["positions"][token]; frac = min(max(pct, 0), 100) / 100
    entry = p["cost"] / p["qty"] if p["qty"] else px
    qty = p["qty"] * frac; got = qty * px * (1 - fee()); cost = p["cost"] * frac; pl = got - cost
    p["qty"] -= qty; p["cost"] -= cost; u["cash"] += got
    rec = {"t": now(), "side": "SELL", "token": token, "symbol": p["symbol"], "usd": round(got, 2), "pl": round(pl, 2), "px": px * (1 - fee()), "via": why,
           "entry_px": entry, "chain": p.get("chain"), "opened": p.get("opened"), "opened_ts": p.get("ts"), "ts": time.time(),
           "pct": round(pl / cost * 100, 2) if cost else 0}
    if p.get("entry_mc") is not None:
        rec["entry_mc"] = p["entry_mc"]
    for k in ("alert_type", "alert_ts", "verdict", "x_handle"):  # dashboard tags from the bag, if any
        if p.get(k) is not None: rec[k] = p[k]
    u["history"].append(rec)
    _fee_track(u, "SELL", got, why)
    _flag_win(u, u["history"][-1])
    if frac >= 0.999: del u["positions"][token]
    try:
        import onboard
        onboard.mark_traded(u["chat_id"])
    except Exception:
        pass
    try: import refs; threading.Thread(target=refs.traded, args=(u["chat_id"],), daemon=True).start()
    except Exception: pass
    return got, pl



BARE_TICKER_REFUSE = (
    "Practice buy needs a contract address, or a ticker plus chain like `/buy ORBIO rh`. "
    "Tickers alone aren't enough (same name can exist on many chains)."
)


def resolve_symbol(sym, chain):
    """DexScreener search → unique exact-symbol CA on that chain only.
    Never picks another chain. Multiple CAs on the same chain → ask for address (prefer safe).
    Returns (address, None) or (None, refuse_message)."""
    sym = (sym or "").lstrip("$").strip()
    if not sym or not chain:
        return None, BARE_TICKER_REFUSE
    try:
        r = S.get("https://api.dexscreener.com/latest/dex/search", params={"q": sym}, timeout=15)
        pairs = (r.json() or {}).get("pairs") or []
    except Exception:
        return None, "Couldn't reach Dex right now. Try again in a bit."
    by_addr = {}
    for pair in pairs:
        if pair.get("chainId") != chain:
            continue
        bt = pair.get("baseToken") or {}
        s = (bt.get("symbol") or "").lstrip("$")
        if s.upper() != sym.upper():
            continue
        addr = bt.get("address")
        if not addr:
            continue
        liq = (pair.get("liquidity") or {}).get("usd") or 0
        k = addr.lower()
        if k not in by_addr or liq > by_addr[k][1]:
            by_addr[k] = (addr, liq)
    if not by_addr:
        return None, (f"Couldn't find ${sym} on {chain_name(chain)}. "
                      f"Double-check the ticker and chain, or paste the contract address.")
    if len(by_addr) > 1:
        return None, (f"A few different ${sym} tokens on {chain_name(chain)}. "
                      f"Paste the contract address to practice-buy the right one.")
    return next(iter(by_addr.values()))[0], None


def buy_request(cid, args):
    """Step 1: show the gate card and a Confirm button. Returns (text, buttons, callback_buttons).
    Hard-blocks untradable pools and buys over LIQ_MAX_FRAC of pool depth (no Confirm on refuse).
    Accepts a CA, or a ticker plus chain hint (e.g. /buy ORBIO rh 50). Bare tickers refuse."""
    u = get(cid)
    if not u: return "🎮 Send /practice first to get your fake $1,000.", None, None
    def _num(x):
        try: return float(x.strip().lstrip("$").replace(",", ""))
        except (ValueError, AttributeError): return None
    # Pull chain alias from anywhere; rest is token/ticker + amount (any order).
    chain = next((gate.norm_chain(a) for a in args if str(a).lower() in gate.ALIAS), None)
    rest = [a for a in args if str(a).lower() not in gate.ALIAS]
    if len(rest) >= 2 and _num(rest[0]) is not None and _num(rest[1]) is None:
        rest = [rest[1], rest[0]] + rest[2:]
    if not rest:
        return ("How to buy: /buy <token address> <amount>\n"
                "Example: /buy DezXAZ8z7PnrnRJjz3wXBoRgixCa6xjnB7YaB1pPB263 50\n"
                "Or ticker + chain: /buy ORBIO rh 50"), None, None
    raw = rest[0]
    token = raw.lstrip("$") if raw else raw
    usd = _num(rest[1]) if len(rest) > 1 else None
    if not is_addr(token):
        # Ticker path: need a chain hint; never blind-pick across chains.
        if not chain:
            return BARE_TICKER_REFUSE, None, None
        if usd is None:
            return "How much fake money do you want to put in? Just reply with a number, like 50.", None, None
        addr, err = resolve_symbol(token, chain)
        if not addr:
            return err, None, None
        token = addr
    else:
        if usd is None:
            return "How much fake money do you want to put in? Just reply with a number, like 50.", None, None
    if usd is None: return "The amount should be a number, like 50.", None, None
    if usd <= 0: return "The amount needs to be more than $0.", None, None
    if usd > u["cash"] + 1e-9: return f"Not enough fake cash. You have {money(u['cash'])}.", None, None
    # Overlap safety check with Dex price + depth guard (same final card; saves stacked wait).
    chain_hint = chain or ("solana" if SOL_RE.fullmatch(token) else None)
    gate_fut = _WARM.submit(lambda t=token, c=chain_hint: gate.token_check(t, c, False, refresh=True))
    q = price_quote(token, chain, prefer="birdeye", chat=cid)
    if not q:
        try: gate_fut.result(timeout=0.01)
        except Exception: pass
        return no_price_msg(token, chain), None, None
    ok, err = buy_fill_ok(token, usd, q[2], q[0], q[1])
    if not ok:
        try: gate_fut.result(timeout=0.01)
        except Exception: pass
        return err, None, None
    try: tc = gate_fut.result()
    except Exception: tc = None
    # Reuse overlapped tc when chain matches; else fresh gate (rare EVM auto-detect mismatch).
    use_tc = None
    if tc and tc.get("exit_code") in (0, 1, 2):
        tc_ch = gate.norm_chain(tc.get("chain"))
        want = gate.norm_chain(q[2])
        if gate.norm_chain(chain_hint) == want or tc_ch == want or chain_hint is None:
            use_tc = tc
    g = gate.gate(token, q[2], narrative=False, tc=use_tc)
    pid = uuid.uuid4().hex[:8]
    with LOCK:
        u = get(cid); u["pending"] = {pid: {"token": token, "usd": usd, "chain": q[2], "ts": time.time(), "verdict": g.get("verdict")}}; put(u)
    txt = gate.card_text(g, "🎮 <b>Practice buy</b>: here's our check first", footer=False, size_line=False)
    mc = mcap_for(token, q[2])
    txt = gate.Html(txt + f"\n\n<b>Fake buy:</b> {money(usd)} of ${gate.esc(q[1])} {buy_px_line(q[0], mc, preview=True)}.\nTap confirm within 5 min.\n\n<i>🎮 Practice mode · fake money only</i>" + birdeye.credit_html(q[3]))
    return txt, g["buttons"], [("✅ Confirm fake buy", f"pb:{pid}"), ("✖️ Cancel", f"px:{pid}")]



def confirm(cid, data):
    kind, pid = data.split(":", 1)
    p0 = ((get(cid) or {}).get("pending") or {}).get(pid)
    q = None
    if p0 and kind == "pb":
        warm([(p0["token"], p0["chain"])])
        q = price_quote(p0["token"], p0["chain"], prefer="birdeye", chat=cid)  # network OUTSIDE LOCK
    with LOCK:
        u = get(cid)
        if not u: return "🎮 Send /practice first."
        p = u.get("pending", {}).pop(pid, None); put(u)
        if not p: return "⌛ That button already expired. Send /buy again."
        if kind == "px": return "👍 Cancelled. Nothing bought."
        if time.time() - p["ts"] > 300: return "⌛ That price is over 5 minutes old. Send /buy again for a fresh one."
        if q is None:
            q = price_quote(p["token"], p["chain"], cache_only=True)
        if not q: return "😕 The price vanished, so nothing was bought. Try again."
        ok, err = buy_fill_ok(p["token"], p["usd"], q[2], q[0], q[1], cache_only=True)
        if not ok: return err
        pos, err = _buy(u, p["token"], p["usd"], q[0], q[1], q[2], "manual", tags={"alert_type": "manual", "verdict": p.get("verdict")})
        if err: return err
        put(u)
    mc = mcap_for(p["token"], p["chain"], cache_only=True)
    return with_credit(f"✅ Bought {money(p['usd'])} of ${q[1]} {buy_px_line(q[0]*(1+fee()), mc)}.\n💵 Fake cash left: {money(u['cash'])}", q[3] if len(q) > 3 else None)


def sell(cid, args):
    u0 = get(cid); t0 = find_pos(u0, args[0]) if u0 and args else None
    q_pre = None
    if t0 and not (isinstance(t0, str) and t0.startswith("AMBIG:")):
        q_pre = price_quote(t0, u0["positions"][t0]["chain"], prefer="birdeye", chat=cid)  # network OUTSIDE LOCK
    with LOCK:
        u = get(cid)
        if not u: return "🎮 Send /practice first to get your fake $1,000."
        if not args: return "How to sell: /sell <token or symbol> [percent]\nExample: /sell BONK 50"
        tok = find_pos(u, args[0])
        if not tok: return "You don't hold that one. /portfolio shows what you have."
        if isinstance(tok, str) and tok.startswith("AMBIG:"): return ambiguous_sell_msg(u, tok[6:])
        try: pct = float(args[1].rstrip("%")) if len(args) > 1 else 100
        except ValueError: return "The percent should be a number, like 50."
        pos = u["positions"][tok]
        chain = pos.get("chain")
        q = q_pre if (q_pre and t0 == tok) else price_quote(tok, chain, cache_only=True)
        if not q: return dead_bag_msg(tok, pos, q=None)
        # Guard full-size first; partial sells scale got/pct roughly by frac
        frac = min(max(pct, 0), 100) / 100
        entry_cost = float(pos.get("cost") or 0) * frac
        got_est = float(pos.get("qty") or 0) * frac * q[0] * (1 - fee())
        pct_est = (got_est - entry_cost) / entry_cost * 100 if entry_cost else 0
        ok, err = sell_fill_ok(tok, pos, q[0], pct_est, got_est, cache_only=True)
        if not ok:
            if drained_cap(tok, chain, float(pos.get("qty") or 0) * q[0] * (1 - fee()), cache_only=True) is not None:
                err += f"\nIf the pool was drained, /writeoff {(pos.get('symbol') or tok).lstrip('$')} closes the bag at $0."
            return err
        tag = pos_tag(tok, pos); got, pl = _sell(u, tok, pct, q[0], "manual"); put(u)
    txt = f"{'📈' if pl >= 0 else '📉'} Sold {pct:g}% of {tag} for {money(got)} (fee included). That's {'+' if pl >= 0 else ''}{money(pl)} on it.\n💵 Fake cash: {money(u['cash'])}"
    return with_credit(txt, q[3] if q and len(q) > 3 else None), None, [share_btn(len(u["history"]) - 1)]


def find_pos(u, k):
    """Match by full address first. Symbol match only if unique (same ticker can be 2 contracts)."""
    if not u or not k: return None
    kl = k.lower(); ks = k.lstrip("$").lower()
    for t, p in u["positions"].items():
        if t.lower() == kl: return t
    hits = [t for t, p in u["positions"].items() if p.get("symbol", "").lstrip("$").lower() == ks]
    if len(hits) == 1: return hits[0]
    if len(hits) > 1: return "AMBIG:" + ks
    return None


def ambiguous_sell_msg(u, sym):
    key = sym.lstrip("$").lower()
    display = next((p.get("symbol", "").lstrip("$") for t, p in u["positions"].items()
                    if p.get("symbol", "").lstrip("$").lower() == key), sym.lstrip("$"))
    lines = [f"You hold more than one ${display}. Same name can be different contracts."]
    for t, p in u["positions"].items():
        if p.get("symbol", "").lstrip("$").lower() == key:
            lines.append(f"• {pos_tag(t, p)}")
    lines.append("Use the Sell button in /portfolio so we pick the right one.")
    return "\n".join(lines)


_WARM = __import__("concurrent.futures").futures.ThreadPoolExecutor(max_workers=8, thread_name_prefix="warm")
_WARM_CHUNK = 8  # small batches: one hung Dex call must not burn a single 40s map of up to 40 pairs
_WARM_CHUNK_TIMEOUT = 12  # seconds per chunk; continue remaining chunks on TimeoutError


def _pairs_cached(token):
    """Cached Dex pairs only — never network, never wait on single-flight. None if miss/expired."""
    try:
        with cache._LOCK:
            e = cache.PAIRS.d.get(token.lower())
            if e and e[0] > time.time():
                return e[1]
    except Exception:
        pass
    return None


def warm(pairs, dex_only=False):
    """Fetch prices (token, chain) into the 45s cache in parallel, OUTSIDE the global LOCK, so later
    cache-only reads under the lock are hits instead of network calls that would block every user.
    Large lists are warmed in chunks of _WARM_CHUNK so a slow Dex reply only risks that batch."""
    pairs = list(dict.fromkeys(pairs))[:40]
    if not pairs:
        return
    if len(pairs) == 1:
        try:
            price(*pairs[0], dex_only=dex_only)
        except Exception as e:
            try:
                print(time.strftime("%Y-%m-%d %H:%M:%S"), "warm: partial/timeout", type(e).__name__, 1, "pairs", flush=True)
            except Exception:
                pass
        return
    for i in range(0, len(pairs), _WARM_CHUNK):
        batch = pairs[i:i + _WARM_CHUNK]
        try:
            list(_WARM.map(lambda k: price(*k, dex_only=dex_only), batch, timeout=_WARM_CHUNK_TIMEOUT))
        except Exception as e:
            try:
                print(time.strftime("%Y-%m-%d %H:%M:%S"), "warm: partial/timeout", type(e).__name__,
                      len(batch), "of", len(pairs), "pairs @", i, flush=True)
            except Exception:
                pass


_SOFT_MISS_TIMEOUT = 5   # one short unlocked Dex retry after warm miss; do not hammer
_SOFT_MISS_MAX = 12      # only this user's open mints, capped


def warm_user(cid):
    """Warm this user's open mints outside LOCK, then one short soft retry for any still missing
    from the pairs cache (warm chunk timeout used to leave every bag as false 'no live price')."""
    u = get(cid)
    if not u:
        return
    pairs = [(t, p.get("chain")) for t, p in u.get("positions", {}).items()]
    warm(pairs)
    miss = [(t, ch) for t, ch in pairs if _pairs_cached(t) is None][:_SOFT_MISS_MAX]
    if not miss:
        return
    try:
        if len(miss) == 1:
            fut = _WARM.submit(lambda tc=miss[0]: price(*tc))
            fut.result(timeout=_SOFT_MISS_TIMEOUT)
        else:
            list(_WARM.map(lambda k: price(*k), miss, timeout=_SOFT_MISS_TIMEOUT))
    except Exception as e:
        try:
            print(time.strftime("%Y-%m-%d %H:%M:%S"), "warm_user: soft-retry partial/timeout",
                  type(e).__name__, len(miss), "mints", flush=True)
        except Exception:
            pass


_PNL_WARM_BUDGET = 3.0  # hard total wait for /pnl portfolio_stats; never soft-miss 5s path


def warm_budgeted(pairs, budget_s=_PNL_WARM_BUDGET):
    """Warm open mints in parallel but never wait longer than budget_s total.
    Cache misses after the budget still render via cache_only (last-known / feed-busy)."""
    pairs = list(dict.fromkeys(pairs))[:40]
    if not pairs:
        return
    futs = [_WARM.submit(lambda k=k: price(*k)) for k in pairs]
    try:
        from concurrent.futures import wait as _wait
        _wait(futs, timeout=budget_s)
    except Exception as e:
        try:
            print(time.strftime("%Y-%m-%d %H:%M:%S"), "warm_budgeted: partial/timeout",
                  type(e).__name__, len(pairs), "pairs", flush=True)
        except Exception:
            pass


DRAIN_MIN_LIQ = 1000.0  # Oct 31 2026: pool under this, or bag worth > LIQ_MAX_FRAC of the pool = drained/rugged print


def drained_cap(token, chain, v, cache_only=False):
    """None if the bag's live value is believable. Else the capped value (what the pool could really pay):
    min(v, LIQ_MAX_FRAC * liq). Unknown liq -> None (handled by the existing dead-bag path)."""
    liq = _liq_usd(token, chain, cache_only=cache_only)
    if liq is None or liq <= 0: return None
    if liq < DRAIN_MIN_LIQ or v > LIQ_MAX_FRAC * liq: return max(0.0, min(v, LIQ_MAX_FRAC * liq))
    return None


def drained_line(sym):
    sym = (sym or "?").lstrip("$")
    return f"${sym} · pool drained · can't sell · /writeoff {sym} to close it at $0"


def _is_dead(token, p):
    """True if this bag can't be sold for real: no price, no/unknown pool depth, or a drained pool."""
    q = price(token, p.get("chain"))
    if not q or not q[0]: return True
    liq = _liq_usd(token, p.get("chain"))
    if not liq: return True
    return drained_cap(token, p.get("chain"), p["qty"] * q[0] * (1 - fee())) is not None


def writeoff(cid, args):
    """/writeoff <token or symbol>: voluntarily close a dead/drained bag at $0 (logged as a -100% trade). Never adds cash."""
    if not args: return "How to write off a dead bag: /writeoff <token or symbol>\nIt closes the bag at $0 so it stops cluttering your portfolio."
    u0 = get(cid)
    if not u0: return "🎮 Send /practice first to get your fake $1,000."
    t0 = find_pos(u0, args[0])
    if not t0: return "You don't hold that one. /portfolio shows what you have."
    if isinstance(t0, str) and t0.startswith("AMBIG:"): return ambiguous_sell_msg(u0, t0[6:])
    if not _is_dead(t0, u0["positions"][t0]):  # network OUTSIDE LOCK
        return "That bag still has a working pool, so sell it instead: /sell " + (u0["positions"][t0].get("symbol") or t0).lstrip("$")
    with LOCK:
        u = get(cid)
        if t0 not in u["positions"]: return "You don't hold that one anymore. /portfolio shows what you have."
        tag = pos_tag(t0, u["positions"][t0]); _, pl = _sell(u, t0, 100, 0.0, "write-off"); put(u)
    return f"🗑 Wrote off {tag} at $0. That's {money(pl)} on it (-100%), logged in /history.\n💵 Fake cash: {money(u['cash'])}"


def dead_bag_line(sym, has_price, feed_busy=False):
    """One portfolio line mark for a bag that cannot be sold yet. Plain words, no em dash.
    feed_busy: warm/soft-retry never got a Dex response into cache (tap Refresh) — not the same
    as a confirmed Dex+GT miss."""
    sym = (sym or "?").lstrip("$")
    if has_price:
        return f"${sym} · price only · pool depth gone · can't sell yet"
    if feed_busy:
        return f"${sym} · price feed busy · tap Refresh"
    return f"${sym} · no live price · can't sell yet"


def value(u, apply_stops=True, cache_only=False, html=False):
    """Live value. Applies the user's stop-loss if set.
    Returns (total, lines, stopped, live_items). live_items is (token, pos) pairs from THIS
    same pass that still have a tradable pool — portfolio footer + sell buttons must use it
    so dead_n never disagrees with how many lines are marked dead in one render.
    Dead bags (no live price or unknown/zero pool liquidity) stay VISIBLE with a short mark.
    Worth/cash math unchanged: no-price uses cost basis; zero-liq with a print still MTM's into tot
    (same as before hide) but the line stays honest (no fake green/red %).
    html=True: live lines use full CA in <code> for Telegram tap-to-copy (portfolio only).
    Stopped tags stay plain so copy-fill / other plain sends are unchanged."""
    lines, stopped, live, tot = [], [], [], u["cash"]
    for t in list(u["positions"]):
        p = u["positions"][t]; q = price(t, p["chain"], cache_only=cache_only)
        plain_tag = pos_tag(t, p)
        tag = pos_tag_html(t, p) if html else plain_tag
        sym = (p.get("symbol") or "?").lstrip("$")
        if not q:
            tot += p["cost"]  # cost basis; no invented MTM
            # None = never written to PAIRS (warm/soft-retry busy); [] = probed empty = true miss
            busy = cache_only and _pairs_cached(t) is None
            line = dead_bag_line(sym, False, feed_busy=busy)
            lines.append(gate.esc(line) if html else line); continue
        v = p["qty"] * q[0] * (1 - fee()); pl = v - p["cost"]; pct = pl / p["cost"] * 100 if p["cost"] else 0
        slp = eff_sl(u, p)
        if apply_stops and slp and pct <= -slp and price_ok(u["chat_id"], t, p, q[0], pct, cache_only=cache_only, sl=slp):
            got, rpl = _sell(u, t, 100, q[0], "stop-loss"); stopped.append(_sl_stopped_tag(plain_tag, rpl, pct, slp)); tot += got; continue
        cap = drained_cap(t, p.get("chain"), v, cache_only=cache_only)
        if cap is not None:  # Oct 31 2026: rugged/drained pool. Value only what could really sell; no sell buttons
            tot += cap
            line = drained_line(sym)
            lines.append(gate.esc(line) if html else line); continue
        tot += v
        if not is_tradable_pool(t, p.get("chain"), q[0], cache_only=cache_only):
            line = dead_bag_line(sym, True)
            lines.append(gate.esc(line) if html else line); continue  # MTM already in tot; no green/red on a dead pool
        live.append((t, p))
        extra = (" · copied" if p.get("via", "").startswith("copy") else "") + tpsl_words(u, p)
        if html: extra = gate.esc(extra)
        lines.append(f"{'🟢' if pct >= 0 else '🔴'} {tag}: {gate.esc(money(v)) if html else money(v)} ({pct:+.1f}%)" + extra)
    if stopped: put(u)
    return tot, lines, stopped, live


def portfolio(cid, page=0, refresh_prefix="pr", sell_mode="picker"):
    """Build portfolio text + sell buttons from ONE value() pass (footer dead_n matches marked lines).
    refresh_prefix: 'pr' for /portfolio, 'mr' for Menu My Portfolio.
    sell_mode: 'picker' (so: buttons) or 'half_all' (direct ps:50 / ps:100).
    Returns gate.Html so full CAs in <code> stay tap-to-copy (Telegram HTML)."""
    # Budgeted warm (no soft-miss 5s): keep /portfolio under ~5s; cache_only shows last-known / feed-busy.
    u0 = get(cid)
    if u0:
        warm_budgeted([(tok, pos.get("chain")) for tok, pos in u0.get("positions", {}).items()], 4.0)
    with LOCK:
        u = get(cid)
        if not u: return "🎮 Send /practice first to get your fake $1,000."
        tot, lines, stopped, items = value(u, cache_only=True, html=True)
        dead_n = len(u["positions"]) - len(items)
    pl = tot - u["start"]
    L = [gate.esc(x) for x in [
        "💼 Your practice portfolio",
        f"Worth {money(tot)} · {pl/u['start']*100:+.1f}% since you started",
        f"💵 Cash {money(u['cash'])}",
        "",
    ]]
    if lines: L += lines
    else: L.append(gate.esc("Nothing open yet. Try /buy."))
    if dead_n: L.append(gate.esc(f"{dead_n} bag{'s' if dead_n != 1 else ''} you can't sell yet"))
    if stopped: L.append(gate.esc("🛑 Stop-loss sold: " + ", ".join(stopped)))
    if u.get("copy"):
        L += ["", gate.esc(f"🤖 Copying {gate.public_name(u['copy']['address'])} with {money(u['copy']['usd'])} a trade")]
    L += ["", gate.esc(f"Prices as of {datetime.now(gate.LAGOS).strftime('%d %b %H:%M:%S WAT')} · fake money only"),
          gate.esc("/pnl gets you a card to share, /pnl SYMBOL for one trade.")]
    PER_PAGE = 8; pages = max(1, (len(items) + PER_PAGE - 1) // PER_PAGE)
    try: page = int(page)
    except (TypeError, ValueError): page = 0
    page = max(0, min(page, pages - 1))
    rows = [[("🔄 Refresh", f"{refresh_prefix}:{page}")]]
    page_items = items[page * PER_PAGE:(page + 1) * PER_PAGE]
    if sell_mode == "half_all":
        for t, p in page_items:
            sym = (p.get("symbol") or "?")[:10]
            rows.append([(f"💸 Sell half ${sym}", f"ps:50:{t}"), (f"💸 Sell all ${sym}", f"ps:100:{t}")])
    else:
        sb = [(sell_btn_label(t, p), f"so:{t}") for t, p in page_items]
        rows += [sb[i:i + 2] for i in range(0, len(sb), 2)]
    if pages > 1:
        nav = []
        if page > 0: nav.append(("← Prev", f"{refresh_prefix}:{page - 1}"))
        nav.append((f"{page + 1}/{pages}", f"{refresh_prefix}:{page}"))
        if page < pages - 1: nav.append(("More →", f"{refresh_prefix}:{page + 1}"))
        rows.append(nav)
    return gate.Html("\n".join(L)), None, rows

def history(cid):
    u = get(cid)
    if not u: return "🎮 Send /practice first to get your fake $1,000."
    h = u["history"][-15:]
    if not h: return "No practice trades yet. Try /buy!"
    first = len(u["history"]) - len(h)  # absolute index of h[0]
    marks = {r["hist_idx"]: r.get("t", "") for r in u.get("resets") or []}
    out = []
    for i, x in enumerate(reversed(h), 1):
        out.append(f"{i}. {x['t'].replace(' WAT','')}: {'bought' if x['side']=='BUY' else 'sold'} ${x['symbol']} {money(x['usd'])}" + (f" ({'+' if x['pl']>=0 else ''}{money(x['pl'])})" if "pl" in x else "") + (" · copied" if x.get("via","").startswith("copy") else " · stop-loss" if x.get("via")=="stop-loss" else " · take-profit" if x.get("via")=="take-profit" else ""))
        absi = len(u["history"]) - i  # absolute index of this row
        if absi in marks and absi > first - 1: out.append(f"— 🔄 reset to fresh fake cash {marks[absi].replace(' WAT','')} —")
    if marks.get(len(u["history"])) is not None: out.insert(0, f"— 🔄 reset to fresh fake cash {marks[len(u['history'])].replace(' WAT','')} —")
    return "🧾 Your last practice trades\n" + "\n".join(out) + "\n\n/pnl 1 makes a card for trade 1, /pnl alone for your whole run."


def era(u):
    """History rows since the last /reset (older rows stay for /history, /pnl N, stats)."""
    return u["history"][u.get("era_idx", 0):]


def reset(cid, name=""):
    """Oct 30 2026: fresh fake $1,000 only. Trade history is kept; open bags and orders from before are
    cleared (archived in u['resets'], not sold, so no fake sells or proceeds are created)."""
    with LOCK:
        u = get(cid)
        if not u: return start(cid, name)
        c = gate.cfg(); amt = c.get("practice_start_usd", 1000)
        u.setdefault("resets", []).append({"t": now(), "ts": time.time(), "cash": u.get("cash"), "start": u.get("start"),
                                           "positions": u.get("positions") or {}, "orders": u.get("orders") or [],
                                           "hist_idx": len(u["history"])})
        u["era_idx"] = len(u["history"]); u["start"] = amt; u["cash"] = amt
        u["positions"] = {}; u["orders"] = []; u["pending"] = {}
        if name: u["name"] = name
        put(u)
    return (f"🔄 Fresh start! Your fake cash is back to {money(amt)}.\n\n"
            "Your old trades stay in /history. Bags you still held were cleared (not sold), and open orders were cancelled.\n\n"
            "Try it: /buy <token address> 50")


def stoploss(cid, args):
    with LOCK:
        u = get(cid)
        if not u: return "🎮 Send /practice first to get your fake $1,000."
        if not args: return f"🛑 Stop-loss is {'off' if not u.get('stoploss_pct') else 'at -'+format(u['stoploss_pct'],'g')+'%'}. Set it with /stoploss 30, or /stoploss off."
        if args[0].lower() == "off": u["stoploss_pct"] = None
        else:
            try: v = float(args[0].rstrip("%")); assert 1 <= v <= 99
            except Exception: return "Pick a number from 1 to 99, like /stoploss 30."
            u["stoploss_pct"] = v
        put(u)
    sl = u["stoploss_pct"]
    return "🛑 Stop-loss is off." if not sl else f"🛑 Done. Anything down {sl:g}% gets sold for you (checked about every minute). A token's own /sl overrides this."


def copy_targets():
    """Public view of copyable wallets: n, address, chain, label (public), desc. Never the owner's nickname."""
    return gate.public_wallets()


def target_list(ws):
    return "\n".join(f"{w['n']}. {w['label']}: {w['desc']}" for w in ws)


def migrate(u):
    """Old state stored the owner's nickname. Re-key to the address and the public label. Returns True if changed."""
    nick = {w["label"]: w["address"] for w in gate.load(gate.WALLETS, [])}; ch = False
    cp = u.get("copy")
    if cp and cp.get("address") and cp.get("wallet") != gate.public_name(cp["address"]):
        cp["wallet"] = gate.public_name(cp["address"]); ch = True
    for x in list(u.get("positions", {}).values()) + u.get("history", []):
        v = x.get("via", "")
        if v.startswith("copy:") and v[5:] in nick: x["via"] = "copy:" + nick[v[5:]]; ch = True
    return ch


def migrate_all():
    n = 0
    for f in os.listdir(DIR):
        if not re.fullmatch(r"\d+\.json", f): continue
        with LOCK:
            u = gate.load(os.path.join(DIR, f), None)
            if u and migrate(u): put(u); n += 1
    return n


def copy(cid, args):
    with LOCK:
        u = get(cid)
        if not u: return "🎮 Send /practice first to get your fake $1,000."
        ws = copy_targets()
        if not args: return "🤖 How to copy: /copy <number> [amount per trade], e.g. /copy 1 25\n\nYou can copy:\n" + target_list(ws)
        usd = gate.cfg().get("practice_copy_default_usd", 25)
        if len(args) > 1:
            try: usd = float(args[-1].lstrip("$")); args = args[:-1]
            except ValueError: pass
        k = " ".join(args).strip().lower().lstrip("#")
        w = next((w for w in ws if str(w["n"]) == k or w["label"].lower() == k or w["label"].lower().replace(" #", " ") == k or w["address"].lower() == k), None)
        if not w: return "🤔 I don't know that one. Pick a number:\n" + target_list(ws)
        u["copy"] = {"wallet": w["label"], "address": w["address"], "usd": usd, "since": now()}; put(u)
    return (f"🤖 You're now copying {w['label']} with {money(usd)} of fake money a trade. When they sell, you sell.\n"
            f"We check hourly, so you might be up to an hour behind them.\n"
            f"🛡 Risky tokens are {'skipped' if u.get('copygate', True) else 'copied too'} (/copygate to change). /uncopy to stop.")


def uncopy(cid):
    with LOCK:
        u = get(cid)
        if not u or not u.get("copy"): return "You're not copying anyone right now."
        w = gate.public_name(u["copy"]["address"]); u["copy"] = None; put(u)
    return f"✋ Stopped copying {w}. Anything you already hold stays; /sell when you like."


def copygate(cid, args):
    with LOCK:
        u = get(cid)
        if not u: return "🎮 Send /practice first to get your fake $1,000."
        if not args or args[0].lower() not in ("on", "off"): return f"🛡 Safety filter is {'on' if u.get('copygate', True) else 'off'}. Use /copygate on or /copygate off."
        u["copygate"] = args[0].lower() == "on"; put(u)
    return "🛡 On: copies skip tokens that fail our safety check." if u["copygate"] else "⚠️ Off: every buy gets copied, even risky ones."


def traded_words(u):
    """Display only: distinct tokens across history + open positions, with buy count. e.g. '1 token (5 buys)'."""
    h = era(u)  # current run only (since last /reset), same as the % on the board
    n = len({x.get("token") for x in h if x.get("token")} | set(u["positions"])); b = sum(x.get("side") == "BUY" for x in h)
    return f"{n} token{'' if n == 1 else 's'}" + (f" ({b} buy{'' if b == 1 else 's'})" if b != n else "")


def leaderboard(cid=None):
    """Live practice board (cash + open cost basis). Contest finals stay on /finalscore snapshot."""
    rows = []
    try:
        import tiers; whales = tiers.badge_set()
    except Exception: whales = set()
    owner = gate.cfg().get("owner_chat_id")  # Nov 28 2026: owner hidden from the public board
    for f in os.listdir(DIR):
        if not re.fullmatch(r"\d+\.json", f): continue
        u = gate.load(os.path.join(DIR, f), None)
        if not u: continue
        if owner is not None and u.get("chat_id") == owner: continue
        tot = u["cash"] + sum(p["cost"] for p in u["positions"].values())  # cost basis: no price calls for everyone
        t = len(era(u)) + len(u["positions"])
        if t == 0: continue
        rows.append(((tot - u["start"]) / u["start"] * 100, ("🐋 " if u["chat_id"] in whales else "") + (u.get("name") or "anon"), u["chat_id"] == cid, t, traded_words(u)))
    if not rows: return "🏆 No trades yet. Be the first: /practice"
    rows.sort(reverse=True)
    medal = {1: "🥇", 2: "🥈", 3: "🥉"}
    body = "🏆 Practice leaderboard\n" + "\n".join(
        f"{medal.get(i, str(i)+'.')} {n}{' (you)' if me else ''}: {r:+.1f}% · {w}" for i, (r, n, me, t, w) in enumerate(rows[:10], 1))
    footer = ""
    if not comp_end():
        footer += "\nOpen positions count at what was paid."
    footer += "\nLive board. Contest finals: /finalscore"
    return body + "\n" + footer


def copy_fills(scan, gate_cache, closes=None):
    """Called by push: mirror buys/sells of copied wallets. Returns {chat_id: [messages]}. gate_cache: token->gate result.
    closes (optional dict) gets {chat_id: history index of the last close} so push can add a Share PnL card button."""
    out = {}; closes = {} if closes is None else closes
    try: warm([(s["token"], s["chain"]) for s in scan.get("swaps", [])])
    except Exception: pass
    for f in os.listdir(DIR):
        if not re.fullmatch(r"\d+\.json", f): continue
        with LOCK:
            u = gate.load(os.path.join(DIR, f), None)
            if not u or not u.get("copy"): continue
            migrate(u); cp = u["copy"]; who = gate.public_name(cp["address"]); done = set(u.get("copied", [])); msgs = []
            for s in scan.get("swaps", []):
                if s.get("wallet", "").lower() != cp["address"].lower(): continue
                key = f"{s['tx']}:{s['token']}:{s['side']}"
                if key in done: continue
                done.add(key)
                if s["side"] == "BUY":
                    if s["token"] in u["positions"]: continue  # one copy per token
                    g = gate_cache.get(s["token"])
                    if u.get("copygate", True) and g and g["token_check"]["verdict"] in ("KILL", None):
                        msgs.append(f"⏭️ {who} bought ${s.get('symbol') or '?'}, but it failed our safety check, so we skipped it."); continue
                    q = price(s["token"], s["chain"], cache_only=True)  # warm() already ran; no Dex I/O under LOCK
                    if not q: msgs.append(f"⏭️ Couldn't copy ${s.get('symbol') or '?'}: no live price."); continue
                    usd = min(cp["usd"], u["cash"])
                    if usd < 1: msgs.append(f"⏭️ Out of fake cash, so we couldn't copy ${q[1]}."); continue
                    ok, err = buy_fill_ok(s["token"], usd, q[2], q[0], q[1], cache_only=True)
                    if not ok:
                        msgs.append(f"⏭️ Couldn't copy ${q[1]}: {err}"); continue
                    _, err = _buy(u, s["token"], usd, q[0], q[1], q[2], f"copy:{cp['address']}", tags={"alert_type": "copy", "verdict": (g or {}).get("verdict")})
                    mc = mcap_for(s["token"], s["chain"], cache_only=True)
                    msgs.append(err or f"🤖 {who} bought ${q[1]}, so you did too: {money(usd)} {buy_px_line(q[0]*(1+fee()), mc)}.\n💵 Fake cash left: {money(u['cash'])}")
                elif s["side"] == "SELL" and s["token"] in u["positions"] and u["positions"][s["token"]].get("via", "").startswith("copy"):
                    q = price(s["token"], s["chain"], cache_only=True)  # warm() already ran; no Dex I/O under LOCK
                    if not q: msgs.append(f"⚠️ {who} sold ${s.get('symbol') or '?'} but there's no live price. Sell it yourself with /sell."); continue
                    pos = u["positions"][s["token"]]; sym = pos["symbol"]
                    got_est = float(pos.get("qty") or 0) * q[0] * (1 - fee())
                    pct_est = (got_est - float(pos.get("cost") or 0)) / float(pos["cost"]) * 100 if pos.get("cost") else 0
                    ok, err = sell_fill_ok(s["token"], pos, q[0], pct_est, got_est, cache_only=True)
                    if not ok:
                        msgs.append(f"⚠️ {who} sold ${sym}, but practice blocked your copy fill: {err}"); continue
                    got, pl = _sell(u, s["token"], 100, q[0], f"copy:{cp['address']}")
                    msgs.append(f"🤖 {who} sold ${sym}, so you did too: {money(got)} back ({'+' if pl>=0 else ''}{money(pl)}).\n💵 Fake cash: {money(u['cash'])}")
            if u.get("stoploss_pct"):
                _, _, stopped, _live = value(u, cache_only=True)
                if stopped: msgs.append("🛑 Stop-loss sold: " + ", ".join(stopped))
            u["copied"] = sorted(done)[-2000:]; put(u)
            sells = [i for i, x in enumerate(u["history"]) if x["side"] == "SELL"]
            if msgs and sells and u["history"][sells[-1]].get("ts", 0) > time.time() - 600 and any("sold" in m for m in msgs): closes[u["chat_id"]] = sells[-1]
            if msgs: out[u["chat_id"]] = msgs
    return out


# ---- PnL cards ----
def share_btn(idx): return ("🧾 Share PnL card", f"pc:h{idx}")


# ---- Gojo mood presets under trade PnL cards (callback pm:{ref}:{code}) ----
MOOD_CODES = (("Auto", "a"), ("😎", "b"), ("😒", "s"), ("😴", "l"), ("😭", "c"), ("🎉", "w"))
# Map button code → _gojo mood key. None = auto from pct (band/sass/sleep via mood()).
MOOD_FORCE = {"a": None, "b": "up", "s": "down", "l": "flat", "c": "cry", "w": "win"}


def mood_kb(ref, active="a"):
    """Inline keyboard rows for Gojo mood presets. active = letter a/b/s/l/c/w."""
    active = active if active in MOOD_FORCE else "a"
    rows, row = [], []
    for label, code in MOOD_CODES:
        text = ("✅ " + label) if code == active else label
        row.append((text, f"pm:{ref}:{code}"))
        if len(row) == 3:
            rows.append(row)
            row = []
    if row:
        rows.append(row)
    return rows


def pnl_ref(cid, key):
    """Stable short key for mood callbacks. Prefer hN for closed sells, token for opens."""
    key = str(key or "")
    u = get(cid)
    if not u:
        return key
    h = u["history"]
    if key.startswith("h") and key[1:].isdigit():
        return key
    if key.isdigit():
        n = int(key)
        rh = list(reversed(h[-15:]))
        if not 1 <= n <= len(rh):
            return key
        x = rh[n - 1]
        if x["side"] == "SELL":
            return f"h{len(h) - n}"
        tok = x["token"]
        if tok in u["positions"]:
            return tok
        idx = len(h) - n
        later = [i for i in range(idx + 1, len(h)) if h[i]["side"] == "SELL" and h[i]["token"] == tok]
        return f"h{later[0]}" if later else tok
    t = find_pos(u, key)
    if isinstance(t, str) and t.startswith("AMBIG:"):
        return key
    if t:
        return t
    last = [i for i, x in enumerate(h) if x["side"] == "SELL" and (
        x["symbol"].lower() == key.lower() or x["token"].lower() == key.lower())]
    if last:
        return f"h{last[-1]}"
    return key




def _ts_from(s):
    try: return datetime.strptime(f"{datetime.now(gate.LAGOS).year} {s.replace(' WAT', '')}", "%Y %d %b %H:%M").replace(tzinfo=gate.LAGOS).timestamp()
    except Exception: return None


def _approx_entry_mc(entry_px, now_px, now_mc):
    """Stable-supply estimate: entry_mc ≈ now_mc * (entry_px / now_px). None if any input unusable."""
    try:
        entry_px, now_px, now_mc = float(entry_px), float(now_px), float(now_mc)
    except (TypeError, ValueError):
        return None
    if now_px <= 0 or entry_px <= 0 or not now_mc or now_mc <= 0:
        return None
    return now_mc * (entry_px / now_px)


def _closed(x):
    o = x.get("opened_ts") or (_ts_from(x["opened"]) if x.get("opened") else None)
    end = x.get("ts") or _ts_from(x["t"])
    cost = x["usd"] - x["pl"]
    entry = x.get("entry_px") or x["px"]
    exit_px = x["px"]
    # Closed MC is display sugar: cache_only only (mood taps / /pnl N must not re-hit Dex).
    # Prefer stored entry_mc; approx from cached exit MC when present.
    exit_mc = mcap_for(x.get("token"), x.get("chain"), cache_only=True) if x.get("token") else None
    entry_mc = x.get("entry_mc")
    if entry_mc is None and exit_mc and exit_px:
        entry_mc = _approx_entry_mc(entry, exit_px, exit_mc)
    d = {"symbol": x["symbol"], "chain": x.get("chain"), "entry": entry, "exit": exit_px, "pl": x["pl"],
         "pct": x.get("pct", x["pl"] / cost * 100 if cost else 0), "hold_sec": end - o if o and end else None,
         "open": False, "when": x["t"], "source": _source(x.get("via"))}
    if entry_mc: d["entry_mc"] = entry_mc
    if exit_mc: d["exit_mc"] = exit_mc
    return d


def _open(t, p):
    q = price(t, p["chain"])
    if not q: return None
    v = p["qty"] * q[0] * (1 - fee())
    cap = drained_cap(t, p["chain"], v, cache_only=True)
    if cap is not None: v = cap; q = (v / p["qty"] / (1 - fee()) if p["qty"] else 0,) + tuple(q[1:])  # drained pool: show sellable value
    pl = v - p["cost"]
    o = p.get("ts") or _ts_from(p.get("opened", ""))
    entry = p["cost"] / p["qty"] if p["qty"] else q[0]
    # price() already filled PAIRS; mcap is same-cache sugar — never a second Dex wait.
    now_mc = mcap_for(t, p["chain"], cache_only=True)
    entry_mc = p.get("entry_mc")
    if entry_mc is None and now_mc and q[0] > 0:
        entry_mc = _approx_entry_mc(entry, q[0], now_mc)
    d = {"symbol": p["symbol"], "chain": p["chain"], "entry": entry, "exit": q[0], "pl": pl,
         "pct": pl / p["cost"] * 100 if p["cost"] else 0, "hold_sec": time.time() - o if o else None,
         "open": True, "when": "", "source": _source(p.get("via"))}
    if entry_mc: d["entry_mc"] = entry_mc
    if now_mc: d["exit_mc"] = now_mc
    return d


def _source(via):
    """Public source line for a card: never the nickname."""
    via = via or ""
    if via.startswith("copy:"): return "Copied " + gate.public_name(via[5:]) if not via[5:] in {w["label"] for w in gate.load(gate.WALLETS, [])} else "Copied a wallet"
    return "Stop-loss sale" if via == "stop-loss" else "Take-profit sale" if via == "take-profit" else None


def portfolio_stats(cid):
    # Hard ≤3s warm for /pnl card — never soft-miss 5s path. Render with cache_only after.
    u0 = get(cid)
    if u0:
        warm_budgeted([(t, p.get("chain")) for t, p in u0.get("positions", {}).items()], _PNL_WARM_BUDGET)
    with LOCK:
        u = get(cid)
        if not u: return None
        tot, lines, _, _live = value(u, cache_only=True)
    sells = [x for x in era(u) if x["side"] == "SELL"]  # same run as the balance shown
    best = max(sells, key=lambda x: x["pl"], default=None)
    return {"name": u.get("name"), "balance": tot, "start": u["start"], "pl": tot - u["start"], "pct": (tot - u["start"]) / u["start"] * 100,
            "wins": sum(x["pl"] > 0 for x in sells), "losses": sum(x["pl"] <= 0 for x in sells),
            "best": {"symbol": best["symbol"], "pl": best["pl"]} if best and best["pl"] > 0 else None, "open_count": len(u["positions"])}


def trade_data(cid, key):
    """key: symbol/address, a number from /history (1 = newest), or 'h<index>' from a button. Returns (data, error)."""
    u = get(cid)
    if not u: return None, "🎮 Send /practice first to get your fake $1,000."
    h = u["history"]
    if key.startswith("h") and key[1:].isdigit():
        i = int(key[1:])
        if i >= len(h) or h[i]["side"] != "SELL": return None, "⌛ I can't find that trade anymore."
        return _closed(h[i]), None
    if key.isdigit():
        n = int(key); rh = list(reversed(h[-15:]))
        if not 1 <= n <= len(rh):
            opens = list(u["positions"].items())
            return None, f"There's no trade {n} in your /history." if not opens else f"Pick a number from /history (1 to {len(rh)}), or a symbol like /pnl {opens[0][1]['symbol']}."
        x = rh[n - 1]
        if x["side"] == "SELL": return _closed(x), None
        key = x["token"]  # a buy: show the position if still open, else the sell that closed it
        if key not in u["positions"]:
            idx = len(h) - n
            later = [y for y in h[idx + 1:] if y["side"] == "SELL" and y["token"] == key]
            return (_closed(later[0]), None) if later else (None, "I can't find how that one ended.")
    t = find_pos(u, key)
    if isinstance(t, str) and t.startswith("AMBIG:"):
        return None, ambiguous_sell_msg(u, t[6:])
    if t:
        d = _open(t, u["positions"][t])
        return (d, None) if d else (None, no_price_msg(t, u["positions"][t].get("chain")))
    last = [x for x in h if x["side"] == "SELL" and (x["symbol"].lower() == key.lower() or x["token"].lower() == key.lower())]
    if last: return _closed(last[-1]), None
    return None, "I can't find that one. Try /pnl with a number from /history, or a symbol you've traded."


def _call_verdict(chain, token):
    """Verdict stored on the Call pumps call record, or None. Never raises."""
    try:
        import fomo
        return (fomo._calls().get(f"{chain}:{(token or '').lower()}") or {}).get("verdict")
    except Exception:
        return None


def snipe(cid, token, chain, usd=50.0, tags=None):
    """Practice snipe from a launch card: no new safety check (the launch scan already did it), but same pool-depth
    rules as /buy + confirm — no fill when untradable, size capped by LIQ_MAX_FRAC of pool."""
    import launches
    with LOCK:
        u = get(cid)
        if not u: return "🎮 Send /practice first to get your fake $1,000."
    warm([(token, chain)])
    q = price_quote(token, chain, prefer="birdeye", chat=cid)
    if not q: return no_price_msg(token, chain)
    ok, err = buy_fill_ok(token, usd, q[2], q[0], q[1])
    if not ok: return err
    v = launches.saved_verdict(q[2], token) or {}
    with LOCK:
        u = get(cid)
        # Re-check cache_only under LOCK (warm already done; no Dex I/O under LOCK).
        ok, err = buy_fill_ok(token, usd, q[2], q[0], q[1], cache_only=True)
        if not ok: return err
        tg = dict(tags or {})
        if not tg.get("verdict") and v.get("verdict"): tg["verdict"] = v.get("verdict")
        if not tg.get("verdict") and tg.get("alert_type") == "call_pumps": tg["verdict"] = _call_verdict(q[2], token)
        pos, err = _buy(u, token, usd, q[0], q[1], q[2], "snipe", tags=tg)
        if err: return err
        put(u)
    note = {"BUY": "🟢 It looked clean when we flagged it.", "CAREFUL": "🟡 We flagged it as careful, so keep it small."}.get(v.get("verdict"), "")
    mc = mcap_for(token, chain, cache_only=True)
    return gate.Html(f"✅ Bought {money(usd)} of ${gate.esc(q[1])} {buy_px_line(q[0]*(1+fee()), mc)}.\n"
                     f"💵 Fake cash left: {money(u['cash'])}" + (f"\n{note}" if note else "") + "\n\n<i>🎮 Practice mode · fake money only</i>" + birdeye.credit_html(q[3]))


# ---- Fumbled trades: how much more a closed trade would have made if held to the peak after the sale ----
OHLCV = cache.TTL(900, miss_ttl=120)
GT_NET = {"solana": "solana", "ethereum": "eth", "bsc": "bsc", "base": "base", "arbitrum": "arbitrum", "polygon": "polygon_pos", "avalanche": "avax"}


# Public quote-token contract addresses (wrapped SOL, USDC, USDT, WETH on Base, WETH, USDC), built from parts.
QUOTES = {"So" + "1" * 40 + "2", "EPjFWdd5AufqSSqeM2qN1xzybapC8G4wEGGkZwyTDt1v", "Es9vMFrzaCERmJfrF4H2FYD4KCoNkY11McCe8BenwNYB",
          "0x42" + "0" * 37 + "6", "0xc02aaa39b223fe8d0a0e5c4f27ead9083c756cc2", "0xa0b86991c6218b36c1d19d4a2e9eb0ce3606eb48"}
SIDES = cache.TTL(86400, miss_ttl=120)


def _pool(token, chain):
    """Best pool with the token as DexScreener base; prefer SOL/USDC/USDT (or WETH/USDC) quoted pools."""
    ps = cache.PAIRS.get(token.lower(), lambda: _pairs(token)) or []
    ps = [p for p in ps if p["baseToken"]["address"].lower() == token.lower() and (not chain or p["chainId"] == chain)]
    liq = lambda p: (p.get("liquidity") or {}).get("usd") or 0
    good = [p for p in ps if p["quoteToken"]["address"] in QUOTES or p["quoteToken"]["address"].lower() in QUOTES]
    good = [p for p in good if liq(p) >= 1000] or good
    return max(good or ps, key=liq) if (good or ps) else None


def _gt(url, params=None):
    """GeckoTerminal GET with a short backoff on 429 (free tier is ~30 calls/min)."""
    # Shared gt.py limiter. OHLCV is cached by OHLCV/SIDES above, so no gt cache here (ttl=0).
    r = gt.get(url, params, ttl=0, wait=15.0, timeout=15)
    return r if r is not None else gt.R(429, None)


def _side(net, pool, token):
    """'base' or 'quote': which side of the GeckoTerminal pool is our token (GT and DexScreener can disagree)."""
    def f():
        try:
            r = _gt(f"https://api.geckoterminal.com/api/v2/networks/{net}/pools/{pool}")
            rel = r.json()["data"]["relationships"]
            for side in ("base", "quote"):
                if rel[f"{side}_token"]["data"]["id"].split("_", 1)[1].lower() == token.lower(): return side
        except Exception: return None
        return None
    return SIDES.get((net, pool, token.lower()), f)


def _candles(net, pool, tf, agg, side="base"):
    def f():
        try:
            r = _gt(f"https://api.geckoterminal.com/api/v2/networks/{net}/pools/{pool}/ohlcv/{tf}", {"aggregate": agg, "limit": 1000, "token": side})
            return r.json()["data"]["attributes"]["ohlcv_list"] if r.ok else None
        except Exception: return None
    return OHLCV.get((net, pool, tf, agg, side), f)


def peak_after(token, chain, ts, with_market=False):
    """(peak_usd, source[, market_close_at_ts]). Peak = highest CLOSE after ts on the token's own side of its pool,
    ignoring candles whose wick is >3x their close. Falls back to the live price (source 'now')."""
    p = _pool(token, chain); net = GT_NET.get((p or {}).get("chainId") or chain or "")
    ch = (p or {}).get("chainId") or chain or ""
    if p and ts and birdeye.allowed() and birdeye.xchain(ch):
        try:
            age = time.time() - ts
            typ, step = ("15m", 900) if age < 9 * 86400 else ("1H", 3600) if age < 40 * 86400 else ("1D", 86400)
            cs = birdeye.ohlcv_pair(ch, p["pairAddress"], typ=typ, time_from=int(ts) - step, time_to=int(time.time())) or []
            after = [c for c in cs if c["t"] >= ts - step and c["c"]]
            if after:
                mk = after[0]["c"] if after[0]["t"] <= ts else None
                after = [c for c in after if c["t"] + step > ts and c["t"] >= ts - step]
                if after:
                    pk = max(c["c"] for c in after)
                    return (pk, "peak", mk) if with_market else (pk, "peak")
        except Exception:
            pass
    if p and net and ts:
        side = _side(net, p["pairAddress"], token)
        if side:
            age = time.time() - ts
            tf, agg, step = ("minute", 15, 900) if age < 9 * 86400 else ("hour", 1, 3600) if age < 40 * 86400 else ("day", 1, 86400)
            cs = sorted(_candles(net, p["pairAddress"], tf, agg, side) or [], key=lambda c: c[0])
            after = [c for c in cs if c[0] >= ts - step and c[4]]
            if after:
                mk = after[0][4] if after[0][0] <= ts else None
                after = [c for c in after if c[0] + step > ts and c[0] >= ts - step]
                pk = max(c[4] for c in after)
                return (pk, "peak", mk) if with_market else (pk, "peak")
    q = price(token, chain)
    r = (q[0], "now") if q else (None, None)
    return r + (None,) if with_market else r


def fumble_ok(sold, peak, market):
    """Sanity checks: no >1000x peaks, and the sell price must be within 5x of the market close at sell time."""
    if not peak or peak <= sold or peak / sold > 1000: return False
    if market and (sold / market > 5 or market / sold > 5): return False
    return True


# Oct 31 2026: /fumbles speed. Peaks are cached on disk per sell; a peak looked up once the sell is 3+ days old
# is final and never fetched again, younger ones refresh after 30 min. Lookups run in parallel with a time cap;
# anything not done in time keeps filling the cache in the background for the next /fumbles.
FUMBLE_FILE = os.path.join(gate.HERE, "practice", "fumble_peaks.json")
FUMBLE_FREEZE_S, FUMBLE_FRESH_S, FUMBLE_MISS_S, FUMBLE_BUDGET_S, FUMBLE_MAX = 3 * 86400, 1800, 6 * 3600, 7.0, 40
_FLOCK = threading.Lock(); _FC = None; _FINFLIGHT = set()
from concurrent.futures import ThreadPoolExecutor as _TPE, wait as _fwait
_FPOOL = _TPE(max_workers=2, thread_name_prefix="fumble")


def _fcache():
    global _FC
    if _FC is None:
        try: _FC = json.load(open(FUMBLE_FILE))
        except Exception: _FC = {}
    return _FC


def _fkey(x, ts): return f"{x.get('chain') or ''}|{x['token']}|{int(ts or 0)}"


def _fcached(key, ts, now):
    """(pk, src, mk) from the disk cache if still valid, else None."""
    with _FLOCK: e = _fcache().get(key)
    if not e: return None
    pk, src, mk, at = e
    if src != "peak": return e[:3] if now - at < FUMBLE_MISS_S else None
    if at - (ts or 0) >= FUMBLE_FREEZE_S or now - at < FUMBLE_FRESH_S: return (pk, src, mk)
    return None


def _ffetch(key, token, chain, ts):
    try:
        pk, src, mk = peak_after(token, chain, ts, True)
        # Cache real peaks, and "no market at all" (dead token). Anything else may be a GeckoTerminal 429: retry next time.
        if src == "peak" or (src != "peak" and _pool(token, chain) is None):
            with _FLOCK:
                c = _fcache(); c[key] = [pk, src, mk, time.time()]
                try: gate.atomic_dump(c, FUMBLE_FILE)
                except Exception: pass
        return pk, src, mk
    finally:
        with _FLOCK: _FINFLIGHT.discard(key)


def fumbles(cid, top=3, budget_s=None):
    u = get(cid)
    if not u: return None
    sells = [x for x in era(u) if x["side"] == "SELL" and x.get("px") and x.get("usd")][-FUMBLE_MAX:]  # this run only (since last /reset)
    now = time.time(); res = {}; futs = {}
    for i, x in enumerate(sells):
        ts = x.get("ts") or _ts_from(x["t"]); key = _fkey(x, ts)
        hit = _fcached(key, ts, now)
        if hit: res[i] = hit; continue
        with _FLOCK:
            if key in _FINFLIGHT: continue
            _FINFLIGHT.add(key)
        futs[_FPOOL.submit(_ffetch, key, x["token"], x.get("chain"), ts)] = i
    if futs:
        done, _ = _fwait(list(futs), timeout=FUMBLE_BUDGET_S if budget_s is None else budget_s)
        for f in done:
            try: res[futs[f]] = f.result()
            except Exception: res[futs[f]] = (None, None, None)
    out = []
    for i, x in enumerate(sells):
        if i not in res: continue
        pk, src, mk = res[i]
        if not pk or src != "peak": continue
        exit_raw = x["px"] / (1 - fee()); qty = x["usd"] / x["px"]
        missed = qty * pk * (1 - fee()) - x["usd"]
        if missed > 0.01 and fumble_ok(exit_raw, pk, mk):
            out.append({"symbol": x["symbol"], "sold": exit_raw, "peak": pk, "missed": missed, "x": pk / exit_raw, "src": src, "when": x["t"]})
    out.sort(key=lambda f: -f["missed"])
    return {"name": u.get("name"), "total": sum(f["missed"] for f in out), "count": len(out), "checked": len(res),
            "pending": len(sells) - len(res), "top": out[:top]}


# ---- paste-to-buy -------------------------------------------------------------
SOL_RE = re.compile(r"[1-9A-HJ-NP-Za-km-z]{32,44}")
EVM_RE = re.compile(r"0x[0-9a-fA-F]{40}")
def is_addr(t): return bool(SOL_RE.fullmatch(t) or EVM_RE.fullmatch(t))
def default_buy(u): return float((u or {}).get("default_buy") or gate.cfg().get("practice_default_buy_usd", 50))
def sell_btns(token): return [("💸 Sell 25%", f"ps:25:{token}"), ("💸 Sell 50%", f"ps:50:{token}"), ("💸 Sell all", f"ps:100:{token}")]
WALLET_HINT = "🤔 I couldn't find a token with a market at that address. If it's a Solana wallet, send /fumbles {a} to see what it sold too early."


def setbuy(cid, args):
    if not get(cid): return "🎮 Send /practice first to get your fake $1,000."
    if not args: return f"⚡ Paste-to-buy amount: {money(default_buy(get(cid)))}. Change it with /setbuy 50."
    try: usd = float(args[0].lstrip("$").replace(",", "."))
    except ValueError: return "The amount should be a number, like 50."
    if not 0 < usd <= 1_000_000: return "The amount needs to be more than $0."
    with LOCK:
        u = get(cid); u["default_buy"] = round(usd, 2); put(u)
    return f"⚡ Done. Pasting a token address now fake-buys {money(usd)} straight away."


def paste_buy(cid, token):
    """Practice user pasted a contract: check it, then fake-buy their default amount (extra tap if it fails safety).
    Same pool-depth rules as /buy: untradable or oversized → refuse, no Confirm."""
    u = get(cid); usd = default_buy(u)
    chain_hint = "solana" if SOL_RE.fullmatch(token) else None
    gate_fut = _WARM.submit(lambda t=token, c=chain_hint: gate.token_check(t, c, False, refresh=True))
    q = price_quote(token, prefer="birdeye", chat=cid)
    if not q:
        try: gate_fut.result(timeout=0.01)
        except Exception: pass
        return WALLET_HINT.format(a=token) if SOL_RE.fullmatch(token) else no_price_msg(token)
    if usd > u["cash"] + 1e-9:
        try: gate_fut.result(timeout=0.01)
        except Exception: pass
        return f"Not enough fake cash for your {money(usd)} paste-buy. You have {money(u['cash'])}. /setbuy changes the amount."
    ok, err = buy_fill_ok(token, usd, q[2], q[0], q[1])
    if not ok:
        try: gate_fut.result(timeout=0.01)
        except Exception: pass
        return err
    try: tc = gate_fut.result()
    except Exception: tc = None
    use_tc = None
    if tc and tc.get("exit_code") in (0, 1, 2):
        tc_ch = gate.norm_chain(tc.get("chain"))
        want = gate.norm_chain(q[2])
        if gate.norm_chain(chain_hint) == want or tc_ch == want or chain_hint is None:
            use_tc = tc
    g = gate.gate(token, q[2], narrative=False, tc=use_tc)
    pid = uuid.uuid4().hex[:8]
    with LOCK:
        u = get(cid); u["pending"] = {pid: {"token": token, "usd": usd, "chain": q[2], "ts": time.time(), "verdict": g.get("verdict")}}; put(u)
    if g.get("verdict") == "SKIP" or (g.get("token_check") or {}).get("verdict") == "KILL":
        txt = gate.card_text(g, "⚠️ <b>This one failed our safety check</b>", footer=False, size_line=False)
        mc = mcap_for(token, q[2])
        txt = gate.Html(txt + f"\n\n<b>Fake buy:</b> {money(usd)} of ${gate.esc(q[1])} {buy_px_line(q[0], mc, preview=True)}.\nStill want it? Tap confirm within 5 min.\n\n<i>🎮 Practice mode · fake money only</i>" + birdeye.credit_html(q[3]))
        return txt, g["buttons"], [("⚠️ Buy anyway (fake)", f"pb:{pid}"), ("✖️ Cancel", f"px:{pid}")]
    r = confirm(cid, f"pb:{pid}")
    head = gate.PLAIN.get(g['verdict'], '') + "\n" + f"{gate.ICON.get(g['verdict'], '')} {gate.WORD.get(g['verdict'], '')} ${(g.get('symbol') or '?').lstrip('$')}\n"
    if not r.startswith("✅"): return head + r
    return head + r + f"\n⚡ Paste-buy uses {money(usd)} (/setbuy to change).", None, [sell_btns(token), [tpsl_btn(token)]]


def paste_check(token, chat=None):
    """Non-practice user pasted a contract: safety verdict + real-wallet deep links (same as /buy's check)."""
    if SOL_RE.fullmatch(token) and not price(token): return WALLET_HINT.format(a=token)
    _snap = cgsnap.safe_prefetch(token, None)
    g = gate.gate(token, None, narrative=False, refresh=True, score_for=chat)
    txt = gate.card_text(g, "🔎 <b>Here's our check on that token</b>")
    txt = cgsnap.safe_attach(txt, _snap, g)
    return gate.Html(txt + "\n\n<i>Want to try it with fake money first? Send /practice, then just paste addresses to fake-buy.</i>"), g["buttons"], (cgsnap.buttons(_snap, g) or None)


# ---- Win cards: auto card on closes of +WIN_PCT% or more (max WIN_DAILY per player per day), and /wincard ----
WIN_PCT, WIN_DAILY = 20.0, 3


def _flag_win(u, entry):
    """Called from _sell: queue a win card. The bot's win thread (bot.py) sends it; works across processes since it lives in the user file."""
    try:
        if is_auto(entry.get("via")): return  # Nov 28 2026: no win cards for owner auto_buy test sells
        if entry.get("pct", 0) >= WIN_PCT and entry.get("pl", 0) > 0:
            u.setdefault("win_pending", []).append(len(u["history"]) - 1)
    except Exception: pass


def win_data(u, idx):
    import refs
    d = _closed(u["history"][idx])
    d["name"] = u.get("name") or "anon"  # same as the leaderboard
    d["ref"] = refs.link(u["chat_id"])
    return d


def take_wins():
    """Pop queued wins from every user file. Returns [(chat_id, data)] within the daily cap; the rest are dropped."""
    out = []; today = datetime.now(gate.LAGOS).strftime("%Y-%m-%d")
    for f in os.listdir(DIR):
        if not re.fullmatch(r"\d+\.json", f): continue
        p = os.path.join(DIR, f)
        try:
            u0 = gate.load(p, None)
            if not u0 or not u0.get("win_pending"): continue
        except Exception: continue
        with LOCK:
            u = gate.load(p, None)
            q = (u or {}).pop("win_pending", None)
            if not q: continue
            wc = u.get("win_cards") or {}
            if wc.get("day") != today: wc = {"day": today, "n": 0}
            for i in q:
                if wc["n"] >= WIN_DAILY: break
                if i >= len(u["history"]) or u["history"][i]["side"] != "SELL": continue
                if time.time() - (u["history"][i].get("ts") or 0) > 3600: continue
                wc["n"] += 1; out.append((u["chat_id"], win_data(u, i)))
            u["win_cards"] = wc; put(u)
    return out


def best_win(cid):
    """(data, None) for the best closed trade by %, or (None, message)."""
    u = get(cid)
    if not u: return None, "🎮 Send /practice first to get your fake $1,000."
    sells = [i for i, x in enumerate(u["history"]) if x["side"] == "SELL" and x.get("pl", 0) > 0]
    if not sells: return None, "🦊 No winning trades closed yet. Close one in profit and I'll make you a win card! /portfolio shows what you hold."
    i = max(sells, key=lambda j: (u["history"][j].get("pct", 0), u["history"][j]["pl"]))
    return win_data(u, i), None


# ---- Per-trade take-profit / stop-loss (percent vs entry, after fees, same as the portfolio %) ----
TP_CHOICES, SL_CHOICES = (50, 100, 200), (20, 30, 50)


def eff_sl(u, p):
    """The position's own stop-loss, else the user-wide /stoploss default. "sl": None on a position means paused (no default)."""
    return p["sl"] if "sl" in p else u.get("stoploss_pct")


# ---- Bad-price guard for automatic sells ----
LOG = lambda *a: print(time.strftime("%Y-%m-%d %H:%M:%S", time.gmtime()), *a, flush=True)
SUSPECT = {}  # (chat_id, token) -> (first_seen_ts, source); in memory only
HOLD_LOG = {}  # (chat_id, token) -> reason_key; one log per reason until it changes
SUSPECT_DROP_PCT = -90.0  # severe drop needs a second reading
# Lagos Life flex (post-contest Oct 26 2026): pump-% hard cap disabled so deep-pool moons can sell/screenshot.
# Depth guards (LIQ_MAX_FRAC / zero-liq) stay on. None = skip pump-% block in price_ok / sell_fill_ok.
SUSPECT_PUMP_PCT = None  # was 1000.0 (10x); set a float to re-enable
SUSPECT_GAP, SUSPECT_MAX_AGE = 55, 600
LIQ_MAX_FRAC = 0.25  # auto-sell proceeds may not exceed this share of pool liquidity
# SL-gap short second-read (when fill would be far past the user's SL, but not yet ≤ −90):
# trigger if realized is ≥ SL_GAP_PTS past −sl OR pct ≤ SL_GAP_FLOOR; wait SL_GAP_WAIT then re-read same pool.
# Honest gap alert copy when realized is ≥ HONEST_GAP_PTS past −sl.
SL_GAP_PTS, SL_GAP_FLOOR, SL_GAP_WAIT = 15.0, -50.0, 18
HONEST_GAP_PTS = 8.0


def _tpsl_hold(cid, token, key, msg):
    """Log a TP/SL hold/block at most once per (chat, token, reason) until the reason changes."""
    k = (cid, token)
    if HOLD_LOG.get(k) == key:
        return
    HOLD_LOG[k] = key
    LOG(msg)


def _src(token, chain=None, cache_only=False):
    """Which pool the price came from (best-liquidity DexScreener pair address, else 'gt').
    cache_only=True: never network / never wait on inflight (safe under practice.LOCK)."""
    try:
        ps = (_pairs_cached(token) if cache_only else cache.PAIRS.get(token.lower(), lambda: _pairs(token))) or []
        ps = [x for x in ps if x.get("priceUsd") and x["baseToken"]["address"].lower() == token.lower() and (not chain or x["chainId"] == chain)]
        return _best_pair(ps).get("pairAddress") if ps else "gt"
    except Exception: return None


def _liq_usd(token, chain=None, cache_only=False):
    """Best-liquidity pool size in USD for this token, or None if unknown.
    cache_only=True: never network / never wait on inflight (safe under practice.LOCK)."""
    try:
        ps = (_pairs_cached(token) if cache_only else cache.PAIRS.get(token.lower(), lambda: _pairs(token))) or []
        ps = [x for x in ps if x.get("priceUsd") and x["baseToken"]["address"].lower() == token.lower() and (not chain or x["chainId"] == chain)]
        if not ps: return None
        return float((_best_pair(ps).get("liquidity") or {}).get("usd") or 0)
    except Exception: return None


def is_tradable_pool(token, chain=None, px=None, cache_only=False):
    """True when a sell is not structurally impossible: live price and usable pool depth.
    Same class as sell_fill_ok price/liq gates (not size or pump caps). Dead bags stay visible
    in portfolio lines (marked) but sell/TP/SL pickers still refuse; positions JSON and cash untouched."""
    if px is None:
        q = price(token, chain, cache_only=cache_only)
        if not q: return False
        px = q[0]
    if not px or px <= 0: return False
    liq = _liq_usd(token, chain, cache_only=cache_only)
    return liq is not None and liq > 0


def _sl_gap_trigger(pct, sl):
    """True when SL would fire but the fill is far past the trigger (short second-read band).
    −90% and worse stay on the long SUSPECT_DROP path instead."""
    if not sl or pct > -float(sl) or pct <= SUSPECT_DROP_PCT:
        return False
    return pct <= -float(sl) - SL_GAP_PTS or pct <= SL_GAP_FLOOR


def _sl_gapped(pct, sl):
    """True when realized is meaningfully worse than the user's SL (honest gap alert copy)."""
    return bool(sl) and pct <= -float(sl) - HONEST_GAP_PTS


def _sl_alert_msg(sym, r, pl, sl):
    """Stop-loss hit alert. Fair fills near SL keep the short line; big gaps name the gap."""
    money_pl = f"{'+' if pl >= 0 else '-'}${abs(pl):,.2f} fake"
    msg = f"🛑 Stop-loss hit: sold ${sym} at {r:+.0f}% ({money_pl})"
    if _sl_gapped(r, sl):
        msg += f"\n(your SL −{float(sl):g}% · price gapped past it)"
    return msg


def _sl_stopped_tag(tag, rpl, pct, sl):
    """Compact portfolio/copy stop-loss line; adds a short gap note when fill gapped past SL."""
    s = f"{tag} ({money(rpl)})"
    if _sl_gapped(pct, sl):
        s = f"{tag} ({money(rpl)} · gapped past −{float(sl):g}%)"
    return s


def _second_read(cid, token, p, pct, kind, need_gap, cache_only=False):
    """Shared same-pool second-reading. kind 'drop90' (~60s) or 'slgap' (~18s).
    SUSPECT values are (ts, src, kind). Returns True only after a fresh enough same-pool re-read."""
    k = (cid, token); sym = p.get("symbol", "?")
    src, now_ = _src(token, p.get("chain"), cache_only=cache_only), time.time(); prev = SUSPECT.get(k)
    # Normalize legacy (ts, src) tuples from before kind was added.
    if prev and len(prev) == 2:
        prev = (prev[0], prev[1], "drop90"); SUSPECT[k] = prev
    if prev and prev[2] == kind and now_ - prev[0] >= need_gap and now_ - prev[0] <= SUSPECT_MAX_AGE and prev[1] == src:
        SUSPECT.pop(k, None); HOLD_LOG.pop(k, None); return True
    if not prev or now_ - prev[0] > SUSPECT_MAX_AGE or prev[1] != src or prev[2] != kind:
        SUSPECT[k] = (now_, src, kind)
    label = "drop" if kind == "drop90" else "SL gap"
    _tpsl_hold(cid, token, f"{'drop' if kind == 'drop90' else 'slgap'}_wait:{int(pct)}",
               f"tpsl: held suspicious price for ${sym} ({pct:+.0f}% {label}, waiting for a second reading)")
    return False


def price_ok(cid, token, p, px, pct, cache_only=False, sl=None):
    """False = don't auto-sell now. Missing/zero price never sells. Proceeds bigger than LIQ_MAX_FRAC of the pool never
    auto-sell (thin / fake Dex prices). When SUSPECT_PUMP_PCT is a float, pumps at/above that % never auto-sell;
    when None (Lagos Life flex), the pump-% block is skipped — depth guards still apply. A drop of 90%+ only sells
    if the same move was also seen on the previous check at least ~60s earlier, from the same pool. SL fills far
    past the user's SL (≥15 pts past −sl, or ≤ −50%) get a shorter same-pool second reading (~18s) when sl is
    passed. Unknown or zero liquidity also blocks auto-sells.
    Hold/block lines log once per (chat, token, reason) until the reason changes; sell decisions unchanged."""
    k = (cid, token); sym = p.get("symbol", "?")
    if not px or px <= 0:
        _tpsl_hold(cid, token, "no_px", f"tpsl: held suspicious price for ${sym} (no or zero price)"); return False
    got = float(p.get("qty") or 0) * px * (1 - fee())
    liq = _liq_usd(token, p.get("chain"), cache_only=cache_only)
    if liq is None or liq <= 0:
        _tpsl_hold(cid, token, "liq_zero", f"tpsl: held thin liquidity for ${sym} (sell ${got:,.0f} vs unknown/zero pool)"); return False
    if got > liq * LIQ_MAX_FRAC:
        _tpsl_hold(cid, token, f"liq_thin:{int(liq)}", f"tpsl: held thin liquidity for ${sym} (sell ${got:,.0f} vs pool ${liq:,.0f})"); return False
    if pct >= CROSS_CHECK_PCT and not _px_agrees(token, p.get("chain"), px, cache_only=cache_only):
        _tpsl_hold(cid, token, "xcheck", f"tpsl: held suspicious price for ${sym} ({pct:+.0f}% not matched by other pools)"); return False
    # Optional pump-% hard cap (disabled when SUSPECT_PUMP_PCT is None — Lagos Life flex).
    if SUSPECT_PUMP_PCT is not None and pct >= SUSPECT_PUMP_PCT:
        SUSPECT.pop(k, None)
        _tpsl_hold(cid, token, f"pump:{int(pct)}", f"tpsl: blocked auto-sell for ${sym} ({pct:+.0f}% pump over {SUSPECT_PUMP_PCT:g}% hard cap)"); return False
    # Severe drop ≤ −90%: long second reading (~60s), unchanged.
    if pct <= SUSPECT_DROP_PCT:
        return _second_read(cid, token, p, pct, "drop90", SUSPECT_GAP, cache_only=cache_only)
    # Big SL gap (still above −90): short second reading when caller passes sl.
    if _sl_gap_trigger(pct, sl):
        return _second_read(cid, token, p, pct, "slgap", SL_GAP_WAIT, cache_only=cache_only)
    SUSPECT.pop(k, None); HOLD_LOG.pop(k, None); return True


def sell_fill_ok(token, p, px, pct=None, got=None, cache_only=False):
    """Shared fill guard for auto and manual sells. Returns (ok, error_message).
    Blocks unknown/zero liquidity and sells bigger than LIQ_MAX_FRAC of the pool.
    When SUSPECT_PUMP_PCT is a float, also blocks pumps at/above that %; when None, skipped
    (Lagos Life flex — deep-pool moons can fill; thin pools still refused by depth)."""
    sym = p.get("symbol", "?")
    if not px or px <= 0:
        return False, (no_price_msg(token, p.get("chain")) if not cache_only else dead_bag_msg(token, p, q=None))
    if got is None:
        got = float(p.get("qty") or 0) * px * (1 - fee())
    if pct is None and p.get("cost") and p.get("qty"):
        pct = (float(p["qty"]) * px * (1 - fee()) - float(p["cost"])) / float(p["cost"]) * 100
    liq = _liq_usd(token, p.get("chain"), cache_only=cache_only)
    if liq is None or liq <= 0:
        return False, dead_bag_msg(token, p, q=(px, p.get("symbol"), p.get("chain")))
    if got > liq * LIQ_MAX_FRAC:
        return False, (f"Can't fill that sell for ${sym}: it would be {money(got)} against ~{money(liq)} of pool "
                       f"liquidity. Practice blocks fills over {LIQ_MAX_FRAC:.0%} of the pool so thin prints "
                       f"don't mint fake leaderboard wins.")
    if pct is not None and pct >= CROSS_CHECK_PCT and not _px_agrees(token, p.get("chain"), px, cache_only=cache_only):
        return False, (f"Can't fill that sell for ${sym} yet: the price is about {pct:+.0f}% vs your entry, but other pools "
                       f"don't show that price. Practice holds it so a bad price can't mint a fake win. Try again in a bit.")
    if SUSPECT_PUMP_PCT is not None and pct is not None and pct >= SUSPECT_PUMP_PCT:
        return False, (f"Can't fill that sell for ${sym}: it's about {pct:+.0f}% vs your entry. "
                       f"Practice blocks auto and manual sells at +{SUSPECT_PUMP_PCT:g}% or more so "
                       f"spike prices can't mint fake wins. Wait for a saner price, or ask Netrovert.")
    return True, None


def buy_fill_ok(token, usd, chain=None, px=None, sym="?", cache_only=False):
    """Shared buy guard for /buy confirm, snipe, paste-buy, and copy buys. Returns (ok, error_message).
    Blocks unknown/zero pool depth (same class as is_tradable_pool / sell_fill_ok) and buys bigger than
    LIQ_MAX_FRAC of best-pool liquidity. Prefer refuse with max shown over silent clamp."""
    sym = (sym or "?").lstrip("$")
    if px is not None and (not px or px <= 0):
        return False, (f"${sym} has no live price right now, so you can't fake-buy it yet. "
                       f"Try again when a price and pool come back.")
    if not is_tradable_pool(token, chain, px, cache_only=cache_only):
        # GT-only price with Dex liq None/0 lands here — same voice as dead_bag_msg.
        return False, (f"${sym} looks early — still bonding or no Dex pool depth yet, "
                       f"so you can't fake-buy it. Wait until Dex lists a real pool, then try again.")
    liq = _liq_usd(token, chain, cache_only=cache_only)
    max_usd = float(liq) * LIQ_MAX_FRAC
    if float(usd) > max_usd + 1e-9:
        return False, (f"Can't fake-buy {money(usd)} of ${sym}: that's more than {LIQ_MAX_FRAC:.0%} of the "
                       f"~{money(liq)} pool. Max practice buy here is {money(max_usd)}. "
                       f"Try a smaller amount.")
    return True, None


def tpsl_words(u, p):
    w = []
    if p.get("tp"): w.append(f"sells at +{p['tp']:g}%")
    sl = eff_sl(u, p)
    if sl: w.append(f"stops at -{sl:g}%")
    return (" · " + ", ".join(w)) if w else ""


def tpsl_btn(token): return ("🎯 Set TP/SL", f"tq:{token}")


_Q_FETCH = object()  # sentinel: caller omitted q → fetch; q=None means known-no-price

def dead_bag_msg(token, p, q=_Q_FETCH):
    """Plain note when a bag can't be sold yet (sell/TP/SL blocked; still listed in portfolio).
    Same message family as portfolio dead lines and /sell refusals for zero/unknown pool depth.
    Distinguishes feed-busy (cache never probed) from a confirmed no-price miss."""
    sym = (p.get("symbol") or "?").lstrip("$")
    if q is _Q_FETCH:
        q = price(token, p.get("chain"))
    if not q or not q[0]:
        if _pairs_cached(token) is None:
            return (f"${sym}'s price feed looks busy right now, so you can't sell it or set TP/SL yet. "
                    f"Tap Refresh on your portfolio and try again in a moment.")
        return (f"${sym} has no live price right now, so you can't sell it or set TP/SL yet. "
                f"It stays in your bag and unlocks when a price and pool come back.")
    return (f"${sym} still shows a price, but there's no pool depth to sell into right now "
            f"(depth can disappear after you buy). You can't sell or set TP/SL yet. "
            f"It stays in your bag until a pool has depth again.")


def sell_picker(cid, token):
    """Portfolio Sell button -> 25/50/all chooser, or a plain dead-bag note."""
    u = get(cid); p = (u or {}).get("positions", {}).get(token)
    if not p: return "You don't hold that one any more. /portfolio shows what you have.", None, [("📊 Portfolio", "m:port")]
    if not is_tradable_pool(token, p.get("chain")):
        return dead_bag_msg(token, p), None, [("📊 Portfolio", "m:port")]
    return f"💸 How much {pos_tag(token, p)} do you want to sell?", None, [sell_btns(token)]


def tpsl_menu(cid, token):
    """Text + rows for the TP/SL chooser of one position."""
    u = get(cid); p = (u or {}).get("positions", {}).get(token)
    if not p: return "You don't hold that one any more. /portfolio shows what you have.", None, None
    if not is_tradable_pool(token, p.get("chain")):
        return dead_bag_msg(token, p), None, None
    cur = tpsl_words(u, p).lstrip(" ·") or "none set"
    txt = (f"🎯 Auto-sell {pos_tag(token, p)}\nTake-profit sells it all when you're up that much. Stop-loss sells it all when you're down that much.\n"
           f"Now: {cur}. Checked about every minute.")
    rows = [[(f"🎯 TP +{v}%", f"tp:t{v}:{token}") for v in TP_CHOICES], [(f"🛑 SL -{v}%", f"tp:s{v}:{token}") for v in SL_CHOICES],
            [("✖️ Clear TP/SL", f"tp:c:{token}")]]
    return txt, None, rows


def _set(cid, token, kind, val):
    """kind 'tp'/'sl'/'both'; val None clears. Returns message."""
    with LOCK:
        u = get(cid)
        if not u: return "🎮 Send /practice first to get your fake $1,000."
        tok = find_pos(u, token)
        if not tok: return "You don't hold that one. /portfolio shows what you have."
        if isinstance(tok, str) and tok.startswith("AMBIG:"): return ambiguous_sell_msg(u, tok[6:])
        p = u["positions"][tok]
        for k in (("tp", "sl") if kind == "both" else (kind,)):
            if val is None: p.pop(k, None)
            else: p[k] = val
        put(u)
    sym = p["symbol"]
    if kind == "both": return f"✖️ Take-profit and stop-loss cleared for ${sym}." + (f" Your /stoploss default of -{u['stoploss_pct']:g}% still applies." if u.get("stoploss_pct") else "")
    if val is None: return f"✖️ {'Take-profit' if kind == 'tp' else 'Stop-loss'} cleared for ${sym}."
    if kind == "tp": return f"🎯 Done. If ${sym} goes up {val:g}% from what you paid, I'll sell it all for you."
    return f"🛑 Done. If ${sym} drops {val:g}% from what you paid, I'll sell it all for you."


def tpsl_tap(cid, data):
    """Callback tp:t50:<tok> / tp:s30:<tok> / tp:c:<tok>."""
    _, k, tok = data.split(":", 2)
    if k == "c": return _set(cid, tok, "both", None)
    try: v = float(k[1:])
    except ValueError: return "😕 That button didn't work. Try /tp or /sl."
    u = get(cid); p = (u or {}).get("positions", {}).get(tok)
    if p and not is_tradable_pool(tok, p.get("chain")): return dead_bag_msg(tok, p)
    return _set(cid, tok, "tp" if k[0] == "t" else "sl", v)


def tpsl_cmd(cid, args, kind):
    name, ex = ("tp", "100") if kind == "tp" else ("sl", "30")
    what = "take-profit (sell when up X%)" if kind == "tp" else "stop-loss (sell when down X%)"
    if len(args) < 2: return f"How to set a {what}: /{name} <token or symbol> <percent>\nExample: /{name} BONK {ex}\nTo remove it: /{name} BONK off"
    if args[1].lower() == "off": return _set(cid, args[0], kind, None)
    try: v = float(args[1].strip("%+-")); assert (1 <= v <= 10000) if kind == "tp" else (1 <= v <= 99)
    except Exception: return f"Pick a number {'from 1 to 10000' if kind == 'tp' else 'from 1 to 99'}, like /{name} {args[0]} {ex}."
    u = get(cid)
    if not u: return "🎮 Send /practice first to get your fake $1,000."
    tok = find_pos(u, args[0])
    if not tok: return "You don't hold that one. /portfolio shows what you have."
    if isinstance(tok, str) and tok.startswith("AMBIG:"): return ambiguous_sell_msg(u, tok[6:])
    p = u["positions"][tok]
    if not is_tradable_pool(tok, p.get("chain")): return dead_bag_msg(tok, p)
    return _set(cid, args[0], kind, v)


def check_tpsl(sleep=time.sleep):
    """Background pass: sell any position whose TP or SL (own, or the /stoploss default) is hit.
    Returns [(chat_id, message)]. Prices are fetched outside LOCK in small batches; the sell re-checks under LOCK.
    Big SL gaps (far past −sl but above −90%) mark a short same-pool second-read; this pass sleeps ~SL_GAP_WAIT
    once and re-checks those tokens so the wait is ~18s, not the full ~60s poll. ≤ −90% keeps the long wait."""
    cand = []
    for f in os.listdir(DIR):
        if not re.fullmatch(r"\d+\.json", f): continue
        try: u = gate.load(os.path.join(DIR, f), None)
        except Exception: continue
        if not u: continue
        for t, p in (u.get("positions") or {}).items():
            if p.get("tp") or eff_sl(u, p): cand.append((u["chat_id"], t, p.get("chain")))
    if not cand: return []
    pairs = list(dict.fromkeys((t, ch) for _, t, ch in cand))
    for i in range(0, len(pairs), 20):
        warm(pairs[i:i + 20], dex_only=True)  # Nov 20 2026: sells need Dex depth, so no Birdeye on no-Dex bags
        if i + 20 < len(pairs): sleep(1)
    px = {}
    for k in pairs:
        try: px[k] = price(*k, dex_only=True)
        except Exception: px[k] = None

    def _try(cid, t, ch, q):
        """Attempt one TP/SL sell under LOCK. Returns ('sold', out_tuple) | ('slgap', None) | (None, None)."""
        with LOCK:
            u = get(cid); p = (u or {}).get("positions", {}).get(t)
            if not p or not p.get("qty") or not p.get("cost"): return None, None
            pct = (p["qty"] * q[0] * (1 - fee()) - p["cost"]) / p["cost"] * 100
            if isinstance(p.get("auto"), dict): return _ab_step(cid, u, t, p, q, pct)  # Nov 28 2026 owner auto_buy
            tp, sl = p.get("tp"), eff_sl(u, p)
            via = "take-profit" if tp and pct >= tp else "stop-loss" if sl and pct <= -sl else None
            if not via: return None, None
            if not is_tradable_pool(t, p.get("chain"), q[0], cache_only=True):
                got = float(p.get("qty") or 0) * q[0] * (1 - fee())
                _tpsl_hold(cid, t, "liq_zero", f"tpsl: held thin liquidity for ${p.get('symbol', '?')} (sell ${got:,.0f} vs unknown/zero pool)")
                return None, None
            # Pass sl only on stop-loss so TP path never enters the SL-gap second-read.
            # cache_only: warm() already filled PAIRS; never Dex-wait under practice.LOCK (blocks all buys).
            ok = price_ok(cid, t, p, q[0], pct, cache_only=True, sl=(sl if via == "stop-loss" else None))
            if not ok:
                # Fresh slgap mark → caller may short-wait and retry this token once.
                prev = SUSPECT.get((cid, t))
                if via == "stop-loss" and prev and (prev[2] if len(prev) > 2 else None) == "slgap":
                    return "slgap", None
                return None, None
            sym = p["symbol"]; got, pl = _sell(u, t, 100, q[0], via); put(u)
        r = u["history"][-1].get("pct", pct)
        body = (f"🎯 Take-profit hit: sold ${sym} at {r:+.0f}% ({'+' if pl >= 0 else '-'}${abs(pl):,.2f} fake)." if via == "take-profit"
                else _sl_alert_msg(sym, r, pl, sl))
        return "sold", (cid, body + f"\n💵 Fake cash: {money(u['cash'])}", len(u["history"]) - 1)

    out, short_pending = [], []
    for cid, t, ch in cand:
        q = px.get((t, ch))
        if not q: continue
        kind, row = _try(cid, t, ch, q)
        if kind == "sold": out.append(row)
        elif kind == "slgap": short_pending.append((cid, t, ch))

    if short_pending:
        sleep(SL_GAP_WAIT)
        retry_pairs = list(dict.fromkeys((t, ch) for _, t, ch in short_pending))
        for k in retry_pairs:
            try: px[k] = price(*k, dex_only=True)
            except Exception: px[k] = None
        for cid, t, ch in short_pending:
            q = px.get((t, ch))
            if not q: continue
            kind, row = _try(cid, t, ch, q)
            if kind == "sold": out.append(row)
    return out



# ---- Competition deadline + immutable final leaderboard snapshot ----
SNAPSHOT_PATH = os.path.join(gate.HERE, "practice", "competition_final_20261026_1000wat.json")
_SNAPSHOT_CACHE = None  # in-memory cache of the frozen board


def comp_end():
    """Deadline as epoch seconds from config competition_end_utc (ISO UTC, e.g. 2026-10-26T09:00:00Z), else None."""
    v = gate.cfg().get("competition_end_utc")
    if not v: return None
    try: return datetime.fromisoformat(str(v).replace("Z", "+00:00")).timestamp()
    except Exception: return None


def _trade_ts(x):
    """Epoch for a history row. Prefer numeric ts (written at sell); else parse t (WAT minute string, same clock as now())."""
    if x.get("ts") is not None:
        try: return float(x["ts"])
        except Exception: pass
    return _ts_from(x.get("t") or "")


def _replay_at_cutoff(u, cutoff):
    """Walk history stamped <= cutoff. BUY: cash -= usd; SELL: cash += proceeds.
    Unsold open bags at cutoff count as $0 toward score (same rule as finalscore).
    Returns dict: start_cash, cash_at_cutoff, realized_pnl, open_positions_at_cutoff, n_hist, n_buys, tokens, ambiguous_ts."""
    start = float(u.get("start") or 1000)
    cash = start
    open_cost = {}  # token -> remaining cost basis of unsold buys
    tokens = set()
    n_hist = n_buys = ambiguous = 0
    for x in u.get("history") or []:
        ts = _trade_ts(x)
        if ts is None:
            ambiguous += 1
            continue
        if ts > cutoff:
            continue
        n_hist += 1
        side = x.get("side")
        usd = float(x.get("usd") or 0)
        tok = x.get("token")
        if tok: tokens.add(tok)
        if side == "BUY":
            n_buys += 1
            cash -= usd
            if tok: open_cost[tok] = open_cost.get(tok, 0.0) + usd
        elif side == "SELL":
            cash += usd
            if tok:
                # sold cost ≈ proceeds - pl when pl present (bot writes both)
                pl = x.get("pl")
                cost = (usd - float(pl)) if pl is not None else open_cost.get(tok, 0.0)
                left = open_cost.get(tok, 0.0) - cost
                if left <= 1e-6: open_cost.pop(tok, None)
                else: open_cost[tok] = left
    n_tok = len(tokens)
    traded = f"{n_tok} token{'' if n_tok == 1 else 's'}" + (f" ({n_buys} buy{'' if n_buys == 1 else 's'})" if n_buys != n_tok else "")
    return {
        "start_cash": start,
        "cash_at_cutoff": round(cash, 2),
        "realized_pnl": round(cash - start, 2),
        "open_positions_at_cutoff": sum(1 for c in open_cost.values() if c > 1e-6),
        "n_hist": n_hist,
        "traded_words": traded,
        "ambiguous_ts": ambiguous,
    }


def build_competition_snapshot(path=None, cutoff=None):
    """Deterministic rebuild from every user's history; write immutable JSON. Never mutates user files."""
    path = path or SNAPSHOT_PATH
    if cutoff is None:
        cutoff = comp_end()
    if cutoff is None:
        cutoff = datetime.fromisoformat("2026-10-26T09:00:00+00:00").timestamp()
    ranking = []
    ambiguous_users = []
    for f in sorted(os.listdir(DIR)):
        if not re.fullmatch(r"\d+\.json", f): continue
        u = gate.load(os.path.join(DIR, f), None)
        if not u: continue
        r = _replay_at_cutoff(u, cutoff)
        if r["n_hist"] == 0: continue  # no competition-window trades
        if r["ambiguous_ts"]:
            ambiguous_users.append({"chat_id": u.get("chat_id"), "name": u.get("name"), "n": r["ambiguous_ts"]})
        ranking.append({
            "chat_id": u.get("chat_id"),
            "name": u.get("name") or "anon",
            "realized_pnl": r["realized_pnl"],
            "start_cash": r["start_cash"],
            "cash_at_cutoff": r["cash_at_cutoff"],
            "open_positions_at_cutoff": r["open_positions_at_cutoff"],
            "traded_words": r["traded_words"],
        })
    ranking.sort(key=lambda x: (x["realized_pnl"] / x["start_cash"] if x["start_cash"] else 0, x["name"]), reverse=True)
    for i, row in enumerate(ranking, 1):
        row["rank"] = i
    snap = {
        "generated_at": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "cutoff_utc": datetime.fromtimestamp(cutoff, timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "cutoff_label": datetime.fromtimestamp(cutoff, gate.LAGOS).strftime("%d %b %Y %H:%M WAT"),
        "algorithm": "Replay history with ts<=cutoff (prefer numeric ts, else parse t WAT minute). BUY cash-=usd; SELL cash+=proceeds. Open bags at cutoff = $0 toward score. Post-cutoff trades ignored.",
        "player_count": len(ranking),
        "ambiguous_ts_users": ambiguous_users,
        "ranking": ranking,
    }
    os.makedirs(os.path.dirname(path), exist_ok=True)
    gate.atomic_dump(snap, path, indent=2)
    global _SNAPSHOT_CACHE
    _SNAPSHOT_CACHE = snap
    return snap


def competition_snapshot():
    """Load frozen board from disk (cached). Returns None only if the file is missing."""
    global _SNAPSHOT_CACHE
    if _SNAPSHOT_CACHE is not None:
        return _SNAPSHOT_CACHE
    if not os.path.exists(SNAPSHOT_PATH):
        return None
    snap = gate.load(SNAPSHOT_PATH, None)
    if snap:
        _SNAPSHOT_CACHE = snap
    return snap


def final_standings(top=20):
    """Frozen final standings from snapshot when present; else live cash with unsold=$0."""
    snap = competition_snapshot()
    if snap:
        rows = snap.get("ranking") or []
        if not rows: return "🏁 No players yet."
        label = snap.get("cutoff_label") or ""
        head = "🏁 Final standings (unsold = $0)" + (f" · {label}" if label else "")
        lines = []
        for r in rows[:top]:
            pct = (r["realized_pnl"] / r["start_cash"] * 100) if r.get("start_cash") else 0
            o = r.get("open_positions_at_cutoff") or 0
            # show open count note only, not live $ (bags were $0 for score)
            extra = f" · {o} unsold" if o else ""
            lines.append(f"{r['rank']}. {r.get('name') or 'anon'}: {pct:+.1f}%{extra}")
        return head + "\n" + "\n".join(lines) + "\n\n🏁 Competition ended · final standings\nPractice still open for fun (unranked)."
    rows = []
    for f in os.listdir(DIR):
        if not re.fullmatch(r"\d+\.json", f): continue
        u = gate.load(os.path.join(DIR, f), None)
        if not u or len(u["history"]) + len(u["positions"]) == 0: continue
        rows.append(((u["cash"] - u["start"]) / u["start"] * 100, u.get("name") or "anon", sum(p["cost"] for p in u["positions"].values())))
    if not rows: return "🏁 No players yet."
    rows.sort(key=lambda r: (r[0], r[1]), reverse=True); e = comp_end()
    head = "🏁 Final standings (unsold = $0)" + (f" · deadline {datetime.fromtimestamp(e, gate.LAGOS).strftime('%d %b %H:%M WAT')}" if e else " · no deadline set")
    return head + "\n" + "\n".join(f"{i}. {n}: {r:+.1f}%" + (f" · {money(o)} unsold" if o else "") for i, (r, n, o) in enumerate(rows[:top], 1))


def reminder_ids():

    """Players who have traded (history or open positions)."""
    out = []
    for f in os.listdir(DIR):
        if not re.fullmatch(r"\d+\.json", f): continue
        u = gate.load(os.path.join(DIR, f), None)
        if u and (u.get("history") or u.get("positions")): out.append(u["chat_id"])
    return out


REMIND_PATH = os.path.join(gate.HERE, "competition_reminders.json")
def _hrs(h): return f"{h:g} hour" + ("" if h == 1 else "s")
def due_reminders(t=None):
    """Returns (chat_ids, text) at most once per (deadline, hours). Off unless competition_reminders_enabled is true."""
    c = gate.cfg(); e = comp_end(); t = t or time.time()
    if not c.get("competition_reminders_enabled") or not e or t >= e: return [], None
    left = (e - t) / 3600; hs = sorted(float(h) for h in c.get("competition_reminder_hours", [6, 1]))
    st = gate.load(REMIND_PATH, {}); sent = st.setdefault(str(int(e)), [])
    due = [h for h in hs if left <= h and h not in sent]
    if not due: return [], None
    sent += due; gate.atomic_dump(st, REMIND_PATH)  # mark first, so a crash can't double-send; skipped late ones never send
    h = min(due); ids = reminder_ids()
    return ids, f"⏳ The competition ends in {_hrs(h)}. Anything you haven't sold by then counts as $0, so sell your open positions before time's up."

# ---- Auto fake-buy (practice only; off by default; never real Swap / keys) ----
AF_DEFAULT = {"on": False, "launches": True, "call2x": True, "mc_max": 500000.0}


def autofake_of(u):
    """Safe defaults when autofake missing. Never auto-enables."""
    d = dict(AF_DEFAULT)
    af = (u or {}).get("autofake")
    if isinstance(af, dict):
        d["on"] = bool(af.get("on", False))
        d["launches"] = bool(af.get("launches", True))
        d["call2x"] = bool(af.get("call2x", True))
        try:
            mc = float(af.get("mc_max", AF_DEFAULT["mc_max"]))
            d["mc_max"] = mc if mc > 0 else AF_DEFAULT["mc_max"]
        except (TypeError, ValueError):
            d["mc_max"] = AF_DEFAULT["mc_max"]
    return d


def autofake_set(cid, **kwargs):
    """Update autofake flags for a practice user. Returns (settings_dict, err) or (None, err)."""
    with LOCK:
        u = get(cid)
        if not u:
            return None, "🎮 Send /practice first to get your fake $1,000."
        af = autofake_of(u)
        for k, v in kwargs.items():
            if k in ("on", "launches", "call2x"):
                af[k] = bool(v)
            elif k == "mc_max":
                try:
                    af["mc_max"] = float(v)
                except (TypeError, ValueError):
                    pass
        u["autofake"] = af
        put(u)
        return af, None


def autofake_cmd(cid, args):
    """Optional /autofake [on|off|launches|call2x] mirroring the Menu screen."""
    u = get(cid)
    if not u:
        return "🎮 Send /practice first to get your fake $1,000."
    af = autofake_of(u)
    if not args:
        return (f"⚡ Auto fake-buy is {'on' if af['on'] else 'off'}.\n"
                f"New launches: {'on' if af['launches'] else 'off'} · Call 2×: {'on' if af['call2x'] else 'off'}.\n"
                f"Fake money only. Wallet copy is still /copy.\n"
                f"/autofake on or off · or open Menu → Practice trade → Auto fake-buy.")
    a = (args[0] or "").lower()
    if a in ("on", "off"):
        af, err = autofake_set(cid, on=(a == "on"))
        if err:
            return err
        return f"⚡ Auto fake-buy {'on' if af['on'] else 'off'}. Fake money only."
    if a in ("launches", "launch"):
        af, err = autofake_set(cid, launches=not autofake_of(get(cid))["launches"])
        if err:
            return err
        return f"⚡ New launches auto fake-buy {'on' if af['launches'] else 'off'}."
    if a in ("call2x", "2x", "calls"):
        af, err = autofake_set(cid, call2x=not autofake_of(get(cid))["call2x"])
        if err:
            return err
        return f"⚡ Call 2× auto fake-buy {'on' if af['call2x'] else 'off'}."
    return "Usage: /autofake on|off|launches|call2x"


def _autofake_done(u, token):
    done = set(u.get("autofaked") or [])
    return token in done or token in (u.get("positions") or {})


def _autofake_mark(u, token):
    done = list(u.get("autofaked") or [])
    if token not in done:
        done.append(token)
    u["autofaked"] = done[-500:]


def autofake_try(cid, token, chain, reason, *, mc=None, send=None, dry=False):
    """One autofake buy for one practice user. reason: launch | call2x.
    Always runs buy_fill_ok. Returns receipt text, or None if skipped.
    dry=True: decide + check guards but do not put() / send."""
    reason = "launch" if reason == "launch" else "call2x"
    u0 = get(cid)
    if not u0:
        return None
    af = autofake_of(u0)
    if not af["on"]:
        return None
    if reason == "launch" and not af["launches"]:
        return None
    if reason == "call2x" and not af["call2x"]:
        return None
    if reason == "call2x":
        if mc is None or not (mc > 0) or float(mc) > float(af["mc_max"]) + 1e-9:
            return None
    if _autofake_done(u0, token):
        return None
    usd = default_buy(u0)
    if usd > float(u0.get("cash") or 0) + 1e-9:
        return None
    try:
        warm([(token, chain)])
    except Exception:
        pass
    q = price_quote(token, chain, prefer="birdeye", chat=cid)
    if not q:
        return None
    ok, err = buy_fill_ok(token, usd, q[2], q[0], q[1])
    if not ok:
        return None  # guard refusal: skip fill silently (no spam)
    via = "autofake:launch" if reason == "launch" else "autofake:call2x"
    af_tags = {"alert_type": "launches" if reason == "launch" else "call_pumps", "alert_ts": time.time(),
               "verdict": "BUY" if reason == "launch" else _call_verdict(q[2], token)}  # launch autofake only fires on BUY launches
    with LOCK:
        u = get(cid)
        if not u or not autofake_of(u)["on"] or _autofake_done(u, token):
            return None
        if usd > float(u.get("cash") or 0) + 1e-9:
            return None
        ok, err = buy_fill_ok(token, usd, q[2], q[0], q[1], cache_only=True)
        if not ok:
            return None
        pos, err = _buy(u, token, usd, q[0], q[1], q[2], via, tags=af_tags)
        if err:
            return None
        _autofake_mark(u, token)
        if not dry:
            put(u)
        cash = u["cash"]
        sym = q[1]
    tag = "(new launch)" if reason == "launch" else "(2× call · MC under $500k)"
    msg = with_credit(f"⚡ Auto fake-bought {money(usd)} of ${sym} {tag}.\n💵 Fake cash left: {money(cash)}", q[3] if q and len(q) > 3 else None)
    if not dry and send:
        try:
            send(cid, msg, None, None)
        except Exception:
            pass
    return msg


def autofake_eligible(source):
    """Yield chat_ids of practice users with autofake on + source flag.
    source: launches | call2x. Never yields non-practice chats."""
    for f in os.listdir(DIR):
        if not re.fullmatch(r"\d+\.json", f):
            continue
        u = gate.load(os.path.join(DIR, f), None)
        if not u:
            continue
        af = autofake_of(u)
        if not af["on"]:
            continue
        if source == "launches" and not af["launches"]:
            continue
        if source == "call2x" and not af["call2x"]:
            continue
        yield int(u["chat_id"])


def autofake_fanout_launch(token, chain, symbol=None, send=None, dry=False):
    """After a BUY launch is alertable: fake-buy for autofake users with launches on."""
    n = 0
    msgs = {}
    for cid in list(autofake_eligible("launches")):
        try:
            r = autofake_try(cid, token, chain, "launch", send=send, dry=dry)
            if r:
                n += 1
                msgs[cid] = r
        except Exception:
            pass
    return n, msgs


def autofake_fanout_call2x(token, chain, mc, symbol=None, send=None, dry=False):
    """First 2× call pump: fake-buy when Dex MC <= user mc_max (default $500k)."""
    n = 0
    msgs = {}
    if mc is None:
        return n, msgs
    for cid in list(autofake_eligible("call2x")):
        try:
            r = autofake_try(cid, token, chain, "call2x", mc=mc, send=send, dry=dry)
            if r:
                n += 1
                msgs[cid] = r
        except Exception:
            pass
    return n, msgs


# ---- Owner-only auto-buy on BUY verdicts (practice only; Nov 28 2026 3-day test) ----
# Config: config.json "auto_buy" (re-read every call). Active only when on, chat_id == owner, and before expires_ts.
# Buys go through buy_fill_ok + _buy; exits go through check_tpsl -> _ab_step -> is_tradable_pool + price_ok + _sell.
AB_LOG = os.path.join(gate.HERE, "data", "auto_buy_log.jsonl")
AB_LOCK = threading.Lock()
AUTO_NOTICES = []  # [(chat_id, text)]; bot._tpsl_loop drains and sends
AB_SRC = {"launch": ("launches", "new launch"), "dex_paid": ("dex_paid", "Dex paid")}
AB_FOOT = "\n\n<i>🎮 Practice mode · fake money only</i>"


def _ab_cfg():
    c = gate.cfg().get("auto_buy")
    return c if isinstance(c, dict) else {}


def ab_active(c=None):
    c = _ab_cfg() if c is None else c
    try:
        own = gate.cfg().get("owner_chat_id")
        return (bool(c.get("on")) and own is not None and int(c.get("chat_id")) == int(own)
                and time.time() < float(c.get("expires_ts") or 0))
    except Exception:
        return False


def is_auto(why): return str(why or "").startswith("auto_buy")
def _ab_open(u): return sum(1 for x in ((u or {}).get("positions") or {}).values() if x.get("auto"))
def _ab_done(u, token): return token in set(u.get("auto_bought") or []) or token in (u.get("positions") or {})


def ab_log(ev, **kw):
    """Append one event to data/auto_buy_log.jsonl. Never raises."""
    try:
        rec = {"ts": round(time.time(), 3), "ev": ev}; rec.update(kw)
        line = json.dumps(rec, separators=(",", ":"), default=str) + "\n"
        with AB_LOCK:
            os.makedirs(os.path.dirname(AB_LOG), exist_ok=True)
            with open(AB_LOG, "a") as fh: fh.write(line)
    except Exception:
        pass


def _dur(sec):
    m = int(max(0, sec) // 60)
    if m < 60: return f"{m}m"
    h, m = divmod(m, 60)
    if h < 24: return f"{h}h {m}m"
    d, h = divmod(h, 24); return f"{d}d {h}h"


def autobuy_try(token, chain, source, send=None, dry=False):
    """Owner-only practice auto-buy on a BUY verdict. source: launch | dex_paid.
    Always runs buy_fill_ok (outside and inside LOCK). Returns the notice, or None if skipped. Never raises."""
    try:
        c = _ab_cfg()
        if source not in AB_SRC or not ab_active(c) or source not in (c.get("sources") or list(AB_SRC)):
            return None
        cid = int(c["chat_id"]); usd = float(c.get("usd") or 25); max_open = int(c.get("max_open") or 60)
        u0 = get(cid)
        if not u0 or _ab_done(u0, token): return None
        if usd > float(u0.get("cash") or 0) + 1e-9:
            ab_log("skip", token=token, chain=chain, source=source, why="cash"); return None
        if _ab_open(u0) >= max_open:
            ab_log("skip", token=token, chain=chain, source=source, why="max_open"); return None
        try: warm([(token, chain)])
        except Exception: pass
        q = price_quote(token, chain, prefer="birdeye", chat=cid)
        if not q:
            ab_log("skip", token=token, chain=chain, source=source, why="no_price"); return None
        ok, err = buy_fill_ok(token, usd, q[2], q[0], q[1])
        if not ok:
            ab_log("skip", token=token, chain=chain, source=source, symbol=q[1], why="guard", err=err); return None
        at, label = AB_SRC[source]
        with LOCK:
            u = get(cid)
            if not u or not ab_active() or _ab_done(u, token): return None
            if usd > float(u.get("cash") or 0) + 1e-9 or _ab_open(u) >= max_open: return None
            ok, err = buy_fill_ok(token, usd, q[2], q[0], q[1], cache_only=True)
            if not ok:
                ab_log("skip", token=token, chain=chain, source=source, symbol=q[1], why="guard", err=err); return None
            p, err = _buy(u, token, usd, q[0], q[1], q[2], f"auto_buy:{source}",
                          tags={"alert_type": at, "alert_ts": time.time(), "verdict": "BUY"})
            if err:
                ab_log("skip", token=token, chain=chain, source=source, symbol=q[1], why="buy_err", err=err); return None
            tp2, tp3 = float(c.get("tp2_pct", 100)), float(c.get("tp3_pct", 200))
            p["tp"] = tp2; p["sl"] = None  # no stop-loss (owner choice); sl None also pauses any /stoploss default
            p["auto"] = {"stage": 2, "entry_ts": p.get("ts") or time.time(), "source": source, "peak": 0.0,
                         "tp2": tp2, "tp3": tp3, "fast_min": float(c.get("fast_min", 15)),
                         "floor0": float(c.get("floor_pct", 80)), "up_at": float(c.get("floor_up_at_pct", 150)),
                         "up": float(c.get("floor_up_pct", 120))}
            done = list(u.get("auto_bought") or []); done.append(token); u["auto_bought"] = done[-1000:]
            if not dry: put(u)
            cash = u["cash"]; sym = p.get("symbol") or q[1]; emc = p.get("entry_mc"); fast = p["auto"]["fast_min"]
        mc_txt = f" at MC {gate.usd_short(emc)}" if emc else ""
        text = (f"🤖 Auto-buy: bought {money(usd)} of ${sym} (BUY verdict, {label}){mc_txt}.\n"
                f"🎯 Plan: sell at 2x. If 2x comes within {fast:g} min, hold for 3x.\n"
                f"💵 Fake cash left: {money(cash)}")
        msg = gate.Html(gate.esc(text) + (birdeye.credit_html(q[3] if len(q) > 3 else None) or "") + AB_FOOT)
        ab_log("buy", token=token, chain=q[2], symbol=sym, source=source, usd=usd, px=q[0], fill_px=q[0] * (1 + fee()),
               entry_mc=emc, cash_after=round(cash, 2), dry=bool(dry))
        if not dry and send:
            try: send(cid, msg, None, None)
            except Exception: pass
        return msg
    except Exception as e:
        try: ab_log("error", token=token, source=source, err=str(e)[:200])
        except Exception: pass
        return None


def _ab_step(cid, u, t, p, q, pct):
    """check_tpsl branch for auto_buy bags (caller holds LOCK). Same tuple shape as _try.
    Stage 2: at +tp2 net, sell (TP2) unless first seen within fast_min of entry, then promote to stage 3 (hold for tp3).
    Stage 3: sell at +tp3 (TP3) or at the floor (+floor0, raised to +up once +up_at is seen). No stop-loss.
    Sells keep is_tradable_pool + price_ok (depth, second reads) exactly like normal TP/SL."""
    ab = p["auto"]; changed = False
    tp2, tp3 = float(ab.get("tp2", 100)), float(ab.get("tp3", 200)); fast = float(ab.get("fast_min", 15))
    fl0, up_at, up = float(ab.get("floor0", 80)), float(ab.get("up_at", 150)), float(ab.get("up", 120))
    if pct > float(ab.get("peak") or 0) + 5: ab["peak"] = round(pct, 1); changed = True
    age = time.time() - float(ab.get("entry_ts") or p.get("ts") or time.time())
    stage = ab.get("stage", 2); via = None; sym = p.get("symbol", "?")
    if stage == 2:
        if pct >= tp2:
            if age <= fast * 60:
                ab["t2_min"] = round(age / 60, 1); changed = True
                if pct >= tp3: via = "auto_buy_tp3"
                else:
                    ab.update(stage=3, floor=fl0, t2_px=q[0]); p["tp"] = tp3; put(u)
                    AUTO_NOTICES.append((cid, f"🚀 ${sym} hit 2x in {max(1, round(age / 60))} min, so I'm holding for 3x.\n"
                                              f"I'll sell at +{tp3:g}%, or if it falls back to +{fl0:g}%."))
                    ab_log("promote", token=t, symbol=sym, pct=round(pct, 1), t2_min=ab["t2_min"], px=q[0])
                    return None, None
            else: via = "auto_buy_tp2"
    else:
        fl = float(ab.get("floor", fl0))
        if pct >= up_at and fl < up: ab["floor"] = fl = up; changed = True; ab_log("floor_up", token=t, symbol=sym, pct=round(pct, 1), floor=up)
        if pct >= tp3: via = "auto_buy_tp3"
        elif pct <= fl: via = "auto_buy_floor"
    if not via:
        if changed: put(u)
        return None, None
    if not is_tradable_pool(t, p.get("chain"), q[0], cache_only=True):
        got = float(p.get("qty") or 0) * q[0] * (1 - fee())
        _tpsl_hold(cid, t, "liq_zero", f"tpsl: held thin liquidity for ${sym} (sell ${got:,.0f} vs unknown/zero pool)")
        if changed: put(u)
        return None, None
    if not price_ok(cid, t, p, q[0], pct, cache_only=True, sl=None):
        if changed: put(u)
        return None, None
    peak, t2 = ab.get("peak"), ab.get("t2_min")
    got, pl = _sell(u, t, 100, q[0], via)
    u["history"][-1].update({"auto_stage": stage, "t2_min": t2, "peak": peak})
    put(u)
    r = u["history"][-1].get("pct", pct); held = _dur(age); pls = f"{'+' if pl >= 0 else '-'}${abs(pl):,.2f} fake"
    if via == "auto_buy_tp2": body = f"🎯 Auto take-profit: sold ${sym} at {r:+.0f}% ({pls}) after {held}."
    elif via == "auto_buy_tp3": body = f"🎯 Auto take-profit 3x: sold ${sym} at {r:+.0f}% ({pls}) after {held}."
    else: body = f"🛑 ${sym} hit 2x, then fell back. Sold at {r:+.0f}% ({pls}) after {held}."
    ab_log("sell", token=t, symbol=sym, via=via, pct=r, pl=round(pl, 2), usd=round(got, 2), held_min=round(age / 60, 1),
           t2_min=t2, peak=peak, stage=stage, px=q[0])
    return "sold", (cid, body + f"\n💵 Fake cash: {money(u['cash'])}", len(u["history"]) - 1)


def autobuy_cmd(args):
    """Owner-only /autobuy on|off|status. on starts a fresh 72h window if none is running."""
    c = gate.cfg(); ab = dict(c.get("auto_buy") or {})
    a = (args[0].lower() if args else "status")
    if a in ("on", "off"):
        ab.setdefault("chat_id", c.get("owner_chat_id")); ab["on"] = (a == "on")
        if a == "on" and time.time() >= float(ab.get("expires_ts") or 0):
            ab["activated_ts"] = round(time.time()); ab["expires_ts"] = round(time.time() + 72 * 3600)
        c["auto_buy"] = ab; gate.save_cfg(c)
    u = get(int(ab.get("chat_id") or c.get("owner_chat_id") or 0)) or {}
    nb = sum(1 for h in (u.get("history") or []) if h.get("side") == "BUY" and is_auto(h.get("via")))
    until = datetime.fromtimestamp(float(ab.get("expires_ts") or 0), gate.LAGOS).strftime("%d %b %H:%M WAT") if ab.get("expires_ts") else "not set"
    state = "on" if ab_active(ab) else "off"
    return (f"🤖 Auto-buy is {state}" + (f" until {until}" if state == "on" else "") + ".\n"
            f"{money(float(ab.get('usd') or 25))} per BUY verdict (launches + Dex paid). Practice money only.\n"
            f"Open auto bags: {_ab_open(u)} · bought so far: {nb}.\n/autobuy on · /autobuy off")
