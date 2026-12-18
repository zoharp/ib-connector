# Offline-First IB Dashboard — Design

> **Status (reviewed 2026-10-09): historical design, implemented.** The code is the source of
> truth; [CLAUDE.md](../CLAUDE.md) describes it. The checklists below were never ticked, but
> phases 1–5 are built, with these differences from this spec:
>
> - **No app-level auth.** `get_current_user()` / `user_owns_account()` and the 403 paths were not
>   built; the backend relies on listening on localhost only.
> - **Soft delete, not delete.** Positions missing from IB get `is_closed=1` (the diagram below
>   still says "Delete from DB"), and re-appearing ones are re-opened by an UPSERT.
> - **Schema v2:** `UNIQUE(account_id, conid)` instead of `conid UNIQUE`, plus `raw_json` holding
>   the IB payload so cached rows render like live ones. Migrated automatically with a backup.
> - **Added:** a zero-position guard (empty IB list → `skipped`, nothing changed) and
>   `GET /api/accounts/local`, which lets the UI render cached data before any IB login.
> - **401 comes from IB itself:** `/refresh` maps an IB 401/403 to 401, other IB errors to 503.

## Overview

The IB Dashboard operates in **offline-first mode** by default, reading all position data from a local database. A manual "Refresh" action connects to IB, reconciles state, and syncs changes back to the database. This approach ensures the UI remains responsive and functional even when IB is unavailable.

---

## Architecture

```
┌─────────────────────────────────────────────────────────────┐
│                    React Frontend (App.jsx)                 │
│  - Displays positions from DB on mount                      │
│  - Refresh button: checks IB, reconciles, updates DB       │
│  - Table rows keyed by IB contract ID                      │
└────────────────┬────────────────────────────────────────────┘
                 │
        ┌────────▼────────┐
        │  FastAPI Backend │
        │   (main.py)      │
        └────────┬────────┘
         ┌───────┴──────────┐
         │                  │
    ┌────▼─────┐      ┌────▼──────────┐
    │ SQLite DB │      │ IB Gateway    │
    │(positions)│      │ (on refresh)  │
    └──────────┘      └───────────────┘
```

---

## Data Model

### Positions Table (SQLite)

```sql
CREATE TABLE positions (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  conid INTEGER UNIQUE NOT NULL,        -- IB Contract ID (unique identifier)
  symbol TEXT NOT NULL,                  -- e.g., "AAPL", "AMZN"
  type TEXT NOT NULL,                    -- "STOCK", "OPTION", "ETF"
  quantity REAL NOT NULL,                -- Position size (REAL for fractional shares, e.g., 10.5)
  avg_price REAL,                        -- Average entry price (used for cost basis & realized P&L)
  current_price REAL,                    -- Last known price from IB
  market_value REAL,                     -- quantity × current_price
  pnl REAL,                              -- Unrealized P&L
  pnl_pct REAL,                          -- P&L as percentage
  delta REAL,                            -- For options only; NULL for stocks
  gamma REAL,                            -- For options only; NULL for stocks
  theta REAL,                            -- For options only; NULL for stocks
  vega REAL,                             -- For options only; NULL for stocks
  iv REAL,                               -- Implied Volatility (%) — options only
  expiry_date TEXT,                      -- For options (YYYY-MM-DD); NULL for stocks
  underlying_symbol TEXT,                -- For options only; NULL for stocks
  underlying_conid INTEGER,              -- For options only; NULL for stocks
  account_id TEXT NOT NULL,              -- Account this belongs to
  is_closed BOOLEAN DEFAULT 0,           -- Soft-delete: 1 if closed in IB (retained for history)
  closed_at TIMESTAMP,                   -- When this position was closed
  synced_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
  created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
  updated_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
  FOREIGN KEY (account_id) REFERENCES accounts(account_id)
);

CREATE INDEX idx_conid ON positions(conid);
CREATE INDEX idx_account_id ON positions(account_id);
CREATE INDEX idx_is_closed ON positions(is_closed);
```

### Accounts Table (SQLite)

```sql
CREATE TABLE accounts (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  account_id TEXT UNIQUE NOT NULL,       -- IB Account ID
  account_name TEXT,
  is_default BOOLEAN DEFAULT 0,
  last_sync TIMESTAMP,
  created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
);
```

---

## IB Gateway API Response Format

The backend calls the IB Gateway `/api/account/{id}/positions` endpoint. Expected response structure:

```json
{
  "positions": [
    {
      "conid": 265598,
      "symbol": "AAPL",
      "type": "STOCK",
      "qty": 10.5,                 // REAL: supports fractional shares
      "price": 150.25,             // current market price
      "marketValue": 1577.63,      // qty × price
      "unrealizedPnl": 77.50,      // P&L (price change only)
      "unrealizedPnlPct": 0.05,    // P&L as %
      "avgPrice": 146.50,          // entry/average price (if available)
      "delta": null,               // Options only
      "gamma": null,               // Options only
      "theta": null,               // Options only
      "vega": null,                // Options only
      "iv": null,                  // Options only
      "expiry": null,              // Options only (YYYY-MM-DD)
      "underlying": null,          // Options only (e.g., "AAPL")
      "underlyingConid": null      // Options only
    }
  ]
}
```

---

## Sync Strategy

### Initial Load (App Mount)

1. **Load from DB**: Fetch all positions from SQLite for the selected account
2. **Render**: Display positions immediately (no loading spinner)
3. **Status**: Show "Last synced: [timestamp]" badge

### Refresh Flow (User Clicks "Refresh" Button)

```mermaid
graph TD
    A[User clicks Refresh] --> B{IB Connected?}
    B -->|Yes| C[Fetch from IB]
    B -->|No| D[Activate Login]
    D --> C
    C --> E[Fetch IB Positions]
    E --> F[Compare with DB]
    F --> G{For Each Position}
    G -->|In DB + In IB| H[Update: price, Greeks, PnL]
    G -->|In DB only| I[Delete from DB]
    G -->|In IB only| J[Insert into DB]
    H --> K[Write to DB]
    I --> K
    J --> K
    K --> L[Sync success badge]
    L --> M[Refresh UI from DB]
```

### Reconciliation Logic

```python
from datetime import datetime
import threading

# Per-account sync lock to prevent concurrent refreshes
sync_locks = {}

def get_sync_lock(account_id):
    if account_id not in sync_locks:
        sync_locks[account_id] = threading.Lock()
    return sync_locks[account_id]

def normalize_ib_position(ib_pos):
    """Map IB response fields to DB column names."""
    return {
        'conid': ib_pos['conid'],
        'symbol': ib_pos['symbol'],
        'type': ib_pos['type'],
        'qty': ib_pos['qty'],                      # REAL
        'price': ib_pos['price'],
        'market_value': ib_pos['marketValue'],
        'pnl': ib_pos['unrealizedPnl'],
        'pnl_pct': ib_pos['unrealizedPnlPct'],
        'avg_price': ib_pos.get('avgPrice'),       # May be None
        'delta': ib_pos.get('delta'),              # Options only; None for stocks
        'gamma': ib_pos.get('gamma'),
        'theta': ib_pos.get('theta'),
        'vega': ib_pos.get('vega'),
        'iv': ib_pos.get('iv'),
        'expiry': ib_pos.get('expiry'),
        'underlying': ib_pos.get('underlying'),
        'underlying_conid': ib_pos.get('underlyingConid')
    }

def reconcile_positions(db_positions, ib_positions, account_id, db):
    """
    Reconcile DB with IB. Uses ACID transaction to ensure consistency.
    Soft-deletes closed positions instead of hard-deleting them.
    """
    db_conids = {int(p['conid']) for p in db_positions if not p['is_closed']}
    ib_conids = {p['conid'] for p in ib_positions}
    
    counts = {'added': 0, 'updated': 0, 'removed': 0}
    
    try:
        db.execute("BEGIN EXCLUSIVE TRANSACTION")  # Acquire exclusive lock
        
        # UPDATE existing + ADD new
        for ib_pos in ib_positions:
            norm_pos = normalize_ib_position(ib_pos)
            conid = norm_pos['conid']
            
            if conid in db_conids:
                # UPDATE: refresh price, Greeks, P&L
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
            else:
                # INSERT: new position from IB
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
        
        # SOFT-DELETE: positions no longer in IB (mark as closed, preserve history)
        for db_pos in db_positions:
            if int(db_pos['conid']) not in ib_conids and not db_pos['is_closed']:
                db.execute(
                    "UPDATE positions SET is_closed=1, closed_at=CURRENT_TIMESTAMP WHERE conid=? AND account_id=?",
                    (db_pos['conid'], account_id)
                )
                counts['removed'] += 1
        
        # Update account sync timestamp (atomic with all changes)
        db.execute(
            "UPDATE accounts SET last_sync=CURRENT_TIMESTAMP WHERE account_id=?",
            (account_id,)
        )
        
        db.commit()
        return counts, None  # Success
        
    except Exception as e:
        db.rollback()
        return None, str(e)  # Failure, no changes applied
```

---

## Backend Endpoints

### Load Cached Positions from DB

```
GET /api/account/{id}/positions/cached

Required: Session/auth token (via cookies or Authorization header)

Success Response (200):
{
  "positions": [
    {
      "conid": 265598,
      "symbol": "AAPL",
      "type": "STOCK",
      "quantity": 10.5,
      "current_price": 150.25,
      "market_value": 1577.63,
      "pnl": 77.50,
      "pnl_pct": 0.05,
      "delta": null,
      "gamma": null,
      "theta": null,
      "vega": null,
      "iv": null,
      "is_closed": 0,
      "synced_at": "2026-06-04T14:32:00Z"
    }
  ],
  "last_synced": "2026-06-04T14:32:00Z",
  "is_fresh": true,           // true if synced < 1 hour ago
  "open_count": 5,            // Number of open positions
  "closed_count": 0           // Number of closed positions (in history)
}

Error Responses:
401: Not authenticated
403: No access to this account
404: Account not found
```

### Refresh & Reconcile with IB

```
POST /api/account/{id}/refresh

Required: Session/auth token
Query params: ?full_history=false (include closed positions in response)

Success Response (200):
{
  "added": 2,
  "updated": 15,
  "removed": 1,
  "positions": [...],         // Updated list (only open unless ?full_history=true)
  "last_synced": "2026-06-04T14:35:12Z",
  "ib_connected": true
}

Error Responses:
401: Not authenticated / IB session expired
403: No access to this account
409: Sync already in progress for this account (retry in 5s)
500: Sync failed partway (no changes applied due to transaction rollback)
503: IB Gateway unavailable
```

Details:
- Acquires per-account lock to prevent concurrent refreshes
- Wraps all DB changes in ACID transaction — either all succeed or none
- Returns 401 if IB session expired (frontend handles with login redirect)
- Soft-deletes closed positions (sets is_closed=1) instead of hard-deleting

### Check IB Authentication Status

```
GET /api/ib/status

No auth required (lightweight check)

Response (200):
{
  "authenticated": true|false,
  "account": "DU123456",        // null if not authenticated
  "session_age_seconds": 3600,  // How long the IB session has been active
  "needs_login": false          // true if session expired or not present
}
```

---

## Frontend Implementation

### App.jsx Changes

#### 1. On Mount: Load from DB

```javascript
useEffect(() => {
  const loadOffline = async () => {
    const resp = await fetch(`/api/account/${accountId}/positions/cached`);
    const { positions, last_synced, synced } = await resp.json();
    setPositions(positions);
    setLastSynced(last_synced);
    setSyncedFromIB(synced);
  };
  
  loadOffline();
}, [accountId]);
```

#### 2. Refresh Button: Reconcile with IB (with Login Handling)

```javascript
const handleRefresh = async () => {
  setRefreshing(true);
  try {
    // Attempt to reconcile with IB
    const syncResp = await fetch(`/api/account/${accountId}/refresh`, {
      method: 'POST',
      credentials: 'include'  // Include session cookies
    });
    
    // If IB session expired, backend returns 401
    if (syncResp.status === 401) {
      // User must log in to IB Gateway
      showModal(
        'IB Session Expired',
        'Please log in to Interactive Brokers to continue.',
        {
          buttons: [
            {
              label: 'Open Gateway Login',
              onClick: () => {
                // Open in new tab; user logs in and returns
                window.open('https://localhost:5000/v1/api/auth/login', 'ib_login', 'width=600,height=700');
                // Set flag: when user returns and clicks refresh again, auto-retry
                sessionStorage.setItem('ib_login_pending', 'true');
              }
            },
            { label: 'Cancel', onClick: () => {} }
          ]
        }
      );
      return;
    }
    
    // If another refresh is in progress, retry after 2 seconds
    if (syncResp.status === 409) {
      showToast('Sync in progress. Retrying...', 'info');
      setTimeout(handleRefresh, 2000);
      return;
    }
    
    // Other errors (5xx, network issues)
    if (!syncResp.ok) {
      throw new Error(`Sync failed: ${syncResp.statusText}`);
    }
    
    // Success: update UI
    const { positions, added, updated, removed, last_synced, ib_connected } = await syncResp.json();
    
    setPositions(positions);
    setLastSynced(last_synced);
    setIBConnected(ib_connected);
    
    // Clear login pending flag
    sessionStorage.removeItem('ib_login_pending');
    
    // Toast notification
    const summary = `Synced: +${added} added, ${updated} updated, ${removed} removed`;
    showToast(summary, 'success');
    
  } catch (error) {
    showToast(`Sync failed: ${error.message}`, 'error');
  } finally {
    setRefreshing(false);
  }
};

// Auto-retry refresh if user just returned from IB login
useEffect(() => {
  if (sessionStorage.getItem('ib_login_pending') === 'true') {
    sessionStorage.removeItem('ib_login_pending');
    handleRefresh();
  }
}, [accountId]);
```

#### 3. Position Table Schema (Open Positions Only)

```javascript
// Filter out closed positions; show only active positions
const openPositions = positions.filter(p => !p.is_closed);

<table>
  <thead>
    <tr>
      <th>Symbol</th>
      <th>Type</th>
      <th>Qty</th>
      <th>Entry Price</th>
      <th>Current</th>
      <th>Market Value</th>
      <th>P&L</th>
      <th>Greeks (Δ Γ Θ Ν)</th>
      <th>IV</th>
    </tr>
  </thead>
  <tbody>
    {openPositions.map(pos => (
      <tr key={pos.conid} className={pos.pnl >= 0 ? 'profitable' : 'losing'}>
        <td><strong>{pos.symbol}</strong></td>
        <td>{pos.type}</td>
        <td>{pos.quantity.toFixed(2)}</td>
        <td>${pos.avg_price ? pos.avg_price.toFixed(2) : '—'}</td>
        <td>${pos.current_price.toFixed(2)}</td>
        <td>${pos.market_value.toFixed(2)}</td>
        <td className={pos.pnl >= 0 ? 'green' : 'red'}>
          ${pos.pnl.toFixed(2)} ({pos.pnl_pct.toFixed(1)}%)
        </td>
        <td>
          {pos.type === 'OPTION' 
            ? `Δ${pos.delta?.toFixed(2) || '—'} Γ${pos.gamma?.toFixed(4) || '—'} Θ${pos.theta?.toFixed(2) || '—'} Ν${pos.vega?.toFixed(2) || '—'}`
            : '—'  // Greeks not applicable for stocks
          }
        </td>
        <td>
          {pos.type === 'OPTION' ? `${pos.iv?.toFixed(1) || '—'}%` : '—'}
        </td>
      </tr>
    ))}
  </tbody>
</table>
```

#### 4. Status Bar with Freshness Indicator

```javascript
const isFresh = last_synced && (new Date() - new Date(last_synced)) < 3600000;  // < 1 hour

<div className="status-bar">
  <span className={isFresh ? 'fresh' : 'stale'}>
    {isFresh ? '✓ Fresh' : '⚠ Cached'}
    {' · '}
    Last synced: {last_synced ? formatTime(last_synced) : 'Never'}
  </span>
  <span className="stats">
    {openCount} open {openCount === 1 ? 'position' : 'positions'}
    {closedCount > 0 && ` · ${closedCount} closed`}
  </span>
  <button onClick={handleRefresh} disabled={refreshing}>
    {refreshing ? 'Syncing...' : 'Refresh'}
  </button>
</div>
```

---

## Backend Implementation (main.py)

### Load Cached Positions from DB

```python
from fastapi import Depends, HTTPException, status
from functools import lru_cache

@lru_cache(maxsize=100)
def get_current_user(request: Request) -> str:
    """Extract and validate user session. Returns account_id or raises 401."""
    # Check for session cookie or Authorization header
    session_id = request.cookies.get('session_id')
    if not session_id:
        auth_header = request.headers.get('Authorization', '')
        if auth_header.startswith('Bearer '):
            session_id = auth_header[7:]
        else:
            raise HTTPException(status_code=401, detail="Not authenticated")
    
    # Validate session (check against IB Gateway or session store)
    account_id = validate_session(session_id)
    if not account_id:
        raise HTTPException(status_code=401, detail="Invalid or expired session")
    
    return account_id

def user_owns_account(user_account_id: str, requested_account_id: str):
    """Verify the user has access to this account."""
    # Simple case: user's account must match requested account
    return user_account_id == requested_account_id

@app.get("/api/account/{id}/positions/cached")
async def get_cached_positions(id: str, request: Request):
    """Load positions from SQLite DB (cached/offline data)."""
    try:
        user_account = get_current_user(request)
    except HTTPException:
        raise HTTPException(status_code=401, detail="Not authenticated")
    
    # Verify user owns this account
    if not user_owns_account(user_account, id):
        raise HTTPException(status_code=403, detail="No access to this account")
    
    db = get_db()
    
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
    
    # Get closed positions count (for UI info only)
    closed_count = db.execute(
        "SELECT COUNT(*) as count FROM positions WHERE account_id = ? AND is_closed = 1",
        (id,)
    ).fetchone()['count']
    
    last_sync = account['last_sync']
    is_fresh = False
    if last_sync:
        last_sync_time = datetime.fromisoformat(last_sync)
        is_fresh = (datetime.utcnow() - last_sync_time).total_seconds() < 3600  # < 1 hour
    
    return {
        "positions": [dict(p) for p in open_positions],
        "last_synced": last_sync,
        "is_fresh": is_fresh,
        "open_count": len(open_positions),
        "closed_count": closed_count
    }
```

### Refresh & Reconcile with IB

```python
async def fetch_ib_positions(account_id: str) -> list:
    """
    Fetch positions from IB Gateway.
    Raises HTTPException(401) if IB session expired.
    Raises HTTPException(503) if Gateway unreachable.
    """
    try:
        async with httpx.AsyncClient(verify=False, timeout=10.0) as client:
            resp = await client.get(
                f'https://localhost:5000/v1/api/account/{account_id}/positions',
                headers={'Accept': 'application/json'}
            )
            if resp.status_code == 401:
                raise HTTPException(status_code=401, detail="IB session expired")
            resp.raise_for_status()
            return resp.json()['positions']
    except httpx.TimeoutException:
        raise HTTPException(status_code=503, detail="IB Gateway timeout")
    except httpx.RequestError:
        raise HTTPException(status_code=503, detail="IB Gateway unreachable")

@app.post("/api/account/{id}/refresh")
async def refresh_positions(id: str, request: Request, full_history: bool = False):
    """
    Reconcile DB with IB Gateway. Atomic operation: either all changes succeed or none.
    Uses per-account lock to prevent concurrent refreshes.
    Returns 409 Conflict if sync already in progress.
    """
    # Verify authentication
    try:
        user_account = get_current_user(request)
    except HTTPException:
        raise HTTPException(status_code=401, detail="Not authenticated")
    
    if not user_owns_account(user_account, id):
        raise HTTPException(status_code=403, detail="No access to this account")
    
    # Acquire per-account lock (prevents concurrent syncs)
    lock = get_sync_lock(id)
    if not lock.acquire(blocking=False):
        raise HTTPException(status_code=409, detail="Sync already in progress for this account")
    
    try:
        db = get_db()
        
        # Fetch from IB (may raise 401 or 503)
        ib_positions = await fetch_ib_positions(id)
        
        # Fetch current DB state
        db_positions = db.execute(
            "SELECT * FROM positions WHERE account_id = ? AND is_closed = 0", (id,)
        ).fetchall()
        
        # Reconcile using helper function
        counts, error = reconcile_positions(db_positions, ib_positions, id, db)
        
        if error:
            raise HTTPException(status_code=500, detail=f"Sync failed: {error}")
        
        # Fetch updated positions for response
        query = "SELECT * FROM positions WHERE account_id = ?"
        params = [id]
        
        if not full_history:
            query += " AND is_closed = 0"
        
        query += " ORDER BY symbol ASC"
        
        updated_positions = db.execute(query, params).fetchall()
        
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
```

---

## Database Initialization

### Setup Script (init_db.py)

```python
import sqlite3

def init_db(db_path='ib_positions.db'):
    db = sqlite3.connect(db_path)
    db.row_factory = sqlite3.Row
    
    db.execute("""
        CREATE TABLE IF NOT EXISTS accounts (
            id INTEGER PRIMARY KEY,
            account_id TEXT UNIQUE NOT NULL,
            account_name TEXT,
            is_default BOOLEAN DEFAULT 0,
            last_sync TIMESTAMP,
            created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
        )
    """)
    
    db.execute("""
        CREATE TABLE IF NOT EXISTS positions (
            id INTEGER PRIMARY KEY,
            conid INTEGER UNIQUE NOT NULL,
            symbol TEXT NOT NULL,
            type TEXT NOT NULL,
            quantity REAL NOT NULL,                -- REAL for fractional shares
            avg_price REAL,                        -- Entry price (cost basis)
            current_price REAL,
            market_value REAL,
            pnl REAL,
            pnl_pct REAL,
            delta REAL,                            -- Options only; NULL for stocks
            gamma REAL,                            -- Options only; NULL for stocks
            theta REAL,                            -- Options only; NULL for stocks
            vega REAL,                             -- Options only; NULL for stocks
            iv REAL,                               -- Options only; NULL for stocks
            expiry_date TEXT,                      -- Options only; NULL for stocks
            underlying_symbol TEXT,                -- Options only; NULL for stocks
            underlying_conid INTEGER,              -- Options only; NULL for stocks
            account_id TEXT NOT NULL,
            is_closed BOOLEAN DEFAULT 0,           -- Soft-delete: 1 if closed in IB
            closed_at TIMESTAMP,                   -- When position was closed
            synced_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
            created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
            updated_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
            FOREIGN KEY (account_id) REFERENCES accounts(account_id)
        )
    """)
    
    db.execute("CREATE INDEX IF NOT EXISTS idx_conid ON positions(conid)")
    db.execute("CREATE INDEX IF NOT EXISTS idx_account_id ON positions(account_id)")
    db.execute("CREATE INDEX IF NOT EXISTS idx_is_closed ON positions(is_closed)")
    
    db.commit()
    db.close()

if __name__ == "__main__":
    init_db()
    print("Database initialized.")
```

---

## Key Features

### ✅ Offline-First
- App loads and displays positions immediately from SQLite
- No spinner, no waiting for IB connection
- Graceful degradation when IB unavailable

### ✅ Smart Sync
- **Add**: New positions from IB inserted into DB
- **Update**: Existing positions refresh prices, Greeks, P&L
- **Delete**: Positions closed in IB removed from DB
- Reconciliation by contract ID (conid)

### ✅ Login Flow
- If IB session expired, refresh redirects to `https://localhost:5000/login`
- User logs in, returns to app, refresh completes

### ✅ Transparent Status
- "Synced" vs "Offline" badge
- Shows last sync timestamp
- Sync summary toast: "+2 added, 15 updated, 1 removed"

### ✅ Data Integrity
- conid is the unique key across DB and IB
- Synced_at timestamp tracks freshness
- Account-scoped positions (multiple accounts supported)

---

## Edge Cases & Error Handling

| Scenario | Handling |
|---|---|
| Position quantity changed | UPDATE: new qty, avg_price (if provided), market_value, P&L |
| Price updated but Greeks old | UPDATE on next refresh; timestamp shows freshness |
| User offline during refresh | Error toast (500/503), DB unchanged, user can retry |
| IB login expired | Return 401 from /refresh; frontend shows modal + opens login in new tab |
| IB Gateway unreachable | Return 503 from /refresh; user sees "Gateway unavailable" error |
| Concurrent refresh requests | Return 409 Conflict; user instructed to retry in 5 seconds |
| Position closed in IB | Soft-delete: set is_closed=1, closed_at=NOW(); retain for history |
| New position opened in IB | INSERT into positions with is_closed=0 |
| Fractional shares (e.g., 10.5) | Stored as REAL quantity; no rounding loss |
| Greeks missing for stock | Query returns NULL; UI displays "—" |
| IV for non-option position | NULL; UI displays "—" |
| avg_price missing from IB | INSERT with NULL; frontend shows "—" if not available |
| Sync partially fails | Transaction rollback; no half-committed state; user retries |
| Multiple accounts | Account-scoped queries; concurrent syncs use per-account lock |

---

## Account Management

### Account Creation Flow

Accounts are created on-demand when first accessed:

```python
@app.post("/api/account/{id}/initialize")
async def initialize_account(id: str, request: Request):
    """Create account record if it doesn't exist."""
    user_account = get_current_user(request)
    if not user_owns_account(user_account, id):
        raise HTTPException(status_code=403, detail="Cannot initialize this account")
    
    db = get_db()
    db.execute("""
        INSERT OR IGNORE INTO accounts (account_id, account_name, last_sync)
        VALUES (?, ?, NULL)
    """, (id, id))
    db.commit()
    
    return {"account_id": id, "initialized": True}
```

Call this endpoint before first refresh:
- Frontend detects 404 from `/api/account/{id}/positions/cached`
- Calls `POST /api/account/{id}/initialize`
- Then proceeds with normal load/refresh flow

---

## Schema Evolution & Migrations

### If Schema Changes After Initial Release

To add a new column to `positions`:

```python
# migration_001_add_cost_basis.py
def migrate():
    db = get_db()
    db.execute("ALTER TABLE positions ADD COLUMN cost_basis REAL")
    db.commit()

# Run before first use in main.py
on_startup(migrate)
```

### Backward Compatibility

- New columns should be nullable or have defaults
- Avoid renaming or removing columns
- Use views for schema versioning if needed
- Document migration instructions in release notes

---

## Monitoring & Logging

Add logging to track sync health:

```python
import logging
logger = logging.getLogger(__name__)

def reconcile_positions(db_positions, ib_positions, account_id, db):
    logger.info(f"Starting sync for account {account_id}: {len(db_positions)} in DB, {len(ib_positions)} in IB")
    
    # ... reconciliation code ...
    
    logger.info(f"Sync completed for {account_id}: +{counts['added']} added, {counts['updated']} updated, {counts['removed']} removed")
    return counts, error
```

Monitor these metrics:
- **Sync duration** — How long does reconciliation take?
- **Add/update/remove counts** — Are there unexpected patterns?
- **Error rate** — How often do syncs fail? Why?
- **401 frequency** — Are IB sessions expiring frequently?
- **409 frequency** — Are users triggering concurrent syncs?

---

## File Structure

```
IB_Connector/
├── main.py                  # FastAPI + DB endpoints
├── init_db.py              # SQLite schema initialization
├── ib_positions.db         # SQLite database (git-ignored)
├── App.jsx                 # React app (offline-first UI)
├── design/
│   └── offline-first-sync.md  # This file
└── ...
```

---

## Implementation Checklist

### Phase 1: Backend Infrastructure
- [ ] Create `init_db.py` with SQLite schema (positions + accounts tables)
- [ ] Add import of `init_db` to `main.py` startup; call `init_db()` once
- [ ] Implement `get_current_user()` and `user_owns_account()` auth helpers
- [ ] Implement `normalize_ib_position()` field mapper
- [ ] Implement `reconcile_positions()` with transaction wrapping + soft-delete
- [ ] Implement `get_sync_lock()` for per-account concurrency control
- [ ] Implement `fetch_ib_positions()` with error handling (401/503)

### Phase 2: Backend Endpoints
- [ ] `GET /api/account/{id}/positions/cached` — Auth, DB read, return open + closed counts
- [ ] `POST /api/account/{id}/refresh` — Auth, lock, sync, transaction, return counts
- [ ] `POST /api/account/{id}/initialize` — Create account record
- [ ] `GET /api/ib/status` — Check IB session status (no auth required)

### Phase 3: Frontend State & Hooks
- [ ] Add state: `positions`, `lastSynced`, `isFresh`, `openCount`, `closedCount`, `isRefreshing`
- [ ] Implement `useEffect` for on-mount load from `/api/account/{id}/positions/cached`
- [ ] Implement `handleRefresh()` with 401/409 error handling and login flow
- [ ] Implement `sessionStorage` flag for detecting return from IB login
- [ ] Add auto-retry after detecting IB login completion

### Phase 4: Frontend UI
- [ ] Update position table to filter `is_closed = 0`
- [ ] Show Greeks ("—") only for options, ("—") for stocks
- [ ] Update status bar: "✓ Fresh" vs "⚠ Cached" + last sync time
- [ ] Add position counts: "5 open · 2 closed"
- [ ] Add modal for login prompt when 401 returned
- [ ] Add toast notifications for sync success/failure

### Phase 5: Testing
- [ ] **Offline test**: Disable IB Gateway; verify app loads from DB with "⚠ Cached" badge
- [ ] **Sync test**: Add new position in IB; refresh; verify it appears
- [ ] **Update test**: Change price in IB; refresh; verify P&L updates
- [ ] **Close test**: Close position in IB; refresh; verify it's marked closed (not deleted)
- [ ] **Login test**: Let IB session expire; click refresh; verify 401 → modal → login → auto-retry
- [ ] **Concurrent test**: Trigger refresh from 2 tabs; verify second gets 409 Conflict
- [ ] **Fractional test**: Verify positions with qty=10.5 are stored correctly (not rounded)

### Phase 6: Documentation & Monitoring
- [ ] Add logging for sync duration, counts, errors
- [ ] Document account creation flow
- [ ] Add migration guide for schema changes
- [ ] Update CLAUDE.md with architecture changes

---

## Critical Success Criteria

✅ **Data Integrity**: No data loss on position closure; soft-delete preserves history  
✅ **Concurrency**: No race conditions; per-account locks prevent concurrent syncs  
✅ **Auth**: All endpoints require session; no leaking account data  
✅ **Offline-First**: App loads and displays within 100ms (no IB required)  
✅ **Login Flow**: 401 shows modal; user logs in; sync auto-retries (no manual click needed)  
✅ **Fractional Shares**: 10.5 shares stored correctly (REAL, not INTEGER)  
✅ **Transaction Safety**: Sync either fully succeeds or fully rolls back (no partial state)
