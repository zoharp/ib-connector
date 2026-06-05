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
from datetime import datetime
from fastapi import FastAPI, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import StreamingResponse, JSONResponse
from typing import AsyncGenerator, Optional

logging.basicConfig(level=logging.INFO)
logger = logging.getLogger(__name__)

DB_PATH = "ib_cache.db"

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

@app.get("/health")
async def health():
    return {"status": "ok"}
