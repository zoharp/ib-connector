# Offline-First IB Dashboard — Design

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
  quantity INTEGER NOT NULL,             -- Position size
  avg_price REAL,                        -- Average entry price
  current_price REAL,                    -- Last known price
  market_value REAL,                     -- quantity × current_price
  pnl REAL,                              -- Unrealized P&L
  pnl_pct REAL,                          -- P&L as percentage
  delta REAL,                            -- For options
  gamma REAL,                            -- For options
  theta REAL,                            -- For options
  vega REAL,                             -- For options
  iv REAL,                               -- Implied Volatility (%)
  expiry_date TEXT,                      -- For options (YYYY-MM-DD)
  underlying_symbol TEXT,                -- For options
  underlying_conid INTEGER,              -- For options
  account_id TEXT NOT NULL,              -- Account this belongs to
  synced_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
  created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
  updated_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
);

CREATE INDEX idx_conid ON positions(conid);
CREATE INDEX idx_account_id ON positions(account_id);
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
# Pseudo-code for sync
def reconcile_positions(db_positions, ib_positions, account_id):
    db_conids = {p['conid'] for p in db_positions}
    ib_conids = {p['conid'] for p in ib_positions}
    
    # Update existing + add new
    for ib_pos in ib_positions:
        conid = ib_pos['conid']
        if conid in db_conids:
            # UPDATE: price, greeks, pnl, iv
            update_position(conid, ib_pos)
        else:
            # INSERT: new position from IB
            insert_position(conid, ib_pos, account_id)
    
    # Remove positions no longer in IB
    for db_pos in db_positions:
        if db_pos['conid'] not in ib_conids:
            delete_position(db_pos['conid'], account_id)
    
    # Update sync timestamp
    update_account_last_sync(account_id, now)
```

---

## Backend Endpoints

### Load from DB

```
GET /api/account/{id}/positions/cached
Response: {
  "positions": [...],
  "last_synced": "2026-06-04T14:32:00Z",
  "synced": true  // true if <1 hour old
}
```

### Refresh (Reconcile with IB)

```
POST /api/account/{id}/refresh
Response: {
  "added": 2,
  "updated": 15,
  "removed": 1,
  "positions": [...],  // Updated list from DB
  "last_synced": "2026-06-04T14:35:12Z",
  "ib_connected": true
}
```

### Check IB Connection

```
GET /api/ib/status
Response: {
  "authenticated": true|false,
  "account": "DU123456",
  "needs_login": true|false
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

#### 2. Refresh Button: Check IB → Reconcile

```javascript
const handleRefresh = async () => {
  setRefreshing(true);
  try {
    // Check IB status
    const statusResp = await fetch('/api/ib/status');
    const { authenticated, needs_login } = await statusResp.json();
    
    if (!authenticated || needs_login) {
      // Activate login (redirect to IB Gateway)
      window.location.href = 'https://localhost:5000/v1/api/auth/login';
      return;
    }
    
    // Reconcile with IB
    const syncResp = await fetch(`/api/account/${accountId}/refresh`, {
      method: 'POST'
    });
    const { positions, added, updated, removed, last_synced } = await syncResp.json();
    
    setPositions(positions);
    setLastSynced(last_synced);
    setSyncedFromIB(true);
    
    // Toast notification
    showToast(`Synced: +${added} added, ${updated} updated, ${removed} removed`);
  } catch (error) {
    showToast(`Sync failed: ${error.message}`, 'error');
  } finally {
    setRefreshing(false);
  }
};
```

#### 3. Position Table Schema

```javascript
// Each row keyed by conid
<table>
  <thead>
    <tr>
      <th>Symbol</th>
      <th>Type</th>
      <th>Qty</th>
      <th>Avg Price</th>
      <th>Current</th>
      <th>Market Value</th>
      <th>P&L</th>
      <th>Greeks (Δ Γ Θ Ν)</th>
      <th>IV</th>
    </tr>
  </thead>
  <tbody>
    {positions.map(pos => (
      <tr key={pos.conid}>
        <td>{pos.symbol}</td>
        <td>{pos.type}</td>
        <td>{pos.quantity}</td>
        <td>${pos.avg_price.toFixed(2)}</td>
        <td>${pos.current_price.toFixed(2)}</td>
        <td>${pos.market_value.toFixed(2)}</td>
        <td className={pos.pnl >= 0 ? 'green' : 'red'}>
          ${pos.pnl.toFixed(2)} ({pos.pnl_pct.toFixed(1)}%)
        </td>
        <td>{pos.delta} {pos.gamma} {pos.theta} {pos.vega}</td>
        <td>{pos.iv}%</td>
      </tr>
    ))}
  </tbody>
</table>
```

#### 4. Status Bar

```javascript
<div className="status-bar">
  <span className={syncedFromIB ? 'synced' : 'stale'}>
    {syncedFromIB ? '✓ Synced' : '⚠ Offline'} · {formatTime(last_synced)}
  </span>
  <button onClick={handleRefresh} disabled={refreshing}>
    {refreshing ? 'Refreshing...' : 'Refresh'}
  </button>
</div>
```

---

## Backend Implementation (main.py)

### Load Cached Positions

```python
@app.get("/api/account/{id}/positions/cached")
async def get_cached_positions(id: str):
    """Load positions from SQLite DB."""
    db = get_db()
    positions = db.execute(
        "SELECT * FROM positions WHERE account_id = ?", (id,)
    ).fetchall()
    last_sync = db.execute(
        "SELECT last_sync FROM accounts WHERE account_id = ?", (id,)
    ).fetchone()['last_sync']
    
    now = datetime.utcnow()
    synced = (now - parse(last_sync)).seconds < 3600  # True if < 1h old
    
    return {
        "positions": [dict(p) for p in positions],
        "last_synced": last_sync,
        "synced": synced
    }
```

### Refresh (Reconcile with IB)

```python
@app.post("/api/account/{id}/refresh")
async def refresh_positions(id: str):
    """Reconcile DB with IB Gateway."""
    db = get_db()
    
    # Check IB auth
    ib_status = await check_ib_auth()
    if not ib_status['authenticated']:
        raise HTTPException(status_code=401, detail="IB not authenticated")
    
    # Fetch from IB
    ib_positions = await fetch_ib_positions(id)
    ib_conids = {p['conid'] for p in ib_positions}
    
    # Fetch from DB
    db_positions = db.execute(
        "SELECT * FROM positions WHERE account_id = ?", (id,)
    ).fetchall()
    db_conids = {int(p['conid']) for p in db_positions}
    
    # Reconcile
    added = 0
    updated = 0
    removed = 0
    
    # Update existing + add new
    for ib_pos in ib_positions:
        conid = ib_pos['conid']
        if conid in db_conids:
            db.execute("""
                UPDATE positions SET
                  quantity=?, current_price=?, market_value=?,
                  pnl=?, pnl_pct=?, delta=?, gamma=?, theta=?, vega=?,
                  iv=?, updated_at=CURRENT_TIMESTAMP, synced_at=CURRENT_TIMESTAMP
                WHERE conid=? AND account_id=?
            """, (ib_pos['qty'], ib_pos['price'], ib_pos['market_value'],
                  ib_pos['pnl'], ib_pos['pnl_pct'], ib_pos.get('delta'),
                  ib_pos.get('gamma'), ib_pos.get('theta'), ib_pos.get('vega'),
                  ib_pos.get('iv'), conid, id))
            updated += 1
        else:
            db.execute("""
                INSERT INTO positions
                (conid, symbol, type, quantity, current_price, market_value,
                 pnl, pnl_pct, delta, gamma, theta, vega, iv, account_id,
                 expiry_date, underlying_symbol, underlying_conid, synced_at)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, CURRENT_TIMESTAMP)
            """, (conid, ib_pos['symbol'], ib_pos['type'], ib_pos['qty'],
                  ib_pos['price'], ib_pos['market_value'], ib_pos['pnl'],
                  ib_pos['pnl_pct'], ib_pos.get('delta'), ib_pos.get('gamma'),
                  ib_pos.get('theta'), ib_pos.get('vega'), ib_pos.get('iv'),
                  id, ib_pos.get('expiry'), ib_pos.get('underlying'),
                  ib_pos.get('underlying_conid')))
            added += 1
    
    # Remove positions no longer in IB
    for db_pos in db_positions:
        if int(db_pos['conid']) not in ib_conids:
            db.execute(
                "DELETE FROM positions WHERE conid=? AND account_id=?",
                (db_pos['conid'], id)
            )
            removed += 1
    
    # Update account sync timestamp
    db.execute(
        "UPDATE accounts SET last_sync=CURRENT_TIMESTAMP WHERE account_id=?",
        (id,)
    )
    db.commit()
    
    # Return updated positions
    positions = db.execute(
        "SELECT * FROM positions WHERE account_id = ?", (id,)
    ).fetchall()
    
    return {
        "added": added,
        "updated": updated,
        "removed": removed,
        "positions": [dict(p) for p in positions],
        "last_synced": datetime.utcnow().isoformat(),
        "ib_connected": True
    }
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
            quantity INTEGER NOT NULL,
            avg_price REAL,
            current_price REAL,
            market_value REAL,
            pnl REAL,
            pnl_pct REAL,
            delta REAL,
            gamma REAL,
            theta REAL,
            vega REAL,
            iv REAL,
            expiry_date TEXT,
            underlying_symbol TEXT,
            underlying_conid INTEGER,
            account_id TEXT NOT NULL,
            synced_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
            created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
            updated_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
            FOREIGN KEY (account_id) REFERENCES accounts(account_id)
        )
    """)
    
    db.execute("CREATE INDEX IF NOT EXISTS idx_conid ON positions(conid)")
    db.execute("CREATE INDEX IF NOT EXISTS idx_account_id ON positions(account_id)")
    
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

## Edge Cases

| Scenario | Handling |
|---|---|
| Position quantity changed | UPDATE: new qty + new market value |
| Price updated | UPDATE: current_price, market_value, pnl, pnl_pct |
| Greeks expired (1 min old) | UPDATE on next refresh (frontend can show stale flag if needed) |
| User offline during refresh | Error toast, DB unchanged, next refresh retries |
| IB login expired | Redirect to gateway login, retry refresh |
| Position closed in IB | DELETE from DB |
| New position opened in IB | INSERT into DB |
| conid collision (rare) | Use conid as UNIQUE constraint; log as anomaly |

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

## Next Steps

1. **Create SQLite schema** via `init_db.py`
2. **Add DB endpoints** to `main.py`
3. **Update App.jsx** to load from DB on mount, refresh with reconciliation
4. **Test offline mode**: kill IB, verify DB positions still display
5. **Test refresh**: connect IB, verify reconciliation (add/update/delete)
