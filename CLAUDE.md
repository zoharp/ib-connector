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
├── main.py              # FastAPI backend — ALL backend logic lives here
├── App.jsx              # React app — ALL frontend UI lives here
├── src/main.jsx         # Vite entry point (imports ../App.jsx)
├── index.html           # Vite HTML shell
├── vite.config.js       # Vite config (React plugin only)
├── package.json         # Frontend deps: react 18, vite 5, playwright (devDep)
├── requirements.txt     # Backend deps: fastapi, uvicorn[standard], httpx
├── start.bat            # Launches IB Gateway (hardcoded Eclipse Adoptium JDK 25 path)
├── bin/run.bat          # Generic IB Gateway launcher (requires conf.yaml arg)
├── dist/                # IB Gateway JAR
├── build/lib/runtime/   # IB Gateway runtime JARs (Netty, Vert.x, etc.)
├── root/
│   ├── conf.yaml        # Gateway config: port 5000, SSL, CORS *
│   ├── vertx.jks        # TLS keystore (password: mywebapi)
│   └── webapps/demo/    # IB demo web app
└── doc/
    ├── GettingStarted.md
    └── RealtimeSubscription.md
```

> **Note**: The README references `backend/` and `frontend/` subdirectories — those don't exist. Everything is at the repo root.

---

## How to Run (Windows)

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

### Step 2 — Backend

```powershell
pip install -r requirements.txt
uvicorn main:app --reload --port 8000
```

Verify: `curl http://localhost:8000/api/auth/status` → `{"authenticated": true, ...}`

### Step 3 — Frontend

```powershell
npm install   # only needed once; node_modules already present
npm run dev
```

Open **http://localhost:5173**

---

## Architecture Detail

```
IB Client Portal Gateway  https://localhost:5000/v1/api
         ↕ REST (httpx, SSL verify=False)
FastAPI Backend           http://localhost:8000
         ↕ SSE (EventSource, 5s interval)
React Frontend            http://localhost:5173
```

### Backend (`main.py`)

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

- Uses a single shared `httpx.AsyncClient` (lazy-init, `verify=False` for localhost:5000)
- Greeks fetch: IB field codes 7308=delta, 7309=gamma, 7310=theta, 7311=vega, 7283=IV
- Options get Greeks and underlying price attached before returning
- SSE stream calls `tickle` on each iteration (keeps IB session alive)
- CORS allows `localhost:3000` and `localhost:5173`

### Frontend (`App.jsx`)

Single-file React app (no router, no state library). Inline CSS via `<style>` tag (IBM Plex Mono/Sans, dark theme).

Key state flow:
1. `init()` — checks `/api/auth/status`; if not authenticated, polls every 5s
2. Once authenticated, fetches accounts and opens `EventSource` to `/api/stream/{accountId}`
3. SSE handler updates `positions` and `pnl` state; guards against partial IB responses (won't shrink list)
4. Keepalive: POSTs `/api/auth/tickle` every 55s
5. Falls back to `MOCK_POSITIONS` + `MOCK_PNL` if backend unreachable (demo mode)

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

UI changes can be verified with Playwright (installed as a devDependency):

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

---

## Review Skills (Call as Needed)

These skills are available to review different aspects of changes — invoke only when relevant, do not auto-import:

- **`/design-review`** — Review technical specifications, architecture designs, API contracts, and system changes. Use for backend specs, database migrations, multi-layer system design, and frontend architecture changes.

- **`/code-review`** — Efficient senior-level code review focused on correctness, regressions, edge cases, maintainability, security, and production risk. Use after code changes to catch bugs and simplify opportunities before merging.

- **`/implementation-plan-review`** — Validates implementation plans for rollout safety, dependency sequencing, migration safety, spec coverage, operational readiness, and rollback strategy. Use after a spec is approved and before code changes begin.
