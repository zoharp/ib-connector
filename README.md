# IB Dashboard — Interactive Brokers Positions & P&L

Offline-first positions and P&L dashboard for Interactive Brokers, built with
**FastAPI** (Python) + **React** (Vite).

The dashboard reads from a local SQLite database, so it opens instantly and keeps working when
IB is unreachable or logged out. A **Refresh** button syncs with IB on demand and reconciles the
difference — closed positions are kept as history, never deleted.

---

## Quick Start

```powershell
.\run.bat
```

That's it. The script installs anything missing, initialises the database, launches the IB
Gateway, backend and frontend in their own windows, and opens the browser.

Then log in at **https://localhost:5000** with your IB credentials (accept the self-signed
certificate warning) to activate your IB session. Until you do, the dashboard shows your
last-synced positions with a "not logged in" banner — only **Refresh** needs a live session. The
IB session expires after about 24 hours; Refresh then prompts you to log in and re-syncs by itself.

<details>
<summary>Manual startup, if you prefer</summary>

```powershell
python init_db.py                              # 1. create the SQLite schema (idempotent)
.\_launch_gateway.bat                          # 2. IB Gateway  -> https://localhost:5000
python -m uvicorn main:app --reload --port 8000  # 3. backend   -> http://localhost:8000
npm run dev                                    # 4. frontend   -> http://localhost:5173
```
</details>

---

## Prerequisites

| | Version | Notes |
|---|---|---|
| **Java** | 11+ | Must be on PATH (or set `IB_JAVA` to the full path of `java.exe`) |
| **Python** | 3.11+ | |
| **Node.js** | 18+ | |
| **IB account** | paper or live | Paper works identically for testing |

---

## Architecture

```
React frontend                 http://localhost:5173   (dev)
     │  loads from SQLite immediately; Refresh syncs on demand
     ▼
FastAPI backend  ◄──►  SQLite  http://localhost:8000
     ▼
IB Client Portal Gateway       https://localhost:5000  ──►  api.ibkr.com
```

In **production** the React bundle is built into `web/` and FastAPI serves it as well, so the
whole app runs from a single process on `:8000`:

```powershell
.\run.bat -Prod        # build + serve everything on http://localhost:8000
```

The Gateway always stays separate — it needs a browser login on the same machine.

---

## Scripts

| Script | What it does |
|---|---|
| `run.bat` | Dev runner: preflight → deps → DB → free ports → start all three services → health check → browser |
| `run.bat -Prod` | Build the UI and serve API + UI together on `:8000` |
| `run.bat -NoGateway` | Backend + frontend only — start the Gateway yourself |
| `deploy.bat` | Full pipeline: tests → build → smoke test → zip → commit → push |
| `deploy.bat -NoPush` | Everything except touching the remote |
| `restart-gateway.bat` | Kill port 5000 and relaunch the Gateway only |

`run.bat` and `deploy.bat` are shims over the matching `.ps1`, where all the logic lives; flags
pass through either entry point. (`restart-gateway.bat` / `.ps1` are standalone.) See
**[DEPLOYMENT.md](DEPLOYMENT.md)** for the full deploy walkthrough.

`run.bat` deliberately **does not restart the Gateway** if it is already running — port 5000 holds
a live IB session that costs a manual login to re-establish.

---

## File Structure

Everything is flat at the repo root — there is no `backend/` or `frontend/` directory.

```
IB_Connector/
├── main.py                   # FastAPI backend (all backend logic)
├── App.jsx                   # React app (all UI)
├── init_db.py                # SQLite schema, idempotent
├── src/main.jsx              # Vite entry point
├── index.html                # Vite HTML shell
├── vite.config.js            # build.outDir = web/
├── requirements.txt          # runtime deps
├── requirements-dev.txt      # + requests, for the API tests
│
├── run.ps1 / run.bat         # dev + prod runner
├── deploy.ps1 / deploy.bat   # build, verify, package, push
├── _launch_gateway.bat       # IB Gateway launcher (uses java from PATH)
│
├── ib_positions.db           # local store (gitignored — live account data)
├── web/                      # build output (gitignored)
├── tests/                    # see tests/README.md
├── design/                   # design docs + implementation plan
│
└── dist/, build/, root/, bin/, doc/   # vendored IB Gateway distribution
```

---

## Features

- **Offline-first** — renders from SQLite on load; works with the Gateway down or logged out
- **Manual sync** — Refresh reconciles with IB inside a single ACID transaction
- **Soft deletes** — closed positions are flagged, never destroyed; history is preserved
- **Options Greeks** — delta, gamma, theta, vega and IV per contract
- **Strategy detection** — spreads, straddles, strangles, condors, butterflies, with multipliers
- **Risk badges** — per-position score from delta, DTE and IV
- **"Options act like" card** — per stock, how many shares your options move like (e.g. `AXP +149 sh`); ⏳ flags options expiring today or tomorrow
- **P&L cards** — unrealized, realized and net liquidation value
- **Session keepalive** — tickles IB every 55 seconds

---

## API

**Offline-first**

| Method | Path | Description |
|---|---|---|
| GET | `/api/account/{id}/positions/cached` | Load from SQLite + freshness flag |
| POST | `/api/account/{id}/refresh` | Sync with IB and reconcile (409 if already syncing) |
| POST | `/api/account/{id}/initialize` | Create the account record |
| GET | `/api/ib/status` | Gateway auth status |

**Live / passthrough**

| Method | Path | Description |
|---|---|---|
| GET | `/api/auth/status` | IB session auth |
| POST | `/api/auth/tickle` | Keep session alive |
| GET | `/api/accounts` | List accounts |
| GET | `/api/account/{id}/positions` | Live positions with Greeks |
| GET | `/api/account/{id}/pnl` | P&L ledger |
| GET | `/api/account/{id}/trades` | Executions from the last 7 days (IB's max) |
| GET | `/api/greeks/{conid}` | Greeks for one contract |
| GET | `/api/stream/{id}` | SSE stream (600 s interval) |
| GET | `/health` | Health check |

---

## Testing

```powershell
pip install -r requirements-dev.txt

python tests\test_integration.py   # 15 tests: schema, sync, fake-IB refresh — no server
python tests\test_api.py           # 10 API tests — needs a backend on :8000
```

`deploy.bat` runs both automatically, starting a temporary backend and backing up the database
first. See [tests/README.md](tests/README.md).

---

## Notes

- The Gateway uses a **self-signed certificate**; the backend disables SSL verification for
  `localhost:5000` only.
- IB sessions **expire after ~24 hours** — re-login at `https://localhost:5000`.
- `ib_positions.db` holds live account data and is **gitignored**. `deploy.ps1` refuses to run if
  any `.db` file is tracked by git.
- If the sync gets 0 positions, reconciliation is **skipped** rather than applied — otherwise the
  whole portfolio would be marked closed. The UI tells you nothing changed.
- The database schema migrates itself on first start after an upgrade, after copying the old file
  to `ib_positions.db.pre-v2.bak`.
- `ib_positions.db` is the only record of closed positions. Back it up; don't delete it to
  "reset".

What changed and why: **[CHANGELOG.md](CHANGELOG.md)**. More detail for contributors and agents:
**[CLAUDE.md](CLAUDE.md)**.
