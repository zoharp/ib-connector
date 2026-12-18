# IB Dashboard — CLAUDE.md

Real-time Interactive Brokers positions and P&L dashboard, offline-first.

| Layer | What | Where |
|---|---|---|
| **IB Client Portal Gateway** | Vendored Java app; proxies every IB API call | `https://localhost:5000` |
| **FastAPI backend** | `main.py` — bridges gateway → frontend, owns SQLite | `http://localhost:8000` |
| **React frontend** | `App.jsx` + Vite | `http://localhost:5173` (dev) |

In production the Vite bundle is built into `web/` and **FastAPI serves it too**, so the whole
app runs from one process on `:8000`. The Gateway always stays separate — it needs a browser
login on the same machine.

---

## Quick Start

```powershell
.\run.bat            # everything: gateway + backend + frontend + browser
.\run.bat -Prod      # build the UI, serve API+UI together on :8000
.\deploy.bat         # test -> build -> smoke test -> zip -> commit -> push
```

`run.bat` / `deploy.bat` are thin shims over `run.ps1` / `deploy.ps1` — all the logic is in the
`.ps1` files, and every flag below passes straight through either entry point.

---

## File Structure

```
IB_Connector/
├── main.py                   # FastAPI backend — ALL backend logic
├── App.jsx                   # React app — ALL frontend UI
├── init_db.py                # SQLite schema (idempotent, called on import by main.py)
├── src/main.jsx              # Vite entry point (imports ../App.jsx)
├── index.html                # Vite HTML shell
├── vite.config.js            # React plugin; build.outDir = web/
├── package.json              # react 18, vite 5, playwright (dev)
├── requirements.txt          # fastapi, uvicorn[standard], httpx
├── requirements-dev.txt      # + requests (needed by tests/test_api.py)
│
├── run.ps1 / run.bat         # dev + prod runner  ← start here
├── deploy.ps1 / deploy.bat   # build, verify, package, push
├── _launch_gateway.bat       # raw IB Gateway launcher (java from PATH, or %IB_JAVA%)
├── CHANGELOG.md              # what changed and why, newest first
├── restart-gateway.bat/.ps1  # kill whatever holds :5000, relaunch the gateway
├── start.bat                 # legacy all-in-one launcher (superseded by run.bat)
├── restart_backend.bat       # legacy backend-only restart
│
├── ib_positions.db           # offline-first store (gitignored — live account data)
├── ib_cache.db               # legacy SSE fallback cache (gitignored)
├── web/                      # vite build output (gitignored, created by build)
│
├── tests/                    # see tests/README.md
├── design/                   # offline-first design + implementation plan
├── doc/                      # IB's own gateway docs
│
└── — vendored IB Gateway, tracked on purpose —
    ├── dist/                 # gateway JAR
    ├── build/lib/runtime/    # Netty, Vert.x, etc. (~11 MB)
    ├── root/conf.yaml        # port 5000, SSL, CORS *
    ├── root/vertx.jks        # TLS keystore (password: mywebapi)
    └── bin/run.bat           # generic gateway launcher (needs a conf.yaml arg)
```

Everything is **flat at the repo root** — there is no `backend/` or `frontend/` directory.

---

## Running

### `run.ps1` — development

```powershell
.\run.ps1                # gateway + backend (--reload) + vite + browser
.\run.ps1 -NoGateway     # backend + frontend only; start the gateway yourself
.\run.ps1 -Prod          # npm run build, then API+UI on :8000 (no vite, no --reload)
.\run.ps1 -NoBrowser     # don't open a tab
.\run.ps1 -SkipInstall   # skip the dependency check (faster restarts)
```

What it does, in order: preflight (python/node/npm on PATH) → install missing deps →
`python init_db.py` → free ports 8000/5173 → start services in their own windows →
poll `/health` until the backend answers → open the browser.

Three deliberate behaviours:
- **It never kills the Gateway.** Port 5000 holds a live IB session that costs a manual browser
  login to re-establish. If something is already listening there, it is reused. Use
  `restart-gateway.bat` to cycle it on purpose.
- **A missing Gateway is a warning, not an error.** The dashboard is offline-first: it loads
  from SQLite regardless, with a "not logged in" banner. Only `Refresh` needs IB.
- **Packaged mode.** When `App.jsx` is absent but `web/index.html` exists — i.e. running from the
  deploy zip — it switches to `-Prod`, needs only Python, and serves the shipped `web/` without
  building.

### `deploy.ps1` — build and ship

```powershell
.\deploy.ps1                       # full pipeline, prompts before pushing
.\deploy.ps1 -m "Fix delta calc"   # supply the commit message up front
.\deploy.ps1 -SkipTests            # build + package only
.\deploy.ps1 -NoPush               # everything except the remote
.\deploy.ps1 -NoZip                # skip packaging
.\deploy.ps1 -Force                # no prompts (unattended)
```

Seven phases, each a hard gate — any failure exits non-zero and **nothing is pushed**:

| # | Phase | Gate |
|---|---|---|
| 1 | Preflight | tools on PATH, files present, `.gitignore` exists, **no `*.db` tracked by git**, `import main` clean |
| 2 | Tests | `test_integration.py` (no server needed), then `test_api.py` against a temporary backend |
| 3 | Build | `npm run build` → `web/`; fails if the bundle hardcodes `http://localhost:8000` |
| 4 | Smoke test | starts uvicorn on `:8010`, asserts `/health` → 200 and `/` → the React shell |
| 5 | Package | `ib-dashboard-deploy.zip` — backend + built UI + vendored gateway, no node_modules, no DB |
| 6 | Commit | `git add -A`, prompts for a message |
| 7 | Push | shows branch/remote/commits-ahead, **prompts y/N** before pushing |

Phase 2 copies `ib_positions.db` to `%TEMP%` before the API tests and restores it in a `finally`
block — the tests write a throwaway `DU123456` account, and a deploy must never mutate live data.

There is **no cloud target**. The Gateway must run beside the user's browser, so "deploy" means a
self-contained zip plus a pushed commit. On the target machine: unzip, `run.bat -Prod`.

---

## Architecture

```
React frontend (:5173 dev, or served from :8000 in prod)
    │  0. which accounts are cached ── GET /api/accounts/local
    │  1. load from DB immediately  ── GET /api/account/{id}/positions/cached
    │  2. manual refresh            ── POST /api/account/{id}/refresh
    ▼
FastAPI backend (:8000)  ◄──►  SQLite (ib_positions.db)
    ▼
IB Gateway (:5000)  ──►  api.ibkr.com
```

The app is **DB-first**: it renders from SQLite on mount — before, and without, an IB login —
and only touches IB when the user clicks Refresh. The SSE stream is a secondary, live-only source.

### API base resolution (`App.jsx:6`)

```js
const API = import.meta.env.VITE_API_BASE
  || (import.meta.env.DEV ? "http://localhost:8000/api" : "/api");
```

Dev hits the backend cross-origin; the production bundle is same-origin, so it uses a relative
path. `deploy.ps1` phase 3 greps the built bundle to prove the fallback took effect — a hardcoded
absolute URL would break the zip the moment it ran on another host.

### Static mount (`main.py`, bottom of file)

`web/` is mounted at `/` with `StaticFiles(html=True)` **only if the directory exists**, and it is
mounted **last** so every `/api/*` and `/health` route wins the match. In dev the directory is
absent and the mount is skipped, leaving Vite to serve the UI.

---

## Backend (`main.py`)

### Offline-first endpoints

| Endpoint | Description | Response |
|---|---|---|
| `GET /api/accounts/local` | Accounts in SQLite, most open positions first — lets the UI render before IB login | `[{account_id, last_sync, open_count}]` |
| `GET /api/account/{id}/positions/cached` | Load from DB; auto-creates the account row; computes `is_fresh`. Each position carries `raw` (the IB payload at last sync, or `null` for rows synced before schema v2) and `market_cap` (billions, computed on read — see below; `null` for ETFs) | `{positions, last_synced, is_fresh, open_count, closed_count}` |
| `POST /api/account/{id}/refresh` | Sync with IB, reconcile DB; per-account lock. **401** IB session not logged in · **409** sync already running · **503** gateway down/erroring · **500** reconcile failed (rolled back). `?full_history=true` includes closed rows | `{added, updated, removed, skipped, positions, last_synced, ib_connected}` |
| `POST /api/account/{id}/initialize` | Create account record (`INSERT OR IGNORE`) | `{account_id, initialized}` |
| `GET /api/ib/status` | Proxy to gateway `/iserver/auth/status` | `{authenticated, account, needs_login}` |
| `GET /api/account/{id}/daychanges` | Live day change (IB fields 31/82/83) for every open position in SQLite; read-only, polled by Today's Movers. **401** not logged in · **429** IB rate limit · **503** gateway down | `{changes: {conid: {dayChange, dayChangePct, last}}, as_of}` |

### Live / passthrough endpoints

| Endpoint | Description |
|---|---|
| `GET /api/auth/status` | IB session auth |
| `POST /api/auth/tickle` | Keep session alive |
| `GET /api/accounts` | List IB accounts |
| `GET /api/account/{id}/positions` | Live positions; options get Greeks + underlying price |
| `GET /api/account/{id}/pnl` | P&L ledger (falls back to `ib_cache.db`) |
| `GET /api/account/{id}/trades` | Executions from the last 7 days (`days=7`, IB's max) — feeds the Opened column |
| `GET /api/greeks/{conid}` | Greeks for one contract |
| `GET /api/stream/{id}` | SSE — emits `{positions, pnl}`, **600 s interval** |
| `GET /health` | Health check |

### Implementation notes

- One shared `httpx.AsyncClient`, lazy-init, `verify=False` (self-signed cert on localhost:5000 only).
- Greek field codes: `7308`=delta, `7309`=gamma, `7310`=theta, `7311`=vega, `7283`=IV, `31`=last price, `82`=day change, `83`=day change %.
- The SSE loop tickles IB each iteration, keeping the session alive.
- CORS allows `localhost:3000` and `localhost:5173` (dev only — prod is same-origin).
- `sync_locks: dict[str, threading.Lock]` — one lock per account; `refresh` returns **409** rather
  than queueing.
- `reconcile_positions()` runs inside `BEGIN EXCLUSIVE TRANSACTION`: **UPSERT** every IB position
  on `(account_id, conid)` — which also re-opens a previously closed row (`is_closed=0`) — then
  soft-delete open rows missing from IB (`is_closed=1, closed_at=NOW()`) and bump
  `accounts.last_sync`. Commit, or roll back and return the error string. The full IB payload is
  stored in `raw_json`.
- **Zero-position guard**: if IB returns an empty list, reconciliation is skipped entirely,
  `last_sync` is *not* bumped, and the response has `skipped: true` (HTTP 200). An empty list would
  otherwise soft-delete the whole portfolio. The UI shows a warning instead of "Fresh".
- `fetch_positions_with_greeks()` (used by `/refresh`, the SSE stream and `/positions`) is
  **strict**: a non-200 from IB raises `IBRequestError`, which `/refresh` maps to 401 (IB said
  401/403) or 503. It never substitutes cached positions — the legacy cache holds every position
  ever seen, and syncing from it used to re-open closed positions with stale prices.
- `last_synced` in both `/cached` and `/refresh` responses comes from `accounts.last_sync`
  (SQLite `YYYY-MM-DD HH:MM:SS`, naive UTC). `utc_now()` is the matching naive-UTC "now".
- **Market cap comes from SEC EDGAR, not IB.** IB's snapshot field `7289` needs a fundamentals
  subscription and is empty without one. `add_market_caps()` multiplies SEC-reported shares
  outstanding (`dei:EntityCommonStockSharesOutstanding`, falling back to
  `CommonStockSharesOutstanding`, then diluted weighted average) by IB's price. Share counts are
  cached in the `share_counts` table for 7 days, misses included (ETFs, foreign listings never
  get a cap). It runs in two places: during sync (`raw.marketCap`) and on **every `/cached`
  read** (`add_market_caps_to_rows()` → `market_cap`, from the stored prices), so the filter
  works offline. A `/cached` read waits at most `MARKET_CAP_LOAD_BUDGET` (8 s) for SEC; past
  that it answers without caps and the lookup finishes in the background. `SEC_USER_AGENT` env var overrides the contact header SEC requires.
- Two databases coexist: `ib_positions.db` (the real store) and `ib_cache.db` (legacy raw-JSON
  cache, never pruned). The cache now only backfills *missing fields* (Greeks, underlying price)
  on live data and serves the P&L fallback.

---

## Database (`init_db.py`)

Idempotent — `main.py` calls it on import, and `python init_db.py` is safe to re-run. The
schema version lives in `PRAGMA user_version` (currently **2**).

**accounts**: `id`, `account_id` (UNIQUE), `account_name`, `last_sync`, `created_at`

**positions**: `id`, `conid`, `symbol`, `type`, `quantity` (**REAL**, fractional shares),
`avg_price`, `current_price`, `market_value`, `pnl`, `pnl_pct`, `delta`, `gamma`, `theta`, `vega`,
`iv`, `expiry_date`, `underlying_symbol`, `underlying_conid`, `account_id` (FK), `is_closed`
(soft-delete flag), `closed_at`, `synced_at`, `created_at`, `updated_at`, `raw_json` (IB payload).
**`UNIQUE (account_id, conid)`**.

Indexes: `idx_conid`, `idx_account_id`, `idx_is_closed`.

**Migration v1 → v2** runs automatically the first time the new code opens an old database: it
copies the file to `ib_positions.db.pre-v2.bak` (gitignored), rebuilds `positions` with the
compound key and `raw_json` inside one transaction, and keeps every row (tested on a copy of the
live DB: 79/79 rows identical). v1 had `conid UNIQUE` globally, which broke re-opening a closed
contract and holding one contract in two accounts.

Design points: closed positions are **never hard-deleted** (queries filter `WHERE is_closed=0`, the
history stays for audit); `is_fresh` means `last_sync` is under 1 hour old.

---

## Frontend (`App.jsx`)

Single file, no router, no state library. Inline CSS via a `<style>` tag (IBM Plex Mono/Sans, dark).

**Boot sequence (`init()`):**
1. `GET /api/accounts/local` → select the first cached account → `GET .../positions/cached` →
   render. No IB involved; works with the gateway down.
2. `GET /api/auth/status` → if not logged in, keep the cached dashboard up with a yellow
   "IB is not logged in" banner and poll every 5 s (`startAuthPoll`). The full-screen login overlay
   only appears when there is **no** cached data.
3. Logged in → `GET /api/accounts` (keeps the current selection if IB lists it) → open the
   `EventSource` → tickle `/api/auth/tickle` every 55 s.

Backend unreachable → the overlay says so. (`MOCK_POSITIONS` / `MOCK_PNL` and `usingMock` still
exist but nothing turns demo mode on; they are handy as Playwright fixtures.)

**Position shape.** Components read IB's raw field names — `contractDesc`, `assetClass`,
`position`, `mktPrice`, `mktValue`, `avgCost`, `unrealizedPnl`, `putOrCall`, `strike`,
`underlyingPrice`. `toView()` maps DB rows to that shape: it spreads `raw` (the stored IB payload)
and fills gaps from DB columns; for pre-v2 rows without `raw`, `putOrCall` / `strike` / expiry come
from the OCC code in the description (`parseOcc()`), and `underlyingPrice`, `dailyPnl`,
`realizedPnl` show `—` until the next sync. Rows already in IB shape (stream, mocks) pass through.

**Timestamps.** `parseUtc()` appends `Z` to the backend's naive-UTC strings before `new Date()`,
so "last synced" shows in local time.

**Refresh** (`handleRefresh`) maps status codes to UI:

| Status | UI |
|---|---|
| 200 | re-read `/cached` (positions, counts, last-synced from one source), green toast with counts |
| 200 + `skipped` | orange toast "IB returned no positions — nothing changed"; stays `⚠ Cached` |
| 409 | blue toast, retry after 2 s, give up after 5 tries |
| 503 | orange toast "IB Gateway unavailable. Showing cached data." |
| 500 | red toast with the backend's `detail` |
| 401 | drop to the cached/offline view, start the auth poll, show the login modal → **Open Gateway Login** opens `https://localhost:5000` in a popup and sets `sessionStorage.ib_login_pending` |

**Post-login re-sync:** an effect waits until both `selectedAccount` and `authenticated` are set,
then consumes `ib_login_pending` and calls `handleRefresh()` once. The auth poll is what flips
`authenticated` back after the popup login.

**State:** `lastSynced`, `isFresh`, `openCount`, `closedCount`, `hasCache`, `refreshing`,
`modalVisible`, `modalContent`, `toast`; refs `selectedRef`, `loadedAccountRef`, `initRef`.

**Status bar:** `✓ Fresh` (green) / `⚠ Cached` (orange), last-synced date + time (local),
`{openCount} open · {closedCount} closed`, and the Refresh button.

### Components

- `StocksTable` — equities/ETFs with a return % column
- `OptionsTable` — grouped by underlying + expiry; `detectStrategy()`, sortable columns,
  collapsible multi-leg groups, risk badges (🔴/🟡)
- `DeltaSummary` — titled **"Options act like"**: one chip per underlying showing the
  share-equivalent delta (`delta × qty × 100`) as plain shares, e.g. `AXP +149 sh`. Skips
  closed and zero-quantity options. Deliberately simple — the user found `Δ`, dollar delta and
  "$ per 1%" confusing, and the $ figures were misleading for options near expiry. No NET chip
  (share counts of different stocks don't add up). ⏳ marks an underlying with a leg expiring
  today or tomorrow (`daysToExpiry ≤ 1`) — its delta is rough. **Sort: Biggest | A–Z**
  (Biggest = |Δ| descending, so the order matches the numbers shown); not persisted. The ▾ title
  folds the card to one line (`· N underlyings`); that state *is* persisted in `localStorage`
  (`deltaSummaryCollapsed`). The ⓘ
  toggles a short plain-language click popover that closes on blur (native `title` tooltips
  only appear after a hover delay).
- `TodayMovers` — top 5 gainers / losers by today's % move (or $ P&L), All/Stocks/Options.
  % comes from `dayChangePct` (IB field 83, fetched by `fetch_day_changes()` at sync time),
  falling back to `dailyPnl / (mktValue − dailyPnl)`. `dayChange`/`dayChangePct` are in
  `LIVE_ONLY_FIELDS` and never backfilled from `ib_cache.db`. While authenticated, App polls
  `/daychanges` every 30 s and overlays the result (`liveChanges`); a 429 pauses the poll 5 min.
- `DeltaBar` — inline delta bar (short → red when |δ| > 0.3; long → red when |δ| < 0.2)
- `IVCell` — IV % with colour heat (orange > 50 %, yellow > 30 %)
- `FilterBar` — industry dropdown (IB `group`, grouped by `sector`; `&amp;` decoded) and
  market-cap range chips (`CAP_BUCKETS`, billions, from `marketCap`, set at sync by
  `add_market_caps()` in `main.py`). `applyFilters()` produces `shown`, which feeds every card and table except
  Net Liquidation / Cash.

Both tables filter `positions.filter(p => !p.is_closed)`.

### Strategy detection

`calcMultiplier(legs)` returns the GCD of absolute quantities (a 3× Iron Condor → 3).
`detectStrategy(legs)` normalises every leg to ±1 via `Math.sign()` before matching, so
multi-contract positions detect correctly at any size.

| Pattern | Strategy |
|---|---|
| 1 leg | Long/Short Call/Put |
| 2 legs, same type, mixed direction | Bull/Bear Call/Put Spread |
| 2 legs, same strike, same direction | Straddle |
| 2 legs, same strike, opposite direction | Short Straddle |
| 2 legs, different type, same direction | Strangle |
| 2 legs, different type, opposite direction | Risk Reversal |
| 4 legs, 2C+2P, 1 long + 1 short each | Iron Condor |
| 3 legs | Butterfly / BWB |
| N legs | N-Leg |

The badge shows the multiplier when > 1 — e.g. **Iron Condor ×3**.

**Multi-leg column rule:** Exposure, Max Profit and % Profit are shown on the **group summary row**
and on **standalone single-leg rows**, but are always **—** on expanded child legs — they are only
meaningful at the strategy level.

`strategyExposure(strategy, legs)` and the % Profit column:

| Row | Exposure | % Profit |
|---|---|---|
| Iron Condor | put-wing width × qty × 100 | Max Profit ÷ Exposure |
| Spread | strike width × qty × 100 | Max Profit ÷ Exposure |
| Straddle / Strangle | short strike × qty × 100 | Max Profit ÷ Exposure |
| Single short leg | strike × qty × 100 (assignment notional) | Max Profit ÷ Exposure |
| Single long leg | `avgCost × qty` — premium paid = max loss (falls back to `|mktValue|`) | Unrealized P&L ÷ premium paid |

The long-leg % Profit is a return on cost, not a return on risk — a long option has no capped
max profit, so Max Profit stays `—` for it.

**Strikes are strings in IB's payload** (`"strike": "735"`). `toView()` converts them for DB rows,
but stream rows pass through untouched, so every strike read in `OptionsTable` goes through
`Number()`. Don't test `p.strike` for truthiness or compare it raw.

**Opened column.** IB's Client Portal API has no position open date. The column is the
**earliest fill per conid** from `GET /api/account/{id}/trades`, which the backend requests with
`days=7` — IB's maximum (the default is today only). Times come from `trade_time_r` (epoch ms),
falling back to parsing `trade_time` (`YYYYMMDD-HH:MM:SS`, UTC); fills for other accounts are
ignored. Positions opened more than 7 days ago show `—`; nothing persists the date yet.

Risk score: `|delta| × sqrt(30/DTE) × (1 + IV)` — danger ≥ 1.0, warning ≥ 0.55.

---

## Testing

```powershell
pip install -r requirements-dev.txt   # test_api.py needs `requests`

python tests\test_integration.py      # 15 tests: schema, migration, reconcile, /refresh vs fake IB
python tests\test_api.py              # 10 API tests — REQUIRES a backend on :8000
python tests\test_api.py 4            # single test by number
.\tests\test-runner.ps1               # both of the above (API suite only if :8000 is up)
```

`deploy.ps1` runs both suites automatically and starts a temporary backend for `test_api.py`.
Neither needs the IB Gateway (15/15 and 10/10 with it down). `test_integration.py` fakes the
gateway with `httpx.MockTransport` and points `main.NEW_DB_PATH` / `main.DB_PATH` at temp files,
so it covers 401/503 mapping, the no-resurrection rule, `skipped`, and `/api/accounts/local`
without touching real data. *Importing* `main` still runs `init_db()` on the `ib_positions.db` in
the working directory, which migrates it to v2 if needed (with a backup).

**Heads-up:** `test_api.py` writes a `DU123456` account into the `ib_positions.db` in the current
working directory — normally the real one. Run it via `deploy.ps1` (which backs the DB up and
restores it), or run backend + tests from a scratch directory holding copies of `main.py` and
`init_db.py`.

Docs: `tests/README.md` (the reference) and `tests/test-scenarios.md` (12 manual browser
scenarios). `RUN_TESTS.md`, `TEST_EXECUTION_GUIDE.md` and `TESTING_CHECKLIST.md` are superseded.

Playwright is a devDependency for UI checks. Intercept the stream to inject fixtures when the live
session is empty:

```js
await page.route('**/api/stream/**', route => route.fulfill({
  status: 200,
  contentType: 'text/event-stream',
  body: `data: ${JSON.stringify({ positions: mockPositions, pnl: { BASE: {...} } })}\n\n`,
}));
```

---

## Prerequisites

| Dependency | Version | Notes |
|---|---|---|
| Java | 11+ | `_launch_gateway.bat` uses `java` from PATH; set `IB_JAVA` to override |
| Python | 3.11+ | `main.py` uses `dict[str, ...]` / `list[int]` type hints |
| Node.js | 18+ | Vite 5 + React 18 |
| IB account | paper or live | Paper works identically for testing |

---

## Known Issues / Quirks

**Data model**
- Two databases coexist by design — `ib_positions.db` (real store) and `ib_cache.db` (legacy raw
  JSON: field backfill for live data, P&L fallback). Don't confuse them.
- Both are gitignored, as are migration backups (`*.db.*`, `*.bak`). Never commit them: they
  contain live position data. `deploy.ps1` phase 1 hard-fails if any of them is tracked.
- `ib_positions.db` is the only record of closed positions. Back it up; don't delete it to reset.
- Rows synced before schema v2 have no `raw_json`, so the UI derives option fields from the OCC
  code and shows `—` for underlying price / daily P&L until the next Refresh fills them in.

**Sync**
- Concurrent refresh on one account → **409 Conflict**; the frontend retries up to 5 times.
- Empty IB position list → sync skipped (`skipped: true`), nothing changed, `last_sync` untouched.
- IB's `/portfolio/{id}/positions` also lists positions **closed earlier the same day, with
  `position: 0`**. `is_flat()` treats those as closed: never inserted, soft-deleted if open. The
  empty-list guard runs on IB's raw list, so a day where *everything* was closed still syncs. The
  SSE handler in `App.jsx` drops qty-0 rows too.
- `is_fresh` compares naive UTC (`utc_now()`) with SQLite's `CURRENT_TIMESTAMP` (also naive UTC).
  Don't swap either for a local clock.
- The live stream and the DB can briefly disagree: the stream shows live IB data every 600 s but
  does not write to SQLite; only **Refresh** updates the stored positions and `last_sync`.

**Gateway**
- Self-signed cert on `localhost:5000`; the backend sets `verify=False` for that host only.
- IB sessions expire after ~24 h — re-login at `https://localhost:5000`. Refresh then returns 401
  and the UI walks you through the login and re-syncs on its own.
- `_launch_gateway.bat` finds `java` on PATH (set `IB_JAVA` to force one). It used to hardcode a
  versioned JDK folder, which broke when Adoptium auto-updated and deleted it. Keep it CRLF —
  cmd misparses LF-only batch files with parenthesised blocks.
- The SSE stream sleeps **600 s** between pushes. Manual Refresh is the real update path.
- No app-level auth: the backend trusts anything that can reach it. `run.ps1` binds uvicorn to
  `127.0.0.1` (the default) — never start it with `--host 0.0.0.0`.

**Frontend**
- `src/main.jsx` imports `../App.jsx` — App.jsx must stay at the repo root.
- IV arrives as a decimal (0.29) or a percentage (29.34); `normalizeIV()` handles both.
- The underlying symbol has different field names per source: the live stream (raw IB payload,
  passed through `toView()` untouched) uses `undSym`; DB rows and mocks use `underlyingSymbol`.
  Always go through `underlyingOf(p)` (→ `undSym` → OCC code → first word of `contractDesc`).
  Reading `underlyingSymbol` directly lumped every option under one `?` delta chip.
- Groups key on `sym + expiry`; same-direction legs sharing an expiry are split into individual
  rows to avoid false multi-leg grouping.
- `OptionsTable` hides expired contracts, so a stale cache can show far fewer options than
  `open_count` until the next Refresh closes them.

**Repo**
- `dist/`, `build/`, `root/`, `bin/`, `doc/` are the **vendored IB Gateway distribution** and are
  tracked on purpose. `build/` is ~11 MB — don't "clean it up".
- `web/` is build output and gitignored; `dist/` is *not* the frontend build (that name was taken
  by the gateway JAR, which is why `vite.config.js` sets `outDir: "web"`).
- `start.bat`, `restart_backend.bat` and `start_backend.bat` predate `run.ps1` and are kept only
  as fallbacks. `start_backend.bat` hardcodes a user-specific uvicorn path.
- Other leftovers at the root: `run_claude.bat` (launches `npx claude`), `verify-fix.js` (one-off
  Playwright check for Iron Condor grouping), and `backend.log` / `error.log` / `output.log`
  (gitignored runtime logs).
- `design/` holds the original spec and implementation plan. Both carry a status header listing
  where the code diverged — read that before treating them as current.

---

## Review Skills (call as needed)

- **`/spec-review`** — technical specs, architecture, API contracts, DB migrations.
- **`/code-review`** — correctness, regressions, edge cases, security, production risk.
- **`/implementation-plan-review`** — rollout safety, sequencing, migration safety, rollback.
