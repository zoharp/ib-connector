# IB Dashboard — Interactive Brokers Positions & P&L Web App

Real-time positions and P&L dashboard for Interactive Brokers,
built with **FastAPI** (Python) + **React** (Vite).

---

## Architecture

```
IB Client Portal Gateway  https://localhost:5000
        ↕ REST (httpx, SSL verify=False)
FastAPI Backend           http://localhost:8000
        ↕ SSE (Server-Sent Events, 5s interval)
React Frontend            http://localhost:5173
```

---

## Prerequisites

1. **Java 11+** — Eclipse Adoptium JDK 25 recommended (path hardcoded in `start.bat`)
2. **Python 3.11+**
3. **Node.js 18+**
4. An **Interactive Brokers** account (paper or live)

---

## File Structure

```
IB_Connector/
├── main.py              # FastAPI backend
├── App.jsx              # React frontend
├── src/main.jsx         # Vite entry point
├── index.html           # Vite HTML shell
├── vite.config.js       # Vite config
├── package.json         # Frontend deps
├── requirements.txt     # Backend deps
├── start.bat            # Launches IB Gateway
├── bin/run.bat          # Generic IB Gateway launcher
├── dist/                # IB Gateway JAR
├── root/
│   ├── conf.yaml        # Gateway config (port 5000, SSL, CORS)
│   └── vertx.jks        # TLS keystore
└── doc/
    ├── GettingStarted.md
    └── RealtimeSubscription.md
```

---

## Step 1 — IB Client Portal Gateway

```bat
.\start.bat
```

Then open **https://localhost:5000** in a browser and log in with your IB credentials.
Accept the SSL warning (self-signed cert). Leave the gateway running in the background.

> If the JDK path in `start.bat` doesn't match your installation, edit it or use the generic runner:
> ```bat
> bin\run.bat root\conf.yaml
> ```

---

## Step 2 — Backend

```powershell
pip install -r requirements.txt
uvicorn main:app --reload --port 8000
```

Test it:
```powershell
curl http://localhost:8000/api/auth/status
# Should return: {"authenticated": true, ...}
```

---

## Step 3 — Frontend

```powershell
npm install   # only needed once
npm run dev
```

Open **http://localhost:5173** in your browser.

---

## Features

- **Live positions** — equities and options with real-time prices
- **Options Greeks** — delta, gamma, theta, vega, IV per contract
- **Strategy detection** — spreads, straddles, condors, butterflies, and more
- **Risk badges** — per-position risk score based on delta, DTE, and IV
- **Delta summary** — per-underlying and net delta chips
- **P&L cards** — unrealized, realized, and net liquidation value
- **Auto-refresh every 5s** via SSE
- **Session keepalive** — tickles IB every 55 seconds automatically
- **Demo mode** — shows mock data if gateway is not running

---

## Backend Endpoints

| Method | Path | Description |
|--------|------|-------------|
| GET | `/api/auth/status` | Check IB session auth |
| POST | `/api/auth/tickle` | Keep session alive |
| GET | `/api/accounts` | List accounts |
| GET | `/api/account/{id}/positions` | Positions with Greeks for options |
| GET | `/api/account/{id}/pnl` | P&L ledger |
| GET | `/api/account/{id}/trades` | Recent trades |
| GET | `/api/greeks/{conid}` | Greeks for a single contract |
| GET | `/api/stream/{id}` | SSE live stream (positions + P&L) |
| GET | `/health` | Health check |

---

## Notes

- The IB Gateway uses a **self-signed certificate** on localhost:5000 — the backend disables SSL verification for this local connection only.
- IB sessions **expire after ~24 hours** — re-login at `https://localhost:5000` to renew.
- Paper trading works the same as live for testing.
