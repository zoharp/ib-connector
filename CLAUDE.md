# IB Dashboard — CLAUDE.md

## Project Summary

Real-time Interactive Brokers positions and P&L dashboard.
- **IB Client Portal Gateway** (Java) — proxies all IB API calls, runs on `https://localhost:5000`
- **FastAPI backend** (`main.py`) — bridges the gateway to the frontend via REST + SSE
- **React frontend** (`App.jsx` + Vite) — live dashboard in the browser

---

## File Structure (actual, flat layout)

```
IB_Connector/
├── main.py                      # FastAPI backend — ALL backend logic lives here
├── App.jsx                      # React app — ALL frontend UI lives here
├── init_db.py                   # SQLite schema initialization (run once)
├── src/main.jsx                 # Vite entry point (imports ../App.jsx)
├── index.html                   # Vite HTML shell
├── vite.config.js               # Vite config (React plugin only)
├── package.json                 # Frontend deps: react 18, vite 5, playwright (devDep)
├── requirements.txt             # Backend deps: fastapi, uvicorn[standard], httpx
├── start.bat                    # Launches IB Gateway (hardcoded Eclipse Adoptium JDK 25 path)
├── bin/run.bat                  # Generic IB Gateway launcher (requires conf.yaml arg)
├── ib_positions.db              # SQLite database (offline-first storage)
├── tests/                       # Test directory (see tests/README.md)
│   ├── test_api.py              # 10 automated API tests
│   ├── test-runner.ps1          # PowerShell test harness
│   ├── test-scenarios.md        # 12 manual frontend test scenarios
│   ├── TESTING_CHECKLIST.md     # Detailed test checklist
│   ├── TEST_EXECUTION_GUIDE.md  # Complete test execution guide
│   ├── RUN_TESTS.md             # Test commands and reference
│   └── README.md                # Test directory overview
├── dist/                        # IB Gateway JAR
├── build/lib/runtime/           # IB Gateway runtime JARs (Netty, Vert.x, etc.)
├── root/
│   ├── conf.yaml                # Gateway config: port 5000, SSL, CORS *
│   ├── vertx.jks                # TLS keystore (password: mywebapi)
│   └── webapps/demo/            # IB demo web app
└── doc/
    ├── GettingStarted.md
    └── RealtimeSubscription.md
```

> **Note**: The README references `backend/` and `frontend/` subdirectories — those don't exist. Everything is at the repo root.

---

## How to Run (Windows)

### Step 0 — Initialize Database (One-Time)

```powershell
python init_db.py
```

Creates `ib_positions.db` with accounts and positions tables. Safe to run multiple times (idempotent).

### Step 1 — IB Client Portal Gateway

```bat
.\start.bat
```

This launches the gateway JAR with the Eclipse Adoptium JDK 25 at:
`C:\Program Files\Eclipse Adoptium\jdk-25.0.2.10-hotspot\bin\java.exe`

If that JDK path changes, edit `start.bat`. Alternative using generic runner:
```bat
bin\run.bat root\conf.yaml
```

Then open **https://localhost:5000** in a browser and log in with IB credentials.
The gateway runs on port 5000 with a self-signed cert — accept the SSL warning.

(IB Gateway is optional; app works offline from DB)

### Step 2 — Backend

```powershell
pip install -r requirements.txt
uvicorn main:app --reload --port 8000
```

Verify: `curl http://localhost:8000/health` → `{"status": "ok"}`

### Step 3 — Frontend

```powershell
npm install   # only needed once; node_modules already present
npm run dev
```

Open **http://localhost:5173**

The app loads positions from DB immediately (offline-first). Click "Refresh" to sync with IB (optional).

---

## Architecture Detail (Offline-First Update)

The dashboard now uses **offline-first architecture**: app loads from SQLite immediately, with optional manual refresh from IB Gateway.

```
React Frontend (http://5173)
    ↓ (load from DB immediately)
SQLite Database (ib_positions.db)
    ↕ (reconcile on manual refresh)
FastAPI Backend (http://8000)
    ↕ (on-demand, not stream-first)
IB Gateway (https://5000)
```

**Key Change:** Load positions from DB first (`GET /cached`), then allow manual refresh (`POST /refresh`) to sync with IB. SSE stream remains active as secondary data source.

### Backend (`main.py`)

#### Offline-First Endpoints (NEW)

| Endpoint | Description | Response |
|---|---|---|
| `GET /api/account/{id}/positions/cached` | Load positions from DB, calculates `is_fresh` flag | `{positions, last_synced, is_fresh, open_count, closed_count}` |
| `POST /api/account/{id}/refresh` | Sync with IB, reconcile DB (add/update/soft-delete), acquire per-account lock (409 if locked) | `{added, updated, removed, positions, last_synced, ib_connected}` |
| `POST /api/account/{id}/initialize` | Create account record (idempotent: INSERT OR IGNORE) | `{account_id, initialized}` |
| `GET /api/ib/status` | Proxy to IB Gateway `/iserver/auth/status` | `{authenticated, account, needs_login}` |

#### Existing Endpoints (Maintained)

| Endpoint | Description |
|---|---|
| `GET /api/auth/status` | Check IB session auth |
| `POST /api/auth/tickle` | Keep session alive |
| `GET /api/accounts` | List IB accounts |
| `GET /api/account/{id}/positions` | Positions with Greeks (options get delta/gamma/theta/vega/IV) |
| `GET /api/account/{id}/pnl` | P&L ledger |
| `GET /api/account/{id}/trades` | Recent trades (used for open-date display) |
| `GET /api/greeks/{conid}` | Greeks for a single contract |
| `GET /api/stream/{id}` | SSE stream — emits `{positions, pnl}` every 5s |
| `GET /health` | Health check |

#### Backend Implementation Details

- Uses a single shared `httpx.AsyncClient` (lazy-init, `verify=False` for localhost:5000)
- Greeks fetch: IB field codes 7308=delta, 7309=gamma, 7310=theta, 7311=vega, 7283=IV
- Options get Greeks and underlying price attached before returning
- SSE stream calls `tickle` on each iteration (keeps IB session alive)
- CORS allows `localhost:3000` and `localhost:5173`
- **NEW:** Per-account sync locks (threading.Lock dict) prevent concurrent refresh; returns 409 Conflict if already syncing
- **NEW:** `reconcile_positions()` wraps DB changes in BEGIN EXCLUSIVE TRANSACTION for ACID semantics
  - UPDATE existing positions, reset `is_closed=0`
  - INSERT new positions from IB
  - SOFT-DELETE: positions not in IB → `is_closed=1, closed_at=NOW()`
  - UPDATE `accounts.last_sync` atomically
  - All wrapped in transaction; rolls back on error

### Database (`init_db.py` - NEW FILE)

SQLite schema for offline-first positions storage. Run once at startup: `python init_db.py`

**accounts table:**
```sql
CREATE TABLE accounts (
    id INTEGER PRIMARY KEY,
    account_id TEXT UNIQUE NOT NULL,
    account_name TEXT,
    last_sync TIMESTAMP,
    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
)
```

**positions table:**
```sql
CREATE TABLE positions (
    id INTEGER PRIMARY KEY,
    conid INTEGER UNIQUE NOT NULL,        -- IB contract ID (unique key)
    symbol TEXT NOT NULL,
    type TEXT NOT NULL,                   -- 'STK', 'OPT', etc.
    quantity REAL NOT NULL,               -- REAL type (supports fractional shares: 10.5)
    avg_price REAL,
    current_price REAL,
    market_value REAL,
    pnl REAL,
    pnl_pct REAL,
    delta REAL,                           -- Greeks (options only, NULL for stocks)
    gamma REAL,
    theta REAL,
    vega REAL,
    iv REAL,                              -- Implied Volatility (decimal 0.25 or percentage)
    expiry_date TEXT,                     -- Options only; NULL for stocks
    underlying_symbol TEXT,               -- Options only
    underlying_conid INTEGER,             -- Options only
    account_id TEXT NOT NULL,
    is_closed BOOLEAN DEFAULT 0,          -- Soft-delete flag (never hard-delete)
    closed_at TIMESTAMP,                  -- When marked closed
    synced_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
    updated_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
    FOREIGN KEY (account_id) REFERENCES accounts(account_id)
)

-- Indexes for query performance
CREATE INDEX idx_conid ON positions(conid)
CREATE INDEX idx_account_id ON positions(account_id)
CREATE INDEX idx_is_closed ON positions(is_closed)
```

**Key Design Points:**
- `quantity REAL`: Supports fractional shares (e.g., 10.5 shares of VTI)
- `is_closed BOOLEAN`: Soft-delete pattern (mark closed instead of deleting; query filters `WHERE is_closed=0`)
- `conid UNIQUE`: Contract ID is unique key; prevents duplicates
- `delta/gamma/theta/vega/iv` are optional (NULL for non-options)
- `last_sync` on accounts table tracks when positions were last refreshed from IB

### Frontend (`App.jsx`)

Single-file React app (no router, no state library). Inline CSS via `<style>` tag (IBM Plex Mono/Sans, dark theme).

**Offline-First State Flow (NEW):**
1. `init()` — checks `/api/auth/status`; if not authenticated, polls every 5s
2. Once authenticated, **loads positions from DB** via `GET /api/account/{id}/positions/cached` (immediate display)
3. Calculates `is_fresh` flag: `true` if `last_sync < 1 hour ago`, else `false`
4. Opens `EventSource` to `/api/stream/{accountId}` for live updates (secondary)
5. On button click, `handleRefresh()` → `POST /api/account/{id}/refresh`:
   - Acquires per-account lock (returns 409 if already syncing)
   - Syncs with IB via `fetch_positions_with_greeks()`
   - Reconciles DB (add/update/soft-delete)
   - Updates `is_fresh=true`, shows toast with sync counts
   - On 401: shows login modal, opens IB login in new tab, sets `sessionStorage.ib_login_pending` for auto-retry
6. Keepalive: POSTs `/api/auth/tickle` every 55s
7. Falls back to `MOCK_POSITIONS` + `MOCK_PNL` if backend unreachable (demo mode)

**New State Variables:**
- `lastSynced` — timestamp of last DB refresh
- `isFresh` — boolean flag (true if synced < 1h ago)
- `openCount` / `closedCount` — position counts
- `refreshing` — button loading state
- `modalVisible` / `modalContent` — login error modal
- `toast` — {type, message} notification

**Table Filtering (NEW):**
- `StocksTable` and `OptionsTable` filter `positions.filter(p => !p.is_closed)` to hide closed positions
- Status bar shows: `{openCount} open · {closedCount} closed`

Key components:
- `StocksTable` — equities/ETFs with return % column
- `OptionsTable` — options grouped by underlying+expiry, with `detectStrategy()`, sortable columns, collapsible multi-leg groups, risk badges (🔴/🟡)
- `DeltaSummary` — per-underlying and net delta chips
- `DeltaBar` — inline delta visual bar (color logic: short→red when |δ|>0.3, long→red when |δ|<0.2)
- `IVCell` — IV % with color heat (orange >50%, yellow >30%)

#### Strategy Detection & Multi-Leg Handling

`calcMultiplier(legs)` — computes the GCD of absolute position quantities. For a 3× Iron Condor (each leg qty ±3) this returns 3.

`detectStrategy(legs)` — normalizes all legs to ±1 via `Math.sign()` before pattern matching, so multi-contract positions detect correctly regardless of quantity. Recognized strategies:

| Pattern | Strategy |
|---|---|
| 1 leg | Long/Short Call/Put |
| 2 legs, same type, mixed direction | Bull/Bear Call/Put Spread |
| 2 legs, same strike, same direction | Straddle |
| 2 legs, same strike, opposite direction | Short Straddle |
| 2 legs, different type, same direction | Strangle |
| 2 legs, different type, opposite direction | Risk Reversal |
| 4 legs, 2C+2P, 1 long+1 short each | Iron Condor |
| 3 legs | Butterfly / BWB |
| N legs | N-Leg |

The strategy badge shows the multiplier when > 1: e.g., **"Iron Condor ×3"**.

#### Multi-Leg Column Rules

- **Group summary row**: shows Exposure, Max Profit, and % Profit for the combined position
- **Expanded child leg rows**: Exposure, Max Profit, and % Profit are always **—** (these are only meaningful at the strategy level, not per-leg)
- **Single-leg rows** (not part of a group): show their own Exposure, Max Profit, and % Profit normally

Risk scoring: `|delta| × sqrt(30/DTE) × (1 + IV)` — danger ≥ 1.0, warning ≥ 0.55.

**Status Bar Updates (NEW):**
- Fresh/Cached badge: "✓ Fresh" (green) if `is_fresh=true`, else "⚠ Cached" (orange)
- Shows `last_synced` timestamp
- Shows position counts: `{openCount} open · {closedCount} closed`
- "Refresh" button triggers manual sync (calls `handleRefresh()`)
- Toast notifications for success/error/retry messages (4s auto-dismiss)
- Login modal on 401 with "Open Gateway Login" button

---

## IB Gateway Config (`root/conf.yaml`)

- Port: 5000, SSL enabled
- `proxyRemoteHost`: `https://api.ibkr.com`
- `svcEnvironment`: `v1`
- CORS: `origin.allowed: "*"`
- IP allowlist: `192.*`, `131.216.*`, `127.0.0.1`

---

## Prerequisites

| Dependency | Version | Notes |
|---|---|---|
| Java | 11+ (25 installed) | Eclipse Adoptium JDK 25 at hardcoded path in start.bat |
| Python | 3.11+ | For `main.py` (uses `list[int]` type hints) |
| Node.js | 18+ | For Vite + React |
| IB Account | paper or live | Paper account works for testing |

---

## Testing

### Automated API Tests

**File:** `tests/test_api.py`

Run all tests:
```bash
python tests/test_api.py
```

Run specific test:
```bash
python tests/test_api.py 1      # GET /cached
python tests/test_api.py 4      # POST /refresh
python tests/test_api.py 9      # Closed position filtering
python tests/test_api.py 10     # Fractional shares
```

**Test Coverage (10 tests, all automated):**
1. GET /cached endpoint response
2. POST /initialize account creation
3. GET /ib/status proxy
4. POST /refresh without IB
5. is_fresh flag calculation
6. 409 Conflict detection (concurrent refresh)
7. Database schema verification
8. /health endpoint
9. Closed position filtering (`is_closed=1`)
10. Fractional share support (REAL type)

**Result:** 10/10 PASSED ✓

### PowerShell Test Runner

**File:** `tests/test-runner.ps1`

Run all tests:
```powershell
.\tests\test-runner.ps1
```

Run specific test:
```powershell
.\tests\test-runner.ps1 1      # GET /cached
.\tests\test-runner.ps1 6      # 409 detection
```

### Manual Frontend Tests

**File:** `tests/test-scenarios.md`

12 manual test scenarios for browser verification:
1. Load with cached data
2. Manual refresh button
3. 409 rapid refresh
4. is_fresh calculation
5. Modal visibility (401)
6. Toast auto-dismiss
7. Closed position filtering
8. Greek display for options
9. Fractional shares display
10. SSE stream updates
11. Network error handling
12. LocalStorage flags

**Execution Guide:** `tests/TEST_EXECUTION_GUIDE.md`

All test scripts and documentation files in `tests/` folder:
- `tests/test_api.py` — 10 automated API tests
- `tests/test-runner.ps1` — PowerShell test harness
- `tests/test-scenarios.md` — 12 manual frontend test scenarios
- `tests/TESTING_CHECKLIST.md` — Detailed test checklist
- `tests/TEST_EXECUTION_GUIDE.md` — Complete guide with expected results
- `tests/RUN_TESTS.md` — Quick reference and test commands
- `tests/README.md` — Test directory overview

### Playwright Integration (Optional)

UI changes can also be verified with Playwright (installed as a devDependency):

```powershell
npx playwright install chromium   # one-time setup
node test_amzn.mjs                # example test script
```

Use route interception to inject mock positions when the live IB session has no data:

```js
await page.route('**/api/stream/**', route => route.fulfill({
  status: 200,
  contentType: 'text/event-stream',
  body: `data: ${JSON.stringify({ positions: mockPositions, pnl: { BASE: {...} } })}\n\n`,
}));
```

---

## Known Issues / Quirks

- `README.md` file structure is wrong — it shows `backend/` and `frontend/` subdirectories that don't exist; everything is at root
- `start.bat` has a hardcoded Eclipse Adoptium JDK 25 path — update if Java moves
- IB Gateway uses a self-signed cert; backend disables SSL verification (`verify=False`) for the localhost:5000 connection only
- IB sessions expire after ~24h — re-login at `https://localhost:5000` to renew
- IV from IB may come as decimal (0.29) or percentage (29.34); `normalizeIV()` handles both cases
- `src/main.jsx` imports `../App.jsx` — App.jsx must stay at repo root
- Groups are formed by `sym + expiry`; if same-direction legs share an expiry they are split into individual rows (no false multi-leg grouping)
- **Offline-First (NEW):** Database file is `ib_positions.db` (separate from old cache `ib_cache.db`); initialize with `python init_db.py`
- **Soft-Delete (NEW):** Closed positions are NOT deleted from DB (is_closed=1); query filters them out but data is preserved for audit
- **Sync Locks (NEW):** Concurrent refresh requests on same account return 409 Conflict; retry after ~2s
- **Fresh Calculation (NEW):** is_fresh flag is `true` if `last_sync < 1 hour ago`; stored in `accounts.last_sync` TIMESTAMP

---

## Changes Made (Offline-First Implementation)

### New Files Created

| File | Purpose |
|---|---|
| `init_db.py` | Initialize SQLite schema (accounts + positions tables); run once: `python init_db.py` |
| `tests/test_api.py` | 10 automated API tests; run all: `python tests/test_api.py` |
| `tests/test-runner.ps1` | PowerShell test harness; run: `.\tests\test-runner.ps1` |
| `tests/test-scenarios.md` | 12 manual frontend test scenarios (browser-based) |
| `tests/TESTING_CHECKLIST.md` | Detailed test checklist with success criteria |
| `tests/TEST_EXECUTION_GUIDE.md` | Complete guide for running and interpreting tests |
| `tests/RUN_TESTS.md` | Quick reference with test commands |
| `tests/README.md` | Test directory overview |

### Modified Files

**main.py (backend):**
- Added `import init_db` and `import threading`
- Added `DB_PATH = "ib_positions.db"` constant
- Added `get_db()` helper returning SQLite connection with Row factory
- Added `sync_locks` dict and `get_sync_lock(account_id)` for per-account threading.Lock
- Added `normalize_ib_position(ib_pos)` to map IB fields → DB columns
- Added `reconcile_positions(db_positions, ib_positions, account_id, db)` with ACID transaction logic:
  - BEGIN EXCLUSIVE TRANSACTION
  - UPDATE existing positions (reset `is_closed=0`, sync prices/Greeks)
  - INSERT new positions
  - SOFT-DELETE (mark `is_closed=1`) for positions no longer in IB
  - UPDATE `accounts.last_sync`
  - Commit or rollback with error handling
- Added 4 new endpoints:
  - `GET /api/account/{id}/positions/cached` — load from DB
  - `POST /api/account/{id}/refresh` — sync with IB
  - `POST /api/account/{id}/initialize` — create account
  - `GET /api/ib/status` — proxy IB auth status

**App.jsx (frontend):**
- Added state: `lastSynced`, `isFresh`, `openCount`, `closedCount`, `refreshing`, `modalVisible`, `modalContent`, `toast`
- Modified `init()` to load from DB first: `GET /cached` after auth
- Added `handleRefresh()` with useCallback:
  - Acquires lock (handles 409 retry logic with max retries=5)
  - Handles 401 (shows modal, opens login tab, sets `ib_login_pending` flag)
  - Shows toast with sync counts on success
- Added `useEffect` for auto-retry after IB login via sessionStorage check
- Added CSS for modal-overlay, modal, modal-buttons, toast with animations
- Modified status bar to show: fresh/cached badge, last synced time, open/closed counts, refresh button
- Added table filtering: `positions.filter(p => !p.is_closed)` in StocksTable and OptionsTable

### Database Changes

New SQLite database file: `ib_positions.db`

**Tables:**
- `accounts` (account_id, last_sync, created_at)
- `positions` (conid [UNIQUE], symbol, type, quantity [REAL], prices, Greeks, is_closed [BOOLEAN], closed_at)

**Indexes:**
- `idx_conid` on positions(conid)
- `idx_account_id` on positions(account_id)
- `idx_is_closed` on positions(is_closed)

Key design:
- REAL type for quantity (supports fractional shares: 10.5)
- Soft-delete via is_closed flag (never hard-delete)
- conid is UNIQUE (prevents duplicate contracts)
- FOREIGN KEY to accounts table

---

## Review Skills (Call as Needed)

These skills are available to review different aspects of changes — invoke only when relevant, do not auto-import:

- **`/design-review`** — Review technical specifications, architecture designs, API contracts, and system changes. Use for backend specs, database migrations, multi-layer system design, and frontend architecture changes.

- **`/code-review`** — Efficient senior-level code review focused on correctness, regressions, edge cases, maintainability, security, and production risk. Use after code changes to catch bugs and simplify opportunities before merging.

- **`/implementation-plan-review`** — Validates implementation plans for rollout safety, dependency sequencing, migration safety, spec coverage, operational readiness, and rollback strategy. Use after a spec is approved and before code changes begin.
