"""Shared Birdeye Data API client.

Starter Plus: 15 RPS / 10M CU a month. We stay at 5 RPS, cache responses, count CUs,
and hard-stop at 9M CU in the billing period, then fall back to GeckoTerminal / DexScreener.

Auth is the X-API-KEY header from BIRDEYE_API_KEY. Never log the key or the raw header.
BIRDEYE_ENABLED must be truthy or every call is a no-op. config.json birdeye_owner_only
(default True) limits live use to the owner until that flag is flipped.
"""
import json, math, os, threading, time
import requests

BASE = "https://public-api.birdeye.so"
RATE_PER_SEC = 5.0
BURST = 5
PRICE_TTL = 30
STATIC_TTL = 3600
MISS_TTL = 600          # unknown / 404: 10 min, so dead tokens don't burn CUs
BUDGET_CU = 9_000_000
CREDITS_EVERY = 600
USAGE_NAME = "birdeye_usage.json"

# Our chain name -> x-chain header. Elysium is not on Birdeye.
CHAIN = {
    "solana": "solana", "ethereum": "ethereum", "eth": "ethereum",
    "bsc": "bsc", "base": "base", "robinhood": "robinhood",
    "hyperevm": "hyperevm", "avalanche": "avalanche", "avax": "avalanche",
    "arc": "arc", "arbitrum": "arbitrum", "polygon": "polygon",
    "optimism": "optimism", "zksync": "zksync", "mantle": "mantle",
    "sui": "sui", "monad": "monad",
}

_LK = threading.Lock()
_tokens = [float(BURST)]; _last = [time.time()]; _cool_until = [0.0]
_cache = {}
_usage = None
_stop_logged = [False]
_credits_at = [0.0]
_last_log = [0.0]
STATS = {"req": 0, "ok": 0, "r429": 0, "err": 0, "hit": 0, "skip": 0, "cu": 0, "stopped": 0, "wait_s": 0.0}

S = requests.Session()
S.headers.update({"accept": "application/json", "User-Agent": "netro-signal/1.0"})
try:
    import cache as _c
    _raw = _c._orig_request
except Exception:
    _raw = requests.Session.request


def _truthy(v):
    return str(v or "").strip().lower() in ("1", "true", "yes", "on")


def _key():
    return (os.environ.get("BIRDEYE_API_KEY") or "").strip()


def _usage_path():
    try:
        import gate
        return os.path.join(gate.HERE, "data", USAGE_NAME)
    except Exception:
        return os.path.join(os.path.dirname(os.path.abspath(__file__)), "data", USAGE_NAME)


def _load_usage():
    global _usage
    if _usage is not None:
        return _usage
    p = _usage_path()
    try:
        _usage = json.load(open(p))
    except Exception:
        _usage = {"period": _period(), "cu": 0, "api_cu": None, "stopped": False, "updated": 0}
    if _usage.get("period") != _period():
        _usage = {"period": _period(), "cu": 0, "api_cu": None, "stopped": False, "updated": 0}
    STATS["cu"] = int(_usage.get("cu") or 0)
    return _usage


def _period():
    """Billing window starts on the 17th (package started 17 Nov 2026)."""
    t = time.gmtime()
    y, m, d = t.tm_year, t.tm_mon, t.tm_mday
    if d < 17:
        if m == 1:
            y, m = y - 1, 12
        else:
            m -= 1
    return f"{y:04d}-{m:02d}-17"


def _save_usage():
    u = _load_usage()
    u["updated"] = int(time.time())
    p = _usage_path()
    try:
        os.makedirs(os.path.dirname(p), exist_ok=True)
        tmp = p + ".tmp"
        json.dump(u, open(tmp, "w"), indent=0)
        os.replace(tmp, p)
    except Exception:
        pass


def _charge(n):
    if not n:
        return
    with _LK:
        u = _load_usage()
        u["cu"] = int(u.get("cu") or 0) + int(n)
        STATS["cu"] = u["cu"]
        if u["cu"] >= BUDGET_CU:
            u["stopped"] = True
        _save_usage()


def _stopped():
    u = _load_usage()
    if u.get("stopped"):
        return True
    api = u.get("api_cu")
    if api is not None and int(api) >= BUDGET_CU:
        u["stopped"] = True
        _save_usage()
        return True
    return int(u.get("cu") or 0) >= BUDGET_CU


def _note_stop():
    if _stop_logged[0]:
        return
    _stop_logged[0] = True
    print(time.strftime("%Y-%m-%d %H:%M:%S"),
          "birdeye: monthly CU guard hit, falling back to GeckoTerminal/DexScreener",
          flush=True)


def enabled():
    """Process-level switch: env flag + key present + under budget."""
    if not _truthy(os.environ.get("BIRDEYE_ENABLED")):
        return False
    if not _key():
        return False
    if _stopped():
        _note_stop()
        return False
    return True


def owner_only():
    try:
        import gate
        return bool(gate.cfg().get("birdeye_owner_only", True))
    except Exception:
        return True


def allowed(chat=None):
    """Live call gate. Background jobs pass chat=None (denied while owner-only)."""
    if not enabled():
        return False
    if not owner_only():
        return True
    if chat is None:
        return False
    try:
        import gate
        owner = gate.cfg().get("owner_chat_id")
        return owner is not None and str(chat) == str(owner)
    except Exception:
        return False


def xchain(chain):
    if not chain:
        return None
    return CHAIN.get(str(chain).strip().lower())


def _refill(now):
    _tokens[0] = min(BURST, _tokens[0] + (now - _last[0]) * RATE_PER_SEC)
    _last[0] = now


def _acquire(wait=5.0):
    end = time.time() + max(0.0, wait)
    while True:
        with _LK:
            now = time.time()
            _refill(now)
            if now >= _cool_until[0] and _tokens[0] >= 1:
                _tokens[0] -= 1
                return True
            need = max(_cool_until[0] - now, (1 - _tokens[0]) / RATE_PER_SEC, 0.05)
        if time.time() + need > end:
            return False
        time.sleep(need)


def _on_429(retry_after):
    with _LK:
        try:
            ra = float(retry_after or 0)
        except ValueError:
            ra = 0
        _cool_until[0] = max(_cool_until[0], time.time() + max(ra, 2.0))
        _tokens[0] = 0.0


def _ck(method, path, params, body, chain):
    return json.dumps([method, path, chain or "", params or {}, body or {}], default=str, sort_keys=True)


def _maybe_log():
    if time.time() - _last_log[0] < 300:
        return
    _last_log[0] = time.time()
    s = dict(STATS)
    print(time.strftime("%Y-%m-%d %H:%M:%S"),
          "birdeye: req=%d ok=%d 429=%d err=%d cache_hit=%d skipped=%d cu=%d stopped=%d wait_s=%.0f"
          % (s["req"], s["ok"], s["r429"], s["err"], s["hit"], s["skip"], s["cu"], s["stopped"], s["wait_s"]),
          flush=True)


def _cu_for(path, n=1, items=None):
    p = path or ""
    if "multi_price" in p:
        return max(1, math.ceil(3 * (max(int(n), 1) ** 0.8)))
    if "price_volume/single" in p:
        return 7
    if p.rstrip("/").endswith("/defi/price") or p.endswith("/defi/price"):
        return 3
    if "ohlcv" in p:
        if items is None:
            return 25
        if items <= 100:
            return 25
        if items <= 300:
            return 30
        if items <= 1000:
            return 40
        return 100
    if "new_listing" in p:
        return 25
    if "meta-data/single" in p:
        return 3
    if "credits" in p:
        return 1
    return 10


def _headers(chain):
    h = {"X-API-KEY": _key()}
    xc = xchain(chain) if chain else None
    if xc:
        h["x-chain"] = xc
    return h


def _request(method, path, chain=None, params=None, body=None, ttl=PRICE_TTL, wait=5.0, timeout=12, n=1):
    """JSON body or None. Charges CUs on a completed HTTP call (not cache hits)."""
    if not enabled():
        return None
    if chain and not xchain(chain):
        return None
    k = _ck(method, path, params, body, xchain(chain) or chain)
    if ttl:
        with _LK:
            e = _cache.get(k)
            if e and e[0] > time.time():
                STATS["hit"] += 1
                return e[1]
    t0 = time.time()
    if not _acquire(wait):
        with _LK:
            STATS["skip"] += 1
        _maybe_log()
        return None
    with _LK:
        STATS["wait_s"] += time.time() - t0
        STATS["req"] += 1
    url = path if str(path).startswith("http") else BASE + path
    try:
        if method == "POST":
            r = _raw(S, "POST", url, params=params, json=body, headers=_headers(chain), timeout=timeout)
        else:
            r = _raw(S, "GET", url, params=params, headers=_headers(chain), timeout=timeout)
    except Exception:
        with _LK:
            STATS["err"] += 1
        _maybe_log()
        return None
    if r.status_code == 429:
        with _LK:
            STATS["r429"] += 1
            STATS["stopped"] += 0
        _on_429(r.headers.get("Retry-After"))
        _charge(_cu_for(path, n=n))
        _maybe_log()
        return None
    data = None
    try:
        data = r.json()
    except Exception:
        data = None
    items = None
    try:
        if isinstance(data, dict):
            block = data.get("data")
            if isinstance(block, dict) and isinstance(block.get("items"), list):
                items = len(block["items"])
    except Exception:
        items = None
    _charge(_cu_for(path, n=n, items=items))
    if r.status_code != 200 or not isinstance(data, dict):
        with _LK:
            STATS["err"] += 1
        if r.status_code in (400, 404) and ttl:
            with _LK:
                _cache[k] = (time.time() + min(ttl, MISS_TTL), None)
        _maybe_log()
        return None
    if data.get("success") is False:
        with _LK:
            STATS["err"] += 1
        _maybe_log()
        return None
    with _LK:
        STATS["ok"] += 1
        if ttl:
            if len(_cache) > 4000:
                for old in sorted(_cache, key=lambda x: _cache[x][0])[:400]:
                    _cache.pop(old, None)
            _cache[k] = (time.time() + ttl, data)
    _maybe_log()
    return data


def _num(v):
    try:
        x = float(v)
        return x if x > 0 else None
    except (TypeError, ValueError):
        return None


def price(chain, address, wait=5.0):
    """Latest USD price for one token, or None."""
    if not address or not xchain(chain):
        return None
    j = _request("GET", "/defi/price", chain=chain, params={"address": address}, ttl=PRICE_TTL, wait=wait)
    if not j:
        return None
    data = j.get("data") or {}
    return _num(data.get("value") or data.get("price") or data.get("priceUsd"))


def meta_symbol(chain, address, wait=5.0):
    j = _request("GET", "/defi/v3/token/meta-data/single", chain=chain,
                 params={"address": address}, ttl=STATIC_TTL, wait=wait)
    if not j:
        return None
    data = j.get("data") or {}
    return (data.get("symbol") or data.get("name") or "").lstrip("$") or None


def multi_price(chain, addresses, wait=5.0):
    """{address_lower: usd_price} for up to 100 tokens on one chain."""
    addrs = []
    seen = set()
    for a in addresses or []:
        if not a:
            continue
        k = a.lower() if str(a).startswith("0x") else a
        if k in seen:
            continue
        seen.add(k)
        addrs.append(a)
        if len(addrs) >= 100:
            break
    if not addrs or not xchain(chain):
        return {}
    j = _request("POST", "/defi/multi_price", chain=chain,
                 body={"list_address": ",".join(addrs)}, ttl=PRICE_TTL, wait=wait, n=len(addrs))
    if not j:
        return {}
    data = j.get("data") or {}
    # Shape is usually {address: {value: ...}, ...} and sometimes {data: {items: [...]}}
    out = {}
    if isinstance(data, dict) and not isinstance(data.get("items"), list):
        for k, v in data.items():
            if k in ("items", "success"):
                continue
            if isinstance(v, dict):
                px = _num(v.get("value") or v.get("price") or v.get("priceUsd"))
            else:
                px = _num(v)
            if px:
                out[k.lower()] = px
    items = data.get("items") if isinstance(data, dict) else None
    if isinstance(items, list):
        for it in items:
            if not isinstance(it, dict):
                continue
            addr = it.get("address") or it.get("tokenAddress") or ""
            px = _num(it.get("value") or it.get("price") or it.get("priceUsd"))
            if addr and px:
                out[addr.lower()] = px
    return out


def ohlcv_pair(chain, pair, typ="15m", time_from=None, time_to=None, wait=8.0):
    """List of candles {t,o,h,l,c,v} ascending, or None."""
    if not pair or not xchain(chain):
        return None
    now = int(time.time())
    time_to = int(time_to or now)
    time_from = int(time_from or (time_to - 86400))
    if time_from < 0:
        time_from = 0
    j = _request("GET", "/defi/ohlcv/pair", chain=chain,
                 params={"address": pair, "type": typ, "time_from": time_from, "time_to": time_to},
                 ttl=STATIC_TTL if time_to < now - 120 else 300, wait=wait)
    if not j:
        return None
    block = j.get("data") or {}
    items = block.get("items") or block.get("items_list") or []
    if not isinstance(items, list):
        return None
    out = []
    for it in items:
        try:
            t = int(it.get("unixTime") or it.get("t") or it.get("unix_time") or 0)
            o, h, l, c = float(it["o"]), float(it["h"]), float(it["l"]), float(it["c"])
            v = float(it.get("v") or 0)
        except (TypeError, ValueError, KeyError):
            continue
        if t:
            out.append({"t": t, "o": o, "h": h, "l": l, "c": c, "v": v})
    out.sort(key=lambda x: x["t"])
    return out


def new_listing(chain, limit=20, wait=5.0):
    """New token addresses on one chain, or empty list."""
    if not xchain(chain):
        return []
    j = _request("GET", "/defi/v2/tokens/new_listing", chain=chain,
                 params={"limit": int(limit)}, ttl=300, wait=wait)
    if not j:
        return []
    data = j.get("data") or {}
    rows = data.get("items") or data.get("tokens") or data.get("new_listing") or []
    if isinstance(data, list):
        rows = data
    out, seen = [], set()
    for it in rows or []:
        if isinstance(it, str):
            addr = it
        elif isinstance(it, dict):
            addr = it.get("address") or it.get("tokenAddress") or it.get("token_address") or (it.get("token") or {}).get("address")
        else:
            addr = None
        if not addr:
            continue
        k = addr.lower()
        if k in seen:
            continue
        seen.add(k)
        out.append(addr)
    return out


def _api_cu_from(data):
    """Best-effort used-CU number from /utils/v1/credits."""
    if not isinstance(data, dict):
        return None
    blob = data.get("data") if isinstance(data.get("data"), dict) else data
    # Official shape: data.usage.total (used CU in the billing window)
    usage = blob.get("usage")
    if isinstance(usage, dict) and usage.get("total") is not None:
        try:
            return int(float(usage["total"]))
        except (TypeError, ValueError):
            pass
    for k in ("used", "usage", "cu", "cuUsed", "compute_units", "computeUnitsUsed",
              "usedComputeUnits", "used_cu", "currentUsage", "consumed", "total"):
        if k in blob and not isinstance(blob.get(k), dict):
            try:
                return int(float(blob[k]))
            except (TypeError, ValueError):
                pass
    for nest in ("usage", "current", "period", "subscription"):
        v = blob.get(nest)
        if isinstance(v, dict):
            n = _api_cu_from({"data": v})
            if n is not None:
                return n
    return None


def sync_credits(force=False):
    """Refresh official usage. 1 CU. Returns used CU or None."""
    if not enabled() and not (_truthy(os.environ.get("BIRDEYE_ENABLED")) and _key()):
        return None
    if not force and time.time() - _credits_at[0] < CREDITS_EVERY:
        return _load_usage().get("api_cu")
    # credits must run even near the cap so we can see official used; use raw if stopped
    j = None
    try:
        # Bypass enabled() stop for this one call only if we still have a key, but don't
        # exceed rate limit. If already stopped, still allow a credits poll.
        was = _stopped()
        if was:
            # temporary local request without flipping stopped
            if not _acquire(3.0):
                return _load_usage().get("api_cu")
            url = BASE + "/utils/v1/credits"
            r = _raw(S, "GET", url, headers=_headers(None), timeout=10)
            _charge(1)
            _credits_at[0] = time.time()
            j = r.json() if r.status_code == 200 else None
        else:
            j = _request("GET", "/utils/v1/credits", ttl=0, wait=3.0)
            _credits_at[0] = time.time()
    except Exception:
        j = None
    used = _api_cu_from(j or {})
    if used is not None:
        with _LK:
            u = _load_usage()
            u["api_cu"] = used
            if used >= BUDGET_CU:
                u["stopped"] = True
            _save_usage()
    return used


def usage_snapshot():
    u = dict(_load_usage())
    u["stats"] = dict(STATS)
    u["budget"] = BUDGET_CU
    u["enabled"] = bool(_truthy(os.environ.get("BIRDEYE_ENABLED")) and _key())
    u["stopped_now"] = _stopped()
    return u


GT_CREDIT = '<i><a href="https://www.geckoterminal.com?utm_source=netrosignal&amp;utm_medium=referral">On-chain data by GeckoTerminal</a></i>'


def credit_html(src):
    """Footer line when this card/receipt was priced (or listed) by Birdeye. No logo, no referral."""
    if src in ("birdeye", "birdeye_ohlcv", "birdeye_listing"):
        return '\n<i>Data by <a href="https://birdeye.so/data-api?utm_source=partner&amp;utm_medium=tg&amp;utm_campaign=netrosignal">Birdeye</a></i>'  # Kate UTM link, 26 Dec 2026
    if src in ("gt", "gt_ohlcv", "gt_listing"):
        return "\n" + GT_CREDIT
    return ""
