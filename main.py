"""
Interactive Brokers Client Portal API — FastAPI Backend
Streams open positions (stocks + options with Greeks) via SSE.
Includes local SQLite cache for offline fallback.
"""

import asyncio
import json
import httpx
import logging
import sqlite3
import os
import threading
from datetime import datetime, timezone
from pathlib import Path
from fastapi import FastAPI, Request, HTTPException
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import StreamingResponse, JSONResponse
from fastapi.staticfiles import StaticFiles
from typing import AsyncGenerator, Optional

logging.basicConfig(level=logging.INFO)
logger = logging.getLogger(__name__)

def utc_now() -> datetime:
    """Naive UTC 'now' — matches SQLite's CURRENT_TIMESTAMP, which is naive UTC."""
    return datetime.now(timezone.utc).replace(tzinfo=None)

class IBRequestError(Exception):
    """IB Gateway answered, but not with a 200."""
    def __init__(self, status_code: int):
        super().__init__(f"IB Gateway returned HTTP {status_code}")
        self.status_code = status_code

# Old cache database (SSE fallback)
DB_PATH = "ib_cache.db"

# New offline-first database
NEW_DB_PATH = "ib_positions.db"

# Initialize new DB at module load
from init_db import init_db as init_positions_db
init_positions_db(NEW_DB_PATH)

def get_db():
    """Get SQLite connection with Row factory for offline-first DB."""
    db = sqlite3.connect(NEW_DB_PATH)
    db.row_factory = sqlite3.Row
    return db

# Per-account sync lock to prevent concurrent refreshes
sync_locks: dict[str, threading.Lock] = {}

def get_sync_lock(account_id: str) -> threading.Lock:
    """Get or create a per-account lock for sync operations."""
    if account_id not in sync_locks:
        sync_locks[account_id] = threading.Lock()
    return sync_locks[account_id]

def init_db():
    """Initialize SQLite cache database."""
    conn = sqlite3.connect(DB_PATH)
    cursor = conn.cursor()
    cursor.execute("""
        CREATE TABLE IF NOT EXISTS positions_cache (
            account_id TEXT,
            conid INTEGER,
            position_data TEXT,
            timestamp TEXT,
            asset_class TEXT,
            PRIMARY KEY (account_id, conid)
        )
    """)
    cursor.execute("""
        CREATE TABLE IF NOT EXISTS pnl_cache (
            account_id TEXT PRIMARY KEY,
            pnl_data TEXT,
            timestamp TEXT
        )
    """)
    conn.commit()
    conn.close()

def cache_positions(account_id: str, positions: list):
    """Store positions in cache (or update if already exist)."""
    if not positions:
        return
    conn = sqlite3.connect(DB_PATH)
    cursor = conn.cursor()
    ts = datetime.now().isoformat()
    for pos in positions:
        conid = pos.get("conid")
        if conid:
            cursor.execute("""
                INSERT OR REPLACE INTO positions_cache
                (account_id, conid, position_data, timestamp, asset_class)
                VALUES (?, ?, ?, ?, ?)
            """, (account_id, conid, json.dumps(pos), ts, pos.get("assetClass")))
    conn.commit()
    conn.close()
    logger.info(f"Cached {len(positions)} position(s) for account {account_id}")

def load_cached_position(account_id: str, conid: int) -> dict:
    """Load cached position by account and conid."""
    try:
        conn = sqlite3.connect(DB_PATH)
        cursor = conn.cursor()
        cursor.execute("""
            SELECT position_data FROM positions_cache
            WHERE account_id = ? AND conid = ?
        """, (account_id, conid))
        row = cursor.fetchone()
        conn.close()
        if row:
            return json.loads(row[0])
    except Exception as e:
        logger.warning(f"Failed to load cached position {conid}: {e}")
    return {}

def cache_pnl(account_id: str, pnl: dict):
    """Store P&L in cache."""
    if not pnl:
        return
    try:
        conn = sqlite3.connect(DB_PATH)
        cursor = conn.cursor()
        ts = datetime.now().isoformat()
        cursor.execute("""
            INSERT OR REPLACE INTO pnl_cache
            (account_id, pnl_data, timestamp)
            VALUES (?, ?, ?)
        """, (account_id, json.dumps(pnl), ts))
        conn.commit()
        conn.close()
        logger.info(f"Cached P&L for account {account_id}")
    except Exception as e:
        logger.warning(f"Failed to cache P&L: {e}")

def load_cached_pnl(account_id: str) -> dict:
    """Load last cached P&L for an account."""
    try:
        conn = sqlite3.connect(DB_PATH)
        cursor = conn.cursor()
        cursor.execute("""
            SELECT pnl_data FROM pnl_cache
            WHERE account_id = ?
        """, (account_id,))
        row = cursor.fetchone()
        conn.close()
        if row:
            logger.info(f"Loaded cached P&L for account {account_id}")
            return json.loads(row[0])
    except Exception as e:
        logger.warning(f"Failed to load cached P&L: {e}")
    return {}

# ============================================================================
# OFFLINE-FIRST DATABASE HELPERS
# ============================================================================

def normalize_ib_position(ib_pos: dict) -> dict:
    """Map IB Gateway response fields to DB column names. Handles actual IB field structure."""
    if not isinstance(ib_pos, dict):
        raise ValueError(f"Expected dict position, got {type(ib_pos).__name__}")

    # IB returns contractDesc like "AAPL" or "SPY JUN2026 715 P"
    # For options, use contractDesc; for stocks, use ticker
    asset_class = ib_pos.get('assetClass', 'STK')
    if asset_class == 'OPT':
        symbol = ib_pos.get('contractDesc', ib_pos.get('ticker'))
    else:
        symbol = ib_pos.get('ticker', ib_pos.get('contractDesc'))

    # Validate required fields exist
    if not symbol:
        raise ValueError(f"Cannot determine symbol for conid {ib_pos.get('conid')}: contractDesc={ib_pos.get('contractDesc')}, ticker={ib_pos.get('ticker')}")

    # Parse delta/gamma/theta/vega as floats (IB returns them as strings)
    def safe_float(val):
        if val is None:
            return None
        try:
            return float(val)
        except (ValueError, TypeError):
            return None

    return {
        'conid': ib_pos.get('conid', 0),
        'symbol': symbol,
        'type': asset_class,
        'qty': ib_pos.get('position', 0),
        'price': ib_pos.get('mktPrice', 0),
        'market_value': ib_pos.get('mktValue', 0),
        'pnl': ib_pos.get('unrealizedPnl', ib_pos.get('realizedPnl', 0)),
        'pnl_pct': ib_pos.get('unrealizedPnlPct', 0),
        'avg_price': ib_pos.get('avgPrice', ib_pos.get('avgCost')),
        'delta': safe_float(ib_pos.get('delta')),
        'gamma': safe_float(ib_pos.get('gamma')),
        'theta': safe_float(ib_pos.get('theta')),
        'vega': safe_float(ib_pos.get('vega')),
        'iv': safe_float(ib_pos.get('iv')),
        'expiry': ib_pos.get('expiry', ib_pos.get('lastTradingDay')),
        'underlying': ib_pos.get('undSym', ib_pos.get('undComp')),
        'underlying_conid': ib_pos.get('undConid'),
        'raw': json.dumps(ib_pos, default=str),
    }

def is_flat(ib_pos: dict) -> bool:
    """True for a position IB lists with quantity 0 (closed earlier today)."""
    try:
        return float(ib_pos.get('position') or 0) == 0
    except (TypeError, ValueError):
        return False

def reconcile_positions(db_positions, ib_positions, account_id, db):
    """
    Reconcile DB with IB inside one EXCLUSIVE transaction: all changes or none.

    - Every IB position is UPSERTed on (account_id, conid). A row that was
      previously closed is re-opened (is_closed=0) instead of colliding.
    - Open DB rows missing from IB are soft-deleted (is_closed=1, closed_at=now).
    - IB also lists positions closed earlier the same day, with position 0. Those
      count as closed: never inserted, and soft-deleted if we had them open.
    - accounts.last_sync is bumped.

    db_positions: the account's currently OPEN rows (decides added vs updated).
    Returns: (counts_dict, error_str_or_None)
    counts_dict: {'added', 'updated', 'removed', 'skipped'}
    """
    # Safety: never soft-delete on an empty list (likely auth/connection issue).
    if not ib_positions:
        logger.warning(f"IB returned 0 positions for account {account_id}. Skipping reconciliation to prevent data loss.")
        return {'added': 0, 'updated': 0, 'removed': 0, 'skipped': True}, None

    open_conids = {int(p['conid']) for p in db_positions if not p['is_closed']}
    counts = {'added': 0, 'updated': 0, 'removed': 0, 'skipped': False}
    seen_conids = set()

    # The guard above checks IB's raw list on purpose: if every position was
    # closed today, IB still answers with qty-0 rows and this sync must apply.
    held = [p for p in ib_positions if not is_flat(p)]

    try:
        db.execute("BEGIN EXCLUSIVE TRANSACTION")

        for idx, ib_pos in enumerate(held):
            try:
                norm = normalize_ib_position(ib_pos)
            except Exception as e:
                logger.error(f"Failed to normalize position {idx}: {e}")
                logger.error(f"IB position: {ib_pos}")
                raise

            conid = norm.get('conid')
            if not conid:
                logger.error(f"Position {idx} has no conid: {norm}")
                continue
            conid = int(conid)
            seen_conids.add(conid)

            db.execute("""
                INSERT INTO positions
                  (conid, symbol, type, quantity, current_price, market_value,
                   pnl, pnl_pct, avg_price, delta, gamma, theta, vega, iv,
                   account_id, expiry_date, underlying_symbol, underlying_conid,
                   raw_json, is_closed, closed_at, synced_at, updated_at)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?,
                        0, NULL, CURRENT_TIMESTAMP, CURRENT_TIMESTAMP)
                ON CONFLICT(account_id, conid) DO UPDATE SET
                  symbol=excluded.symbol, type=excluded.type,
                  quantity=excluded.quantity, current_price=excluded.current_price,
                  market_value=excluded.market_value, pnl=excluded.pnl,
                  pnl_pct=excluded.pnl_pct, avg_price=excluded.avg_price,
                  delta=excluded.delta, gamma=excluded.gamma, theta=excluded.theta,
                  vega=excluded.vega, iv=excluded.iv,
                  expiry_date=excluded.expiry_date,
                  underlying_symbol=excluded.underlying_symbol,
                  underlying_conid=excluded.underlying_conid,
                  raw_json=excluded.raw_json,
                  is_closed=0, closed_at=NULL,
                  synced_at=CURRENT_TIMESTAMP, updated_at=CURRENT_TIMESTAMP
            """, (conid, norm['symbol'], norm['type'], norm['qty'], norm['price'],
                  norm['market_value'], norm['pnl'], norm['pnl_pct'], norm['avg_price'],
                  norm['delta'], norm['gamma'], norm['theta'], norm['vega'], norm['iv'],
                  account_id, norm['expiry'], norm['underlying'], norm['underlying_conid'],
                  norm['raw']))

            if conid in open_conids:
                counts['updated'] += 1
            else:
                counts['added'] += 1

        # SOFT-DELETE: open positions no longer in IB
        for conid in open_conids - seen_conids:
            db.execute(
                "UPDATE positions SET is_closed=1, closed_at=CURRENT_TIMESTAMP, updated_at=CURRENT_TIMESTAMP "
                "WHERE conid=? AND account_id=?",
                (conid, account_id)
            )
            counts['removed'] += 1

        db.execute(
            "UPDATE accounts SET last_sync=CURRENT_TIMESTAMP WHERE account_id=?",
            (account_id,)
        )

        db.commit()
        logger.info(f"Synced {account_id}: +{counts['added']} added, {counts['updated']} updated, {counts['removed']} removed")
        return counts, None

    except Exception as e:
        db.rollback()
        import traceback
        logger.error(f"Sync failed for account {account_id}: {type(e).__name__}: {e}")
        logger.error(f"Traceback:\n{traceback.format_exc()}")
        return None, str(e)

def position_row_to_dict(row) -> dict:
    """DB row -> API dict. raw_json (the IB payload at last sync) is returned parsed as 'raw'."""
    d = dict(row)
    raw = d.pop('raw_json', None)
    try:
        d['raw'] = json.loads(raw) if raw else None
    except (ValueError, TypeError):
        d['raw'] = None
    return d

# ============================================================================

init_db()

app = FastAPI(title="IB Dashboard API")

app.add_middleware(
    CORSMiddleware,
    allow_origins=["http://localhost:3000", "http://localhost:5173"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

IB_BASE = "https://localhost:5000/v1/api"
_client: Optional[httpx.AsyncClient] = None

def get_client() -> httpx.AsyncClient:
    global _client
    if _client is None or _client.is_closed:
        _client = httpx.AsyncClient(verify=False, timeout=10.0)
    return _client

@app.get("/api/auth/status")
async def auth_status():
    try:
        r = await get_client().get(f"{IB_BASE}/iserver/auth/status")
        r.raise_for_status()
        return r.json()
    except Exception as e:
        return JSONResponse(status_code=503, content={"authenticated": False, "error": str(e)})

@app.post("/api/auth/tickle")
async def tickle():
    try:
        r = await get_client().post(f"{IB_BASE}/tickle")
        return r.json()
    except Exception as e:
        return JSONResponse(status_code=503, content={"error": str(e)})

@app.get("/api/accounts")
async def get_accounts():
    try:
        r = await get_client().get(f"{IB_BASE}/portfolio/accounts")
        r.raise_for_status()
        return r.json()
    except Exception as e:
        return JSONResponse(status_code=503, content={"error": str(e)})

SNAPSHOT_ATTEMPTS = 3
SNAPSHOT_RETRY_DELAY = 1.5   # seconds; IB needs ~1 s to start streaming a newly requested field

async def fetch_snapshot(conids: list[int], fields: str, has_data) -> dict:
    """Batched /iserver/marketdata/snapshot. Returns {conid: item} for items where
    has_data(item) is true.

    The snapshot endpoint only starts streaming a field after the first request for it,
    so the first call usually comes back without the values. Re-ask for the still-missing
    conids a few times. Batching (≤100 conids per call) matters: one request per contract
    trips IB's rate limit, which blocks the IP for several minutes."""
    conids = list(dict.fromkeys(c for c in conids if c))
    if not conids:
        return {}
    client = get_client()
    out = {}
    pending = conids
    for attempt in range(SNAPSHOT_ATTEMPTS):
        if attempt:
            await asyncio.sleep(SNAPSHOT_RETRY_DELAY)
        for i in range(0, len(pending), 100):
            chunk = pending[i:i + 100]
            try:
                r = await client.get(
                    f"{IB_BASE}/iserver/marketdata/snapshot",
                    params={"conids": ",".join(str(c) for c in chunk), "fields": fields},
                )
                if r.status_code != 200:
                    logger.warning(f"Snapshot [{fields}] returned {r.status_code}")
                    continue
                for item in r.json():
                    if "conid" in item and has_data(item):
                        out[int(item["conid"])] = item
            except Exception as e:
                logger.warning(f"Snapshot [{fields}] failed: {e}")
        pending = [c for c in pending if c not in out]
        if not pending:
            break
    logger.info(f"Snapshot [{fields}]: {len(out)}/{len(conids)} contracts after {attempt + 1} attempt(s)")
    return out

def _snapshot_num(v):
    """IB snapshot values are strings, sometimes prefixed ("+1.2", "C123.4") or suffixed ("%")."""
    if v is None:
        return None
    try:
        return float(str(v).lstrip("CH+").rstrip("%").replace(",", ""))
    except ValueError:
        return None

async def fetch_greeks_batch(conids: list[int]) -> dict:
    """Greeks per option conid. IB fields: 7308=delta, 7309=gamma, 7310=theta, 7311=vega, 7283=IV."""
    items = await fetch_snapshot(conids, "31,7283,7308,7309,7310,7311", lambda it: "7308" in it)
    return {c: {"delta": it.get("7308"), "gamma": it.get("7309"), "theta": it.get("7310"),
                "vega": it.get("7311"), "iv": it.get("7283")} for c, it in items.items()}

async def fetch_greeks(conid: int) -> dict:
    """Live Greeks for one option contract (used by /api/greeks/{conid})."""
    return (await fetch_greeks_batch([conid])).get(conid, {})

async def fetch_underlying_prices(conids: list[int]) -> dict:
    """Last price per underlying conid. Returns {conid: price}."""
    items = await fetch_snapshot(conids, "31", lambda it: it.get("31") is not None)
    return {c: it["31"] for c, it in items.items()}

async def fetch_day_changes(conids: list[int]) -> dict:
    """Today's price change per contract. IB fields: 82=change, 83=change %.
    Returns {conid: {"dayChange": float|None, "dayChangePct": float|None}}. Contracts that
    haven't traded today (last price "C…") never get a change and simply stay missing."""
    has = lambda it: _snapshot_num(it.get("82")) is not None or _snapshot_num(it.get("83")) is not None
    items = await fetch_snapshot(conids, "31,82,83", has)
    return {c: {"dayChange": _snapshot_num(it.get("82")), "dayChangePct": _snapshot_num(it.get("83"))}
            for c, it in items.items()}

# ── Market cap via SEC EDGAR ──────────────────────────────────────────────────
# IB's snapshot field 7289 (market cap) needs a fundamentals data subscription and comes back
# empty without one, so market cap = SEC-reported shares outstanding × IB's live price.
# US-listed companies only; ETFs and foreign listings get no market cap.
SEC_USER_AGENT = os.environ.get("SEC_USER_AGENT", "IB-Dashboard/1.0 ib-dashboard@example.com")
SHARE_COUNT_TTL_DAYS = 7
SHARE_COUNT_MAX_AGE_DAYS = 550   # ignore share counts for periods ending > ~18 months ago
# Tried in order: cover-page count, balance-sheet count, then diluted weighted average
# (some companies, e.g. multi-class ones, only report the later ones).
SHARE_CONCEPTS = [
    ("dei", "EntityCommonStockSharesOutstanding"),
    ("us-gaap", "CommonStockSharesOutstanding"),
    ("us-gaap", "WeightedAverageNumberOfDilutedSharesOutstanding"),
]
_sec_client: Optional[httpx.AsyncClient] = None
_sec_tickers: dict = {"loaded_at": None, "map": {}}

def get_sec_client() -> httpx.AsyncClient:
    global _sec_client
    if _sec_client is None:
        _sec_client = httpx.AsyncClient(
            timeout=30, headers={"User-Agent": SEC_USER_AGENT, "Accept-Encoding": "gzip"})
    return _sec_client

def _sec_symbol(sym: str) -> str:
    """IB writes share classes as 'BRK B'; SEC as 'BRK-B'."""
    return sym.strip().upper().replace(" ", "-").replace(".", "-")

async def _sec_ticker_map() -> dict:
    """{ticker: 10-digit CIK} from SEC's company_tickers.json, refreshed daily in memory."""
    loaded = _sec_tickers["loaded_at"]
    if loaded and (utc_now() - loaded).total_seconds() < 86400:
        return _sec_tickers["map"]
    r = await get_sec_client().get("https://www.sec.gov/files/company_tickers.json")
    r.raise_for_status()
    _sec_tickers["map"] = {v["ticker"].upper(): str(v["cik_str"]).zfill(10) for v in r.json().values()}
    _sec_tickers["loaded_at"] = utc_now()
    return _sec_tickers["map"]

def _latest_share_count(facts: dict) -> tuple[Optional[float], Optional[str]]:
    """Most recent shares-outstanding figure from a companyfacts payload."""
    cutoff = utc_now().date().toordinal() - SHARE_COUNT_MAX_AGE_DAYS
    for taxonomy, concept in SHARE_CONCEPTS:
        units = facts.get("facts", {}).get(taxonomy, {}).get(concept, {}).get("units", {}).get("shares", [])
        units = [u for u in units if u.get("val") and u.get("end")]
        if not units:
            continue
        latest_end = max(u["end"] for u in units)
        if datetime.fromisoformat(latest_end).toordinal() < cutoff:
            continue
        latest = max((u for u in units if u["end"] == latest_end), key=lambda u: u.get("filed", ""))
        return float(latest["val"]), concept
    return None, None

async def _fetch_share_count(cik: str) -> tuple[Optional[float], Optional[str]]:
    r = await get_sec_client().get(f"https://data.sec.gov/api/xbrl/companyfacts/CIK{cik}.json")
    if r.status_code == 404:
        return None, None
    r.raise_for_status()
    return _latest_share_count(r.json())

async def fetch_share_counts(symbols: list[str]) -> dict:
    """{symbol: shares} for US-listed companies. Cached in SQLite for SHARE_COUNT_TTL_DAYS,
    misses included, so ETFs aren't looked up again on every sync."""
    symbols = list(dict.fromkeys(_sec_symbol(s) for s in symbols if s))
    if not symbols:
        return {}
    db = get_db()
    try:
        rows = db.execute(
            f"SELECT symbol, shares FROM share_counts WHERE symbol IN ({','.join('?' * len(symbols))})"
            f" AND fetched_at > datetime('now', '-{SHARE_COUNT_TTL_DAYS} days')", symbols).fetchall()
    finally:
        db.close()
    out = {r["symbol"]: r["shares"] for r in rows}
    missing = [s for s in symbols if s not in out]
    if missing:
        try:
            tickers = await _sec_ticker_map()
        except Exception as e:
            logger.warning(f"SEC ticker list unavailable: {e}")
            return {s: v for s, v in out.items() if v}
        sem = asyncio.Semaphore(4)   # SEC allows 10 req/s

        async def one(sym):
            cik = tickers.get(sym)
            if not cik:
                return sym, None, None, None
            async with sem:
                try:
                    shares, source = await _fetch_share_count(cik)
                except Exception as e:
                    logger.warning(f"SEC share count failed for {sym}: {e}")
                    return None   # transient: don't cache, retry next sync
                await asyncio.sleep(0.25)
            return sym, cik, shares, source

        results = [r for r in await asyncio.gather(*(one(s) for s in missing)) if r]
        db = get_db()
        try:
            db.executemany(
                "INSERT OR REPLACE INTO share_counts (symbol, cik, shares, source, fetched_at)"
                " VALUES (?, ?, ?, ?, CURRENT_TIMESTAMP)", results)
            db.commit()
        finally:
            db.close()
        out.update({sym: shares for sym, _, shares, _ in results})
        logger.info(f"SEC share counts: {sum(1 for r in results if r[2])}/{len(missing)} new symbols found")
    return {s: v for s, v in out.items() if v}

def _num(v) -> Optional[float]:
    try:
        return float(str(v).lstrip("CH").replace(",", "")) if v not in (None, "") else None
    except ValueError:
        return None

async def add_market_caps(positions: list) -> None:
    """Set pos["marketCap"] (billions) = SEC shares × the company's price from IB.
    Options use their underlying (undSym / underlyingPrice)."""
    def sym_of(p):
        return p.get("undSym") if p.get("assetClass") == "OPT" else p.get("ticker") or p.get("contractDesc")
    live = [p for p in positions if not is_flat(p) and sym_of(p)]
    try:
        shares = await fetch_share_counts([sym_of(p) for p in live])
    except Exception as e:
        logger.warning(f"Market cap lookup failed: {e}")
        return
    stock_px = {_sec_symbol(sym_of(p)): _num(p.get("mktPrice")) for p in live if p.get("assetClass") == "STK"}
    for p in live:
        sym = _sec_symbol(sym_of(p))
        px = stock_px.get(sym) if p.get("assetClass") == "STK" else _num(p.get("underlyingPrice")) or stock_px.get(sym)
        if sym in shares and px:
            p["marketCap"] = round(shares[sym] * px / 1e9, 3)

MARKET_CAP_LOAD_BUDGET = 8.0   # seconds /cached waits for SEC before answering without caps

async def add_market_caps_to_rows(rows: list) -> None:
    """Set row["market_cap"] (billions) on /cached rows from the prices stored at the last
    sync, so the market-cap filter works offline and before the first IB login. Share counts
    come from the share_counts cache; a cache miss goes to SEC, but the response never waits
    more than MARKET_CAP_LOAD_BUDGET — the lookup then finishes in the background and the next
    load has it."""
    def view(r):
        raw = r.get("raw") or {}
        opt = (raw.get("assetClass") or r.get("type")) == "OPT"
        return {
            "assetClass": "OPT" if opt else "STK",
            "position": r.get("quantity"),
            "undSym": raw.get("undSym") or r.get("underlying_symbol"),
            "ticker": raw.get("ticker") or (None if opt else r.get("symbol")),
            "mktPrice": raw.get("mktPrice") if raw.get("mktPrice") is not None else r.get("current_price"),
            "underlyingPrice": raw.get("underlyingPrice"),
        }
    views = [view(r) for r in rows]
    task = asyncio.ensure_future(add_market_caps(views))
    try:
        await asyncio.wait_for(asyncio.shield(task), MARKET_CAP_LOAD_BUDGET)
    except asyncio.TimeoutError:
        logger.info("Market cap lookup still running; serving positions without it")
        return
    for r, v in zip(rows, views):
        r["market_cap"] = v.get("marketCap")

# Live-only fields: never backfill these from ib_cache.db — a stale day change
# would show yesterday's move as today's.
LIVE_ONLY_FIELDS = {"dayChange", "dayChangePct"}

async def fetch_positions_with_greeks(account_id: str) -> list:
    client = get_client()
    pos_r = await client.get(f"{IB_BASE}/portfolio/{account_id}/positions/0")
    # No fallback to ib_cache.db here: that cache keeps every position ever seen,
    # so substituting it for a failed IB call would resurrect closed positions.
    # Callers decide what a failure means (503/401 for /refresh, {error} for SSE).
    if pos_r.status_code != 200:
        logger.warning(f"IB positions fetch failed (status {pos_r.status_code})")
        raise IBRequestError(pos_r.status_code)

    positions = pos_r.json()
    if not positions:
        logger.warning("IB returned empty positions")
        return []

    option_positions = [p for p in positions if p.get("assetClass") == "OPT"]
    if option_positions:
        greeks = await fetch_greeks_batch([p["conid"] for p in option_positions if not is_flat(p)])
        for pos in option_positions:
            pos.update(greeks.get(pos["conid"], {}))

        # Fetch underlying prices for all unique underlying conids
        underlying_conids = list({p["undConid"] for p in option_positions if p.get("undConid")})
        underlying_prices = await fetch_underlying_prices(underlying_conids)
        for pos in option_positions:
            und_conid = pos.get("undConid")
            if und_conid:
                if und_conid in underlying_prices:
                    pos["underlyingPrice"] = underlying_prices[und_conid]
                else:
                    # If IB didn't return price, try to get from cache
                    cached = load_cached_position(account_id, pos.get("conid"))
                    if cached and "underlyingPrice" in cached:
                        logger.info(f"Using cached underlying price for conid {und_conid}")
                        pos["underlyingPrice"] = cached["underlyingPrice"]

    # Today's price change for every open contract (feeds the "Today's Movers" card)
    day_changes = await fetch_day_changes(
        [p["conid"] for p in positions if p.get("conid") and not is_flat(p)])
    for pos in positions:
        pos.update(day_changes.get(pos.get("conid"), {"dayChange": None, "dayChangePct": None}))

    # Market cap of the company behind each position (options use the underlying)
    await add_market_caps(positions)

    # Fill in ALL missing fields from cache
    for pos in positions:
        conid = pos.get("conid")
        cached = load_cached_position(account_id, conid)
        if cached:
            # Copy all fields from cache that are missing or None in fresh data
            for key, value in cached.items():
                if key in LIVE_ONLY_FIELDS:
                    continue
                if (key not in pos or pos[key] is None) and value is not None:
                    logger.info(f"Filling missing {key} for conid {conid} from cache")
                    pos[key] = value

    cache_positions(account_id, positions)
    return positions

@app.get("/api/account/{account_id}/positions")
async def get_positions(account_id: str):
    try:
        return await fetch_positions_with_greeks(account_id)
    except Exception as e:
        return JSONResponse(status_code=503, content={"error": str(e)})

@app.get("/api/account/{account_id}/pnl")
async def get_pnl(account_id: str):
    try:
        r = await get_client().get(f"{IB_BASE}/portfolio/{account_id}/ledger")
        if r.status_code == 200:
            pnl = r.json()
            if pnl:
                cache_pnl(account_id, pnl)
                return pnl
        logger.warning(f"IB P&L fetch failed/empty, loading from cache")
        cached = load_cached_pnl(account_id)
        return cached if cached else JSONResponse(status_code=503, content={"error": "No P&L available"})
    except Exception as e:
        logger.warning(f"P&L fetch error: {e}, trying cache")
        cached = load_cached_pnl(account_id)
        return cached if cached else JSONResponse(status_code=503, content={"error": str(e)})

@app.get("/api/account/{account_id}/trades")
async def get_trades(account_id: str):
    try:
        # IB only reports executions from the last 7 days (default: today only)
        r = await get_client().get(f"{IB_BASE}/iserver/account/trades", params={"days": 7})
        r.raise_for_status()
        return r.json()
    except Exception as e:
        return JSONResponse(status_code=503, content={"error": str(e)})

@app.get("/api/greeks/{conid}")
async def get_greeks(conid: int):
    try:
        return await fetch_greeks(conid)
    except Exception as e:
        return JSONResponse(status_code=503, content={"error": str(e)})

async def position_stream(account_id: str) -> AsyncGenerator[str, None]:
    client = get_client()
    while True:
        try:
            await client.post(f"{IB_BASE}/tickle")
            positions = await fetch_positions_with_greeks(account_id)
            pnl_r = await client.get(f"{IB_BASE}/portfolio/{account_id}/ledger")
            if pnl_r.status_code == 200:
                pnl = pnl_r.json()
                if pnl:
                    cache_pnl(account_id, pnl)
                else:
                    logger.warning("IB returned empty P&L, loading from cache")
                    pnl = load_cached_pnl(account_id)
            else:
                logger.warning(f"IB P&L fetch failed (status {pnl_r.status_code}), loading from cache")
                pnl = load_cached_pnl(account_id)
            payload = json.dumps({"positions": positions, "pnl": pnl})
            yield f"data: {payload}\n\n"
        except Exception as e:
            logger.error(f"Stream error: {e}")
            yield f"data: {json.dumps({'error': str(e)})}\n\n"
        await asyncio.sleep(600)

@app.get("/api/stream/{account_id}")
async def stream_positions(account_id: str, request: Request):
    async def event_generator():
        async for chunk in position_stream(account_id):
            if await request.is_disconnected():
                break
            yield chunk
    return StreamingResponse(
        event_generator(),
        media_type="text/event-stream",
        headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"},
    )

# ============================================================================
# NEW OFFLINE-FIRST ENDPOINTS
# ============================================================================

@app.get("/api/account/{id}/daychanges")
async def get_day_changes(id: str):
    """Live day change for every open position in SQLite — polled by the Today's Movers card
    so it stays current between Refreshes. Read-only: nothing is written to the DB.
    Returns {"changes": {conid: {dayChange, dayChangePct, last}}, "as_of": naive-UTC str}."""
    db = get_db()
    conids = [r["conid"] for r in db.execute(
        "SELECT conid FROM positions WHERE account_id = ? AND is_closed = 0", (id,))]
    if not conids:
        return {"changes": {}, "as_of": utc_now().strftime("%Y-%m-%d %H:%M:%S")}
    # Probe with the first batch instead of a separate auth-status call: this endpoint is
    # polled, and every extra request counts toward IB's rate limit (429 = IP blocked for
    # minutes). The probe also warms the 82/83 subscription for fetch_snapshot below.
    try:
        probe = await get_client().get(
            f"{IB_BASE}/iserver/marketdata/snapshot",
            params={"conids": ",".join(str(c) for c in conids[:100]), "fields": "31,82,83"},
        )
    except Exception as e:
        raise HTTPException(status_code=503, detail=f"IB Gateway unavailable: {e}")
    if probe.status_code in (401, 403):
        raise HTTPException(status_code=401, detail="IB session not logged in")
    if probe.status_code == 429:
        raise HTTPException(status_code=429, detail="IB rate limit — back off")
    if probe.status_code != 200:
        raise HTTPException(status_code=503, detail=f"IB snapshot returned {probe.status_code}")
    has = lambda it: _snapshot_num(it.get("82")) is not None or _snapshot_num(it.get("83")) is not None
    try:
        items = {int(it["conid"]): it for it in probe.json() if "conid" in it and has(it)}
    except Exception:
        items = {}
    # Only the misses (cold subscription, or conids past the first 100) cost more requests.
    # Contracts that haven't traded today never get 82/83 — they are re-asked each poll,
    # batched by fetch_snapshot, so that stays a few calls.
    missing = [c for c in conids if c not in items]
    if missing:
        items.update(await fetch_snapshot(missing, "31,82,83", has))
    return {
        "changes": {str(c): {"dayChange": _snapshot_num(it.get("82")),
                             "dayChangePct": _snapshot_num(it.get("83")),
                             "last": _snapshot_num(it.get("31"))} for c, it in items.items()},
        "as_of": utc_now().strftime("%Y-%m-%d %H:%M:%S"),
    }

@app.get("/api/account/{id}/positions/cached")
async def get_cached_positions(id: str):
    """Load positions from SQLite DB (cached/offline data).
    Note: Auth is enforced at the IB Gateway level (localhost:5000).
    """
    try:
        db = get_db()

        # Auto-create account on first access
        db.execute(
            "INSERT OR IGNORE INTO accounts (account_id, account_name) VALUES (?, ?)",
            (id, id)
        )
        db.commit()

        # Get account metadata
        account = db.execute(
            "SELECT last_sync FROM accounts WHERE account_id = ?", (id,)
        ).fetchone()

        if not account:
            raise HTTPException(status_code=404, detail="Account not found")

        # Get open positions only (is_closed = 0)
        open_positions = db.execute(
            "SELECT * FROM positions WHERE account_id = ? AND is_closed = 0 ORDER BY symbol ASC",
            (id,)
        ).fetchall()

        # Get closed positions count
        closed_count = db.execute(
            "SELECT COUNT(*) as count FROM positions WHERE account_id = ? AND is_closed = 1",
            (id,)
        ).fetchone()['count']

        last_sync = account['last_sync']
        is_fresh = False
        if last_sync:
            last_sync_time = datetime.fromisoformat(last_sync)
            is_fresh = (utc_now() - last_sync_time).total_seconds() < 3600

        rows = [position_row_to_dict(p) for p in open_positions]
        await add_market_caps_to_rows(rows)

        return {
            "positions": rows,
            "last_synced": last_sync,
            "is_fresh": is_fresh,
            "open_count": len(open_positions),
            "closed_count": closed_count
        }
    except HTTPException:
        raise
    except Exception as e:
        logger.error(f"Failed to load cached positions for {id}: {str(e)}")
        raise HTTPException(status_code=500, detail="Failed to load positions")

@app.post("/api/account/{id}/refresh")
async def refresh_positions(id: str, full_history: bool = False):
    """
    Reconcile DB with IB Gateway. Atomic operation: either all changes succeed or none.
    Uses per-account lock to prevent concurrent refreshes.
    Note: Auth is enforced at the IB Gateway level (localhost:5000).
    """
    # Acquire per-account lock
    lock = get_sync_lock(id)
    if not lock.acquire(blocking=False):
        raise HTTPException(status_code=409, detail="Sync already in progress for this account")

    try:
        db = get_db()

        # Fetch from IB (reuse existing function)
        try:
            ib_positions = await fetch_positions_with_greeks(id)
            if ib_positions:
                logger.info(f"IB returned {len(ib_positions)} positions")
                logger.info(f"Sample IB position keys: {list(ib_positions[0].keys())}")
                logger.info(f"Sample IB position: {json.dumps(ib_positions[0], default=str)[:500]}")
        except IBRequestError as e:
            if e.status_code in (401, 403):
                raise HTTPException(
                    status_code=401,
                    detail="IB session is not authenticated. Log in at https://localhost:5000",
                )
            raise HTTPException(status_code=503, detail=f"IB Gateway error (HTTP {e.status_code})")
        except Exception as e:
            logger.error(f"IB fetch failed: {str(e)}")
            raise HTTPException(status_code=503, detail="IB Gateway unavailable")

        # Fetch current DB state (open positions only)
        db_positions = db.execute(
            "SELECT * FROM positions WHERE account_id = ? AND is_closed = 0", (id,)
        ).fetchall()

        # Reconcile using transaction wrapper
        logger.info(f"Reconciling {len(ib_positions)} IB positions for account {id}")
        for idx, pos in enumerate(ib_positions[:3]):
            logger.info(f"Sample IB position {idx}: {list(pos.keys())[:5]}")

        counts, error = reconcile_positions(db_positions, ib_positions, id, db)

        if error:
            logger.error(f"Reconciliation error for {id}: {error}")
            logger.error(f"IB positions sample: {ib_positions[0] if ib_positions else 'empty'}")
            raise HTTPException(status_code=500, detail=f"Sync failed: {error}. Check that you're using the correct IB account.")

        # Fetch updated positions for response
        query = "SELECT * FROM positions WHERE account_id = ?"
        params = [id]

        if not full_history:
            query += " AND is_closed = 0"

        query += " ORDER BY symbol ASC"

        updated_positions = db.execute(query, params).fetchall()
        last_sync = db.execute(
            "SELECT last_sync FROM accounts WHERE account_id = ?", (id,)
        ).fetchone()

        logger.info(f"Sync completed for {id}: +{counts['added']} added, {counts['updated']} updated, {counts['removed']} removed")

        return {
            "added": counts['added'],
            "updated": counts['updated'],
            "removed": counts['removed'],
            "skipped": counts['skipped'],
            "positions": [position_row_to_dict(p) for p in updated_positions],
            # From the DB, so it matches /cached and only moves when a sync really ran
            "last_synced": last_sync['last_sync'] if last_sync else None,
            "ib_connected": True
        }

    finally:
        lock.release()

@app.get("/api/accounts/local")
async def local_accounts():
    """Accounts known to the local DB — lets the UI render cached data before IB login.
    Ordered by open-position count, then most recent sync, so the real account
    comes before an empty test account."""
    db = get_db()
    try:
        rows = db.execute("""
            SELECT a.account_id, a.last_sync,
                   (SELECT COUNT(*) FROM positions p
                     WHERE p.account_id = a.account_id AND p.is_closed = 0) AS open_count
            FROM accounts a
            ORDER BY open_count DESC, a.last_sync IS NULL, a.last_sync DESC
        """).fetchall()
        return [dict(r) for r in rows]
    finally:
        db.close()

@app.post("/api/account/{id}/initialize")
async def initialize_account(id: str):
    """Create account record if it doesn't exist."""
    try:
        db = get_db()
        db.execute(
            "INSERT OR IGNORE INTO accounts (account_id, account_name) VALUES (?, ?)",
            (id, id)
        )
        db.commit()

        return {"account_id": id, "initialized": True}
    except Exception as e:
        logger.error(f"Failed to initialize account {id}: {str(e)}")
        raise HTTPException(status_code=500, detail="Failed to initialize account")

@app.get("/api/ib/status")
async def ib_status():
    """Check IB Gateway authentication status."""
    try:
        client = get_client()
        response = await client.get(f"{IB_BASE}/iserver/auth/status")
        data = response.json()

        return {
            "authenticated": data.get('authenticated', False),
            "account": data.get('accountId'),
            "needs_login": not data.get('authenticated', False)
        }
    except Exception as e:
        logger.error(f"IB status check failed: {str(e)}")
        return {
            "authenticated": False,
            "account": None,
            "needs_login": True
        }

# ============================================================================

@app.get("/health")
async def health():
    return {"status": "ok"}

# ============================================================================
# STATIC FRONTEND (production)
#
# `npm run build` emits the React bundle into web/. When that directory exists
# we mount it at "/" so the whole app runs from this single process on :8000 —
# no Vite dev server, no cross-origin calls. In dev the directory is absent and
# this mount is skipped, leaving Vite on :5173 to serve the UI.
#
# Mounted LAST so every /api/* and /health route above wins the match.
# ============================================================================

WEB_DIR = Path(__file__).parent / "web"
if WEB_DIR.is_dir():
    app.mount("/", StaticFiles(directory=str(WEB_DIR), html=True), name="web")
    logger.info(f"Serving production frontend from {WEB_DIR}")
else:
    logger.info("No web/ build found — API-only mode (run the Vite dev server for the UI)")
