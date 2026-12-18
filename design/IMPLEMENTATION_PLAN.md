# Implementation Plan: Offline-First IB Dashboard

> **Status (reviewed 2026-10-09): executed — kept for history.** Steps 1–3 were carried out;
> the checklist below was never ticked. For where the code differs from this plan (no 403s,
> schema v2, the zero-position guard, `/api/accounts/local`), see the status note at the top of
> [offline-first-sync.md](offline-first-sync.md) and [CLAUDE.md](../CLAUDE.md).

## Executive Summary

Convert the IB Dashboard from SSE-first (live streaming) to **DB-first (offline)** architecture. Users load positions immediately from SQLite on app mount. A manual "Refresh" button syncs with IB Gateway, reconciles changes (add/update/soft-delete), and writes to DB. All changes are ACID-transactional.

**Timeline:** 3 focused steps (backend DB → backend endpoints → frontend UI)  
**Risk:** Low (separate new DB, backward-compatible endpoints, incremental frontend changes)  
**New Dependencies:** None (sqlite3 is stdlib)

---

## Architecture Overview

```
┌─────────────────────────────────────────────────────────┐
│                 React Frontend (App.jsx)                │
│  1. Load positions from DB on mount (offline-first)    │
│  2. Manual Refresh button → sync with IB, show toast   │
│  3. Status bar: "✓ Fresh" (< 1h) or "⚠ Cached"       │
└────────────────┬────────────────────────────────────────┘
                 │ (new endpoints)
        ┌────────▼─────────┐
        │  FastAPI Backend  │
        │   (main.py)       │
        └────────┬──────────┘
         ┌───────┴──────────┐
         │                  │
    ┌────▼─────────┐  ┌────▼──────────┐
    │ SQLite DB    │  │ IB Gateway    │
    │ (PRIMARY)    │  │ (on refresh)  │
    │ positions    │  │               │
    │ accounts     │  │               │
    └──────────────┘  └───────────────┘
```

---

## Data Model

### Positions Table (SQLite)

```sql
CREATE TABLE positions (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  conid INTEGER UNIQUE NOT NULL,        -- IB Contract ID — the unique key for reconciliation
  symbol TEXT NOT NULL,
  type TEXT NOT NULL,                    -- "STOCK", "OPTION", "ETF"
  quantity REAL NOT NULL,                -- REAL (not INTEGER) — supports fractional shares like 10.5
  avg_price REAL,                        -- Entry/average price (cost basis)
  current_price REAL,                    -- Last known price from IB
  market_value REAL,                     -- quantity × current_price
  pnl REAL,                              -- Unrealized P&L
  pnl_pct REAL,                          -- P&L as percentage
  delta REAL,                            -- Options only; NULL for stocks
  gamma REAL,                            -- Options only; NULL for stocks
  theta REAL,                            -- Options only; NULL for stocks
  vega REAL,                             -- Options only; NULL for stocks
  iv REAL,                               -- Implied Volatility (%) — options only
  expiry_date TEXT,                      -- For options (YYYY-MM-DD); NULL for stocks
  underlying_symbol TEXT,                -- For options only; NULL for stocks
  underlying_conid INTEGER,              -- For options only; NULL for stocks
  account_id TEXT NOT NULL,              -- Account this belongs to
  is_closed BOOLEAN DEFAULT 0,           -- Soft-delete: 1 = closed in IB (retained for history)
  closed_at TIMESTAMP,                   -- When position was closed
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
  account_id TEXT UNIQUE NOT NULL,
  account_name TEXT,
  last_sync TIMESTAMP,
  created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
);
```

### Database File

- **File:** `ib_positions.db` at project root (separate from existing `ib_cache.db`)
- **Lifecycle:** Created once at startup by `init_db.init_db()`
- **Existing Cache:** `ib_cache.db` is NOT migrated; users start fresh on first refresh (see Migration section)

---

## Step 1: Create Database Schema

### 1.1 Create `init_db.py` (new file at repo root)

```python
import sqlite3

def init_db(db_path='ib_positions.db'):
    """Create SQLite schema for offline-first positions DB."""
    db = sqlite3.connect(db_path)
    db.row_factory = sqlite3.Row
    
    db.execute("""
        CREATE TABLE IF NOT EXISTS accounts (
            id INTEGER PRIMARY KEY,
            account_id TEXT UNIQUE NOT NULL,
            account_name TEXT,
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
            quantity REAL NOT NULL,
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
            is_closed BOOLEAN DEFAULT 0,
            closed_at TIMESTAMP,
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
    print("Database initialized: ib_positions.db")
```

### 1.2 Integration into main.py

**At the top of `main.py` (after imports, around line 18):**

```python
import sqlite3
from datetime import datetime
import threading
from init_db import init_db as init_positions_db

# Database configuration
DB_PATH = 'ib_positions.db'

# Initialize DB at module load (one-time, idempotent)
init_positions_db(DB_PATH)

def get_db():
    """Get SQLite connection with Row factory."""
    db = sqlite3.connect(DB_PATH)
    db.row_factory = sqlite3.Row
    return db
```

**NOTE:** Keep the existing `init_db()` function for `ib_cache.db` (lines 22-46). It remains untouched for backward compatibility with SSE stream.

---

## Step 2: Backend Endpoints & Reconciliation Logic

### 2.1 Add Helper Functions

**After the `get_db()` function, add these helpers:**

#### normalize_ib_position(ib_pos)

```python
def normalize_ib_position(ib_pos):
    """Map IB Gateway response fields to DB column names."""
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
```

#### Per-Account Sync Locking

```python
# Per-account sync lock to prevent concurrent refreshes
sync_locks: dict[str, threading.Lock] = {}

def get_sync_lock(account_id: str) -> threading.Lock:
    """Get or create a per-account lock for sync operations."""
    if account_id not in sync_locks:
        sync_locks[account_id] = threading.Lock()
    return sync_locks[account_id]
```

#### reconcile_positions(db_positions, ib_positions, account_id, db)

```python
def reconcile_positions(db_positions, ib_positions, account_id, db):
    """
    Reconcile DB with IB. Uses ACID transaction to ensure consistency.
    Soft-deletes closed positions instead of hard-deleting them.
    
    Returns: (counts_dict, error_str_or_None)
    counts_dict: {'added': int, 'updated': int, 'removed': int}
    """
    db_conids = {int(p['conid']) for p in db_positions if not p['is_closed']}
    ib_conids = {p['conid'] for p in ib_positions}
    
    counts = {'added': 0, 'updated': 0, 'removed': 0}
    
    try:
        db.execute("BEGIN EXCLUSIVE TRANSACTION")
        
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
        logging.error(f"Sync failed for account {account_id}: {str(e)}")
        return None, str(e)  # Failure, no changes applied
```

### 2.2 Add New Endpoints

**Add these endpoints to `main.py` (after existing endpoints, around line 360):**

#### GET /api/account/{id}/positions/cached

```python
@app.get("/api/account/{id}/positions/cached")
async def get_cached_positions(id: str):
    """Load positions from SQLite DB (cached/offline data)."""
    try:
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
        logging.error(f"Failed to load cached positions for {id}: {str(e)}")
        raise HTTPException(status_code=500, detail="Failed to load positions")
```

#### POST /api/account/{id}/refresh

```python
@app.post("/api/account/{id}/refresh")
async def refresh_positions(id: str, full_history: bool = False):
    """
    Reconcile DB with IB Gateway. Atomic operation: either all changes succeed or none.
    Uses per-account lock to prevent concurrent refreshes.
    """
    # Acquire per-account lock (prevents concurrent syncs)
    lock = get_sync_lock(id)
    if not lock.acquire(blocking=False):
        raise HTTPException(status_code=409, detail="Sync already in progress for this account")
    
    try:
        db = get_db()
        
        # Fetch from IB (reuse existing function)
        try:
            ib_positions = await fetch_positions_with_greeks(id)
        except HTTPException as e:
            if e.status_code == 401:
                raise HTTPException(status_code=401, detail="IB session expired")
            raise HTTPException(status_code=503, detail="IB Gateway unavailable")
        
        # Fetch current DB state (open positions only)
        db_positions = db.execute(
            "SELECT * FROM positions WHERE account_id = ? AND is_closed = 0", (id,)
        ).fetchall()
        
        # Reconcile using transaction wrapper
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
        
        logging.info(f"Sync completed for {id}: +{counts['added']} added, {counts['updated']} updated, {counts['removed']} removed")
        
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

#### POST /api/account/{id}/initialize

```python
@app.post("/api/account/{id}/initialize")
async def initialize_account(id: str):
    """Create account record if it doesn't exist."""
    db = get_db()
    db.execute(
        "INSERT OR IGNORE INTO accounts (account_id, account_name) VALUES (?, ?)",
        (id, id)
    )
    db.commit()
    
    return {"account_id": id, "initialized": True}
```

#### GET /api/ib/status

```python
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
        logging.error(f"IB status check failed: {str(e)}")
        return {
            "authenticated": False,
            "account": None,
            "needs_login": True
        }
```

### 2.3 Keep Existing Endpoints Intact

All existing endpoints remain unchanged:
- `GET /api/auth/status`
- `POST /api/auth/tickle`
- `GET /api/accounts`
- `GET /api/account/{account_id}/positions`
- `GET /api/account/{account_id}/pnl`
- `GET /api/account/{account_id}/trades`
- `GET /api/greeks/{conid}`
- `GET /api/stream/{account_id}` (SSE still works)
- `GET /health`

---

## Step 3: Frontend UI & User Interaction

### 3.1 Add Modal & Toast Components (Step 3a)

**In `App.jsx`, at the top of the `App()` function, add state:**

```javascript
// Modal and toast state
const [modalVisible, setModalVisible] = useState(false);
const [modalContent, setModalContent] = useState(null);
const [toast, setToast] = useState(null);

// Helper functions
function showModal(title, message, { buttons = [] } = {}) {
  setModalContent({ title, message, buttons });
  setModalVisible(true);
}

function showToast(message, type = 'info') {
  setToast({ message, type });
  setTimeout(() => setToast(null), 4000);  // Auto-dismiss after 4s
}
```

**In JSX (at the end of App's return, before closing `</div>`):**

```javascript
{/* Modal overlay */}
{modalVisible && (
  <div className="modal-overlay" onClick={() => setModalVisible(false)}>
    <div className="modal">
      <h2>{modalContent?.title}</h2>
      <p>{modalContent?.message}</p>
      <div className="modal-buttons">
        {modalContent?.buttons?.map((btn, i) => (
          <button key={i} onClick={() => { btn.onClick?.(); setModalVisible(false); }}>
            {btn.label}
          </button>
        ))}
      </div>
    </div>
  </div>
)}

{/* Toast notification */}
{toast && (
  <div className={`toast toast-${toast.type}`}>
    {toast.message}
  </div>
)}
```

**Add CSS (in `<style>` tag in App.jsx or external CSS file):**

```css
.modal-overlay {
  position: fixed;
  top: 0;
  left: 0;
  right: 0;
  bottom: 0;
  background: rgba(0, 0, 0, 0.5);
  display: flex;
  align-items: center;
  justify-content: center;
  z-index: 1000;
}

.modal {
  background: var(--bg-color, #1e1e1e);
  border: 1px solid var(--border-color, #333);
  border-radius: 8px;
  padding: 20px;
  max-width: 400px;
  box-shadow: 0 4px 6px rgba(0, 0, 0, 0.3);
}

.modal h2 {
  margin: 0 0 10px 0;
  font-size: 18px;
}

.modal p {
  margin: 0 0 15px 0;
  font-size: 14px;
  color: var(--text-secondary, #aaa);
}

.modal-buttons {
  display: flex;
  gap: 10px;
  justify-content: flex-end;
}

.modal-buttons button {
  padding: 8px 16px;
  border-radius: 4px;
  border: 1px solid var(--border-color, #333);
  background: var(--btn-bg, #2a2a2a);
  color: var(--text-color, #fff);
  cursor: pointer;
  font-size: 14px;
}

.modal-buttons button:hover {
  background: var(--btn-hover-bg, #3a3a3a);
}

.toast {
  position: fixed;
  bottom: 20px;
  right: 20px;
  padding: 12px 16px;
  border-radius: 4px;
  font-size: 14px;
  z-index: 999;
  animation: slideIn 0.3s ease-in-out;
}

.toast-success {
  background: #4caf50;
  color: white;
}

.toast-error {
  background: #f44336;
  color: white;
}

.toast-warning {
  background: #ff9800;
  color: white;
}

.toast-info {
  background: #2196f3;
  color: white;
}

@keyframes slideIn {
  from {
    transform: translateX(100%);
    opacity: 0;
  }
  to {
    transform: translateX(0);
    opacity: 1;
  }
}
```

### 3.2 Add Sync State Variables (Step 3b)

**Add to the state in `App()` (around line 549):**

```javascript
// Sync/offline-first state
const [lastSynced, setLastSynced] = useState(null);
const [isFresh, setIsFresh] = useState(false);
const [openCount, setOpenCount] = useState(0);
const [closedCount, setClosedCount] = useState(0);
const [refreshing, setRefreshing] = useState(false);
```

### 3.3 Load from DB on Mount (Step 3c)

**Modify the `init()` function (lines 567-612). After line 600 where `setSelectedAccount()` is called, add:**

```javascript
// Load from DB first (offline-first)
try {
  const accountId = accts[0].accountId;
  setSelectedAccount(accountId);
  
  const cached = await fetch(`${API}/account/${accountId}/positions/cached`);
  if (cached.ok) {
    const data = await cached.json();
    setPositions(data.positions || []);
    setLastSynced(data.last_synced);
    setIsFresh(data.is_fresh);
    setOpenCount(data.open_count);
    setClosedCount(data.closed_count);
  }
} catch (e) {
  console.warn('Could not load cached positions:', e);
  // Fall back to empty state; SSE or refresh will populate
}
```

### 3.4 Add handleRefresh() Function (Step 3d)

**Add after the `refreshStream()` function (around line 648):**

```javascript
const handleRefresh = useCallback(async () => {
  setRefreshing(true);
  try {
    const syncResp = await fetch(`${API}/account/${selectedAccount}/refresh`, {
      method: 'POST',
      credentials: 'include'
    });
    
    // IB session expired — show login modal
    if (syncResp.status === 401) {
      showModal(
        'IB Session Expired',
        'Please log in to Interactive Brokers to continue.',
        {
          buttons: [
            {
              label: 'Open Gateway Login',
              onClick: () => {
                window.open('https://localhost:5000/v1/api/auth/login', 'ib_login', 'width=600,height=700');
                sessionStorage.setItem('ib_login_pending', 'true');
              }
            },
            { label: 'Cancel', onClick: () => {} }
          ]
        }
      );
      return;
    }
    
    // Sync in progress — retry after delay
    if (syncResp.status === 409) {
      showToast('Sync in progress. Retrying...', 'info');
      setTimeout(handleRefresh, 2000);
      return;
    }
    
    // Account not found
    if (syncResp.status === 404) {
      showToast('Account not found. Please refresh the page.', 'error');
      return;
    }
    
    // Permission denied
    if (syncResp.status === 403) {
      showToast('You do not have access to this account.', 'error');
      return;
    }
    
    // Sync failed (transaction rolled back)
    if (syncResp.status === 500) {
      const err = await syncResp.json();
      showToast(`Sync failed: ${err.detail}. No changes applied. Please try again.`, 'error');
      return;
    }
    
    // IB Gateway unavailable
    if (syncResp.status === 503) {
      showToast('IB Gateway unavailable. Using cached data.', 'warning');
      return;
    }
    
    // Other errors
    if (!syncResp.ok) {
      throw new Error(`Sync failed: ${syncResp.statusText}`);
    }
    
    // Success: update UI
    const { positions, added, updated, removed, last_synced } = await syncResp.json();
    
    setPositions(positions || []);
    setLastSynced(last_synced);
    setIsFresh(true);
    
    // Clear login pending flag
    sessionStorage.removeItem('ib_login_pending');
    
    // Toast notification
    showToast(`Synced: +${added} added, ${updated} updated, ${removed} removed`, 'success');
    
  } catch (error) {
    showToast(`Sync failed: ${error.message}`, 'error');
  } finally {
    setRefreshing(false);
  }
}, [selectedAccount, API]);
```

### 3.5 Auto-Retry After IB Login (Step 3e)

**In the existing `useEffect(() => { init(); }, [])` hook (around line 656), add at the end:**

```javascript
// Auto-retry refresh if user just returned from IB login
if (sessionStorage.getItem('ib_login_pending') === 'true') {
  sessionStorage.removeItem('ib_login_pending');
  handleRefresh();
}
```

### 3.6 Update Status Bar (Step 3f)

**Find the status bar section in JSX (around line 780+) and replace or augment with:**

```javascript
{/* Status bar with freshness indicator */}
<div className="status-bar">
  <span className={isFresh ? 'fresh' : 'stale'}>
    {isFresh ? '✓ Fresh' : '⚠ Cached'}
    {' · '}
    Last synced: {lastSynced ? new Date(lastSynced).toLocaleTimeString() : 'Never'}
  </span>
  <span className="stats">
    {openCount} open {openCount === 1 ? 'position' : 'positions'}
    {closedCount > 0 && ` · ${closedCount} closed`}
  </span>
  <button onClick={handleRefresh} disabled={refreshing || !authenticated} className="btn-refresh">
    {refreshing ? 'Syncing...' : 'Refresh'}
  </button>
</div>
```

**Add CSS for status bar:**

```css
.status-bar {
  display: flex;
  align-items: center;
  justify-content: space-between;
  padding: 12px 16px;
  border-top: 1px solid var(--border-color, #333);
  background: var(--bg-color, #1e1e1e);
  font-size: 13px;
}

.status-bar .fresh {
  color: #4caf50;
  font-weight: 500;
}

.status-bar .stale {
  color: #ff9800;
  font-weight: 500;
}

.status-bar .stats {
  color: var(--text-secondary, #aaa);
  font-size: 12px;
}

.btn-refresh {
  padding: 6px 12px;
  border-radius: 4px;
  border: 1px solid var(--border-color, #333);
  background: var(--btn-bg, #2a2a2a);
  color: var(--text-color, #fff);
  cursor: pointer;
  font-size: 13px;
  transition: background 0.2s;
}

.btn-refresh:hover:not(:disabled) {
  background: var(--btn-hover-bg, #3a3a3a);
}

.btn-refresh:disabled {
  opacity: 0.5;
  cursor: not-allowed;
}
```

### 3.7 Filter Closed Positions in Tables (Step 3g)

**In the `StocksTable` and `OptionsTable` components, filter positions before rendering:**

```javascript
// At the top of StocksTable component
const openPositions = positions.filter(p => !p.is_closed);

// Then render using openPositions instead of positions
// Example for StocksTable:
<table>
  <thead>
    {/* ... */}
  </thead>
  <tbody>
    {openPositions.map(pos => (
      <tr key={pos.conid}>
        {/* ... */}
      </tr>
    ))}
  </tbody>
</table>
```

Same pattern for `OptionsTable`.

### 3.8 Null-Safe Greeks/IV Display (Step 3h)

**In `OptionsTable`, ensure Greeks and IV display safely for NULL values:**

```javascript
// For Greeks row:
<td>
  {pos.type === 'OPTION' 
    ? `Δ${pos.delta?.toFixed(2) || '—'} Γ${pos.gamma?.toFixed(4) || '—'} Θ${pos.theta?.toFixed(2) || '—'} Ν${pos.vega?.toFixed(2) || '—'}`
    : '—'
  }
</td>

// For IV column:
<td>
  {pos.type === 'OPTION' ? `${pos.iv?.toFixed(1) || '—'}%` : '—'}
</td>
```

---

## Migration & Data Handling

### Starting Fresh

- **New users:** Empty `ib_positions.db` on first run. Positions populate after first refresh.
- **Existing users:** `ib_cache.db` is NOT automatically migrated. Users will see an empty dashboard until they click "Refresh" (which triggers the sync from IB and populates the new DB).
- **Decision:** Accept data loss on upgrade. Users must refresh to populate the new DB. This is acceptable because cached data is already stale; IB is the source of truth.

### Existing Cache

- `ib_cache.db` remains untouched and will be read by the SSE stream (for backward compatibility if users keep using live mode)
- Future: Can be deprecated and removed in a later release

---

## Testing Plan

Run tests in this order:

### Pre-Test Setup
```powershell
# 1. Initialize new DB
python init_db.py

# 2. Start backend
uvicorn main:app --reload --port 8000

# 3. Start frontend
npm run dev
```

### Manual Test Scenarios

| # | Scenario | Expected Result |
|---|---|---|
| 1 | Load app with IB disconnected | Positions load from DB immediately; "⚠ Cached" badge; no spinner |
| 2 | Click Refresh with IB connected | Toast: "+N added, N updated, N removed"; "✓ Fresh" badge |
| 3 | Close a position in IB, Refresh | Position disappears from table (soft-deleted, is_closed=1) |
| 4 | Open new position in IB, Refresh | New position appears in table immediately after sync |
| 5 | Let IB session expire, click Refresh | Modal appears: "IB Session Expired"; login button opens new tab; after login & return, click Refresh → auto-retry fires & syncs |
| 6 | Click Refresh twice rapidly | First click syncs normally; second click shows "Sync in progress. Retrying..."; retry fires after 2s |
| 7 | Fractional share position (qty=10.5) | Load from DB: qty displays as "10.50"; refresh: qty remains 10.5 (not rounded); state shows quantity === 10.5 |
| 8 | Open position in options | Greeks show: Δ0.50 Γ0.02 Θ-0.10 Ν0.05 IV 25.3% |
| 9 | Open position in stock | Greeks show: "—" (not applicable); IV shows: "—" |
| 10 | Async error during sync (network timeout) | Toast: "Sync failed: ..."; DB unchanged; user can retry |

---

## Rollback Strategy

### Phase 1 (Database)
- **Rollback:** Delete `ib_positions.db`, delete `init_db.py`, remove new DB init code from `main.py`
- **Impact:** Zero — old SSE-based flow still works with existing `ib_cache.db`

### Phase 2 (Backend)
- **Rollback:** Remove new endpoints (GET /cached, POST /refresh, POST /initialize, GET /ib/status), remove helper functions
- **Impact:** Frontend calls to these endpoints will fail with 404, but existing endpoints still work

### Phase 3 (Frontend)
- **Rollback:** Remove DB load from `init()`, remove `handleRefresh()`, remove status bar, remove modal/toast components, remove sync state
- **Impact:** App reverts to SSE-only mode; existing tables still render from SSE stream

**Rollback is safe at any stage and requires no data recovery.**

---

## Execution Checklist

- [ ] Create `init_db.py` with schema (accounts + positions tables)
- [ ] Add imports and DB initialization to `main.py` (DB_PATH constant, init_db call)
- [ ] Add helper functions: `normalize_ib_position()`, `get_sync_lock()`, `reconcile_positions()`
- [ ] Add 4 new endpoints: GET /cached, POST /refresh, POST /initialize, GET /ib/status
- [ ] Add modal & toast components and helpers in App.jsx
- [ ] Add sync state variables (lastSynced, isFresh, openCount, closedCount, refreshing)
- [ ] Modify `init()` to load from DB after auth succeeds
- [ ] Add `handleRefresh()` with useCallback and error handling (401/404/403/409/500/503)
- [ ] Add auto-retry after IB login via sessionStorage flag
- [ ] Update status bar with Fresh/Cached badge and position counts
- [ ] Filter closed positions in StocksTable and OptionsTable
- [ ] Add null-safe Greek/IV display in OptionsTable
- [ ] Add CSS for modal, toast, status bar
- [ ] Test all 10 scenarios
- [ ] Verify rollback at each phase works

---

## Summary

| Aspect | Details |
|---|---|
| **New Files** | `init_db.py` |
| **Modified Files** | `main.py`, `App.jsx` |
| **Database** | `ib_positions.db` (separate, new schema) |
| **Endpoints Added** | 4 (GET /cached, POST /refresh, POST /initialize, GET /ib/status) |
| **Endpoints Kept** | All existing endpoints (backward-compatible) |
| **Frontend Changes** | State, init(), handleRefresh(), status bar, filters, null-safety |
| **New Dependencies** | None (sqlite3 is stdlib) |
| **Risk Level** | Low (separate DB, incremental, reversible) |
| **Testing** | 10 manual scenarios covering offline, sync, auth, errors |
| **Rollback** | Safe at each phase (no data loss) |
