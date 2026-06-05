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
from datetime import datetime
from fastapi import FastAPI, Request, HTTPException
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import StreamingResponse, JSONResponse
from typing import AsyncGenerator, Optional

logging.basicConfig(level=logging.INFO)
logger = logging.getLogger(__name__)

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

def load_cached_positions(account_id: str) -> list:
    """Load all last cached positions for an account."""
    try:
        conn = sqlite3.connect(DB_PATH)
        cursor = conn.cursor()
        cursor.execute("""
            SELECT position_data FROM positions_cache
            WHERE account_id = ?
            ORDER BY timestamp DESC
        """, (account_id,))
        rows = cursor.fetchall()
        conn.close()
        if rows:
            positions = [json.loads(row[0]) for row in rows]
            logger.info(f"Loaded {len(positions)} cached position(s) for account {account_id}")
            return positions
    except Exception as e:
        logger.warning(f"Failed to load cached positions: {e}")
    return []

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
        'underlying_conid': ib_pos.get('undConid')
    }

def reconcile_positions(db_positions, ib_positions, account_id, db):
    """
    Reconcile DB with IB. Uses ACID transaction to ensure consistency.
    Soft-deletes closed positions instead of hard-deleting them.

    Returns: (counts_dict, error_str_or_None)
    counts_dict: {'added': int, 'updated': int, 'removed': int}
    """
    # Safety check: never soft-delete if IB returns 0 positions (likely auth/connection issue)
    if not ib_positions:
        logger.warning(f"IB returned 0 positions for account {account_id}. Skipping reconciliation to prevent data loss.")
        return {'added': 0, 'updated': 0, 'removed': 0}, None

    db_conids = {int(p['conid']) for p in db_positions if not p['is_closed']}
    ib_conids = {p.get('conid', p.get('id', 0)) for p in ib_positions}

    counts = {'added': 0, 'updated': 0, 'removed': 0}

    try:
        db.execute("BEGIN EXCLUSIVE TRANSACTION")

        # UPDATE existing + ADD new
        for idx, ib_pos in enumerate(ib_positions):
            try:
                norm_pos = normalize_ib_position(ib_pos)
            except Exception as e:
                logger.error(f"Failed to normalize position {idx}: {str(e)}")
                logger.error(f"IB position keys: {list(ib_pos.keys())}")
                logger.error(f"IB position: {ib_pos}")
                raise

            conid = norm_pos.get('conid')
            if not conid:
                logger.error(f"Position {idx} has no conid: {norm_pos}")
                continue

            if conid in db_conids:
                try:
                    db.execute("""
                        UPDATE positions SET
                          quantity=?, current_price=?, market_value=?,
                          pnl=?, pnl_pct=?, avg_price=?,
                          delta=?, gamma=?, theta=?, vega=?, iv=?,
                          is_closed=0, closed_at=NULL,
                          updated_at=CURRENT_TIMESTAMP, synced_at=CURRENT_TIMESTAMP
                        WHERE conid=? AND account_id=?
                    """, (norm_pos['qty'], norm_pos['price'], norm_pos['market_value'],
                          norm_pos['pnl'], norm_pos['pnl_pct'], norm_pos['avg_price'],
                          norm_pos['delta'], norm_pos['gamma'], norm_pos['theta'],
                          norm_pos['vega'], norm_pos['iv'], conid, account_id))
                    counts['updated'] += 1
                except Exception as e:
                    logger.error(f"UPDATE failed for conid {conid}: {str(e)}")
                    logger.error(f"Normalized position: {norm_pos}")
                    raise
            else:
                try:
                    db.execute("""
                        INSERT INTO positions
                        (conid, symbol, type, quantity, current_price, market_value,
                         pnl, pnl_pct, avg_price, delta, gamma, theta, vega, iv,
                         account_id, expiry_date, underlying_symbol, underlying_conid,
                         is_closed, synced_at)
                        VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 0, CURRENT_TIMESTAMP)
                    """, (conid, norm_pos['symbol'], norm_pos['type'], norm_pos['qty'],
                          norm_pos['price'], norm_pos['market_value'], norm_pos['pnl'],
                          norm_pos['pnl_pct'], norm_pos['avg_price'],
                          norm_pos['delta'], norm_pos['gamma'], norm_pos['theta'],
                          norm_pos['vega'], norm_pos['iv'], account_id,
                          norm_pos['expiry'], norm_pos['underlying'], norm_pos['underlying_conid']))
                    counts['added'] += 1
                except Exception as e:
                    logger.error(f"INSERT failed for conid {conid}: {str(e)}")
                    logger.error(f"Normalized position: {norm_pos}")
                    raise

        # SOFT-DELETE: positions no longer in IB
        for db_pos in db_positions:
            if int(db_pos['conid']) not in ib_conids and not db_pos['is_closed']:
                db.execute(
                    "UPDATE positions SET is_closed=1, closed_at=CURRENT_TIMESTAMP WHERE conid=? AND account_id=?",
                    (db_pos['conid'], account_id)
                )
                counts['removed'] += 1

        # Update account sync timestamp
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
        tb = traceback.format_exc()
        logger.error(f"Sync failed for account {account_id}: {type(e).__name__}: {str(e)}")
        logger.error(f"Traceback:\n{tb}")
        return None, str(e)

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

async def fetch_greeks(conid: int) -> dict:
    """
    Fetch live Greeks for an option contract.
    IB field codes: 7308=delta, 7309=gamma, 7310=theta, 7311=vega, 7283=IV
    """
    client = get_client()
    fields = "29,31,7283,7308,7309,7310,7311"
    try:
        snap_r = await client.get(
            f"{IB_BASE}/iserver/marketdata/snapshot",
            params={"conids": str(conid), "fields": fields},
        )
        if snap_r.status_code != 200:
            return {}
        items = snap_r.json()
        if not items:
            return {}
        item = items[0]
        logger.info(f"Greeks raw for conid {conid}: delta={item.get('7308')} iv={item.get('7283')!r}")
        return {
            "delta": item.get("7308"),
            "gamma": item.get("7309"),
            "theta": item.get("7310"),
            "vega":  item.get("7311"),
            "iv":    item.get("7283"),
        }
    except Exception as e:
        logger.warning(f"Greeks fetch failed for conid {conid}: {e}")
        return {}

async def fetch_underlying_prices(conids: list[int]) -> dict:
    """Fetch last price for a list of underlying conids. Returns {conid: price}."""
    if not conids:
        return {}
    client = get_client()
    try:
        snap_r = await client.get(
            f"{IB_BASE}/iserver/marketdata/snapshot",
            params={"conids": ",".join(str(c) for c in conids), "fields": "31"},
        )
        if snap_r.status_code != 200:
            return {}
        return {int(item["conid"]): item.get("31") for item in snap_r.json() if "conid" in item}
    except Exception as e:
        logger.warning(f"Underlying price fetch failed: {e}")
        return {}

async def fetch_positions_with_greeks(account_id: str) -> list:
    client = get_client()
    pos_r = await client.get(f"{IB_BASE}/portfolio/{account_id}/positions/0")
    if pos_r.status_code != 200:
        logger.warning(f"IB positions fetch failed (status {pos_r.status_code}), loading from cache")
        return load_cached_positions(account_id)

    positions = pos_r.json()
    if not positions:
        logger.warning("IB returned empty positions, loading from cache")
        return load_cached_positions(account_id)

    option_positions = [p for p in positions if p.get("assetClass") == "OPT"]
    if option_positions:
        greek_tasks = [fetch_greeks(p["conid"]) for p in option_positions]
        greeks_list = await asyncio.gather(*greek_tasks)
        for pos, greeks in zip(option_positions, greeks_list):
            pos.update(greeks)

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

    # Fill in ALL missing fields from cache
    for pos in positions:
        conid = pos.get("conid")
        cached = load_cached_position(account_id, conid)
        if cached:
            # Copy all fields from cache that are missing or None in fresh data
            for key, value in cached.items():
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
        r = await get_client().get(f"{IB_BASE}/iserver/account/trades")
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
            is_fresh = (datetime.utcnow() - last_sync_time).total_seconds() < 3600

        return {
            "positions": [dict(p) for p in open_positions],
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

        logger.info(f"Sync completed for {id}: +{counts['added']} added, {counts['updated']} updated, {counts['removed']} removed")

        return {
            "added": counts['added'],
            "updated": counts['updated'],
            "removed": counts['removed'],
            "positions": [dict(p) for p in updated_positions],
            "last_synced": datetime.utcnow().isoformat(),
            "ib_connected": True
        }

    finally:
        lock.release()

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
