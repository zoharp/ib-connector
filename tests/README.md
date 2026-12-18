# Tests

Automated and manual tests for the IB Dashboard. This file is the single reference — the older
guides listed under [Superseded files](#superseded-files) are kept only for history.

## Setup

```powershell
pip install -r requirements-dev.txt   # test_api.py needs `requests`
python init_db.py                     # idempotent
```

## Running

```powershell
# The easy way — deploy.ps1 runs both suites, starts a temporary backend
# for the API tests, and backs up / restores the database around them.
.\deploy.ps1 -NoPush -NoZip

# Or individually (from the repo root):
python tests\test_integration.py      # no server needed
python tests\test_api.py              # REQUIRES a backend on :8000
python tests\test_api.py 4            # one test by number
.\tests\test-runner.ps1               # both suites (API suite only if :8000 is up)
```

> **Heads-up:** `test_api.py` writes a throwaway `DU123456` account into whatever
> `ib_positions.db` sits in the **current working directory** — normally the real one. Run it
> through `deploy.ps1` (which snapshots and restores the DB), or start the backend and run the
> tests from a scratch directory holding copies of `main.py` and `init_db.py`.

Neither suite needs the IB Gateway. Every test passes with the gateway down, which is the normal
state on a dev machine or in `deploy.ps1`.

---

## Automated

| File | Needs a server? | Covers |
|---|---|---|
| `test_integration.py` | No | Schema, migration, reconciliation, and `/refresh` against a fake IB Gateway (15 tests, below) |
| `test_api.py` | **Yes** (`:8000`) | 10 HTTP-level tests, below |

**`test_api.py`**

| # | Test | Passes when |
|---|---|---|
| 1 | `GET /cached` | 200 with `positions`, `is_fresh`, `open_count`, `closed_count` |
| 2 | `POST /initialize` | account row created (idempotent) |
| 3 | `GET /ib/status` | 200 with `authenticated` — `false` when the gateway is down |
| 4 | `POST /refresh` without IB | **503** (gateway unreachable) or **200** with all-zero counts (zero-position guard) |
| 5 | `is_fresh` | agrees with `last_synced` (UTC, < 1 h) — `false` for the fake account, since test 4 never really syncs |
| 6 | Concurrent refresh | second request gets **409** (or both 200 if they didn't overlap) |
| 7 | Schema | `accounts` and `positions` tables exist |
| 8 | `/health` | 200 |
| 9 | Closed-position filtering | `is_closed=1` rows are excluded from `/cached` |
| 10 | Fractional shares | `quantity` stored as REAL (10.5 stays 10.5) |

Expected output: `Passed: 10/10`. The process exits non-zero on any failure, which is what
`deploy.ps1` gates on.

**`test_integration.py`** — every test uses its own temp database; the `/refresh` tests swap
`main`'s HTTP client for an `httpx.MockTransport` fake gateway and point both DB paths at temp files.

| Test | Checks |
|---|---|
| `normalize_ib_position` | IB field mapping, Greeks parsed to floats, raw payload kept |
| `reconciliation_add` / `_update` | inserts, then updates in place; `last_sync` bumped |
| `soft_delete` | an open row missing from IB → `is_closed=1`, `closed_at` set |
| `reopen_closed_position` | re-buying a closed contract UPSERTs (no UNIQUE failure) |
| `zero_position_guard` | empty IB list → `skipped`, nothing closed, `last_sync` untouched |
| `closed_today_qty_zero` | IB's qty-0 rows (closed today) are closed, never inserted; an all-qty-0 day still syncs |
| `same_conid_two_accounts` | one contract can sit in two accounts |
| `raw_json_round_trip` | `/cached` rows carry the IB payload as `raw` |
| `failed_sync_rolls_back` | a bad position aborts the whole transaction |
| `migration_from_v1` | old schema → v2 with backup file, rows and closed history kept, idempotent |
| `refresh_ib_session_expired_returns_401` | IB 401 → `/refresh` 401, nothing synced |
| `refresh_ib_error_returns_503` | IB 500 or gateway down → 503 |
| `refresh_does_not_resurrect_from_cache` | a failed IB call never re-opens closed positions from `ib_cache.db` |
| `refresh_success_and_skip` | 200 with counts + DB `last_synced`; empty IB → `skipped`; `/api/accounts/local` order |

Expected: `Total: 15/15 passed`. The `ERROR:main:Sync failed …` lines in the output come from the
rollback test and are expected.

---

## Manual

**[`test-scenarios.md`](test-scenarios.md)** — browser scenarios at `http://localhost:5173`:
cached load, refresh, rapid-refresh 409, freshness badge, login modal, toasts, closed-position
filtering, Greeks, fractional shares, the SSE stream, network errors and the login-pending flag.
Scenarios 1, 2, 4 and 6–9 work with the gateway down.

---

## Poking at the API by hand

```powershell
curl http://localhost:8000/health
curl http://localhost:8000/api/ib/status
curl http://localhost:8000/api/account/U1234567/positions/cached
curl -X POST http://localhost:8000/api/account/U1234567/refresh
curl -X POST "http://localhost:8000/api/account/U1234567/refresh?full_history=true"
```

Use your real account ID (it appears in the gateway's `/api/accounts` response). In Windows
PowerShell 5.1 `curl` is an alias for `Invoke-WebRequest`; call `curl.exe` to get real curl.

## Inspecting the database

`sqlite3` isn't installed by default on Windows; Python's `sqlite3` module always is:

```powershell
python -c "import sqlite3; c=sqlite3.connect('ib_positions.db'); print(c.execute('SELECT account_id, last_sync FROM accounts').fetchall())"
python -c "import sqlite3; c=sqlite3.connect('ib_positions.db'); print(c.execute('SELECT is_closed, COUNT(*) FROM positions GROUP BY is_closed').fetchall())"
```

Useful queries:

```sql
SELECT account_id, last_sync FROM accounts;                          -- last_sync is UTC
SELECT symbol, quantity, is_closed FROM positions ORDER BY symbol;
SELECT is_closed, COUNT(*) FROM positions GROUP BY is_closed;
SELECT symbol, closed_at FROM positions WHERE is_closed = 1;         -- soft-deleted history
DELETE FROM positions WHERE account_id = 'DU123456';                 -- remove test rows
DELETE FROM accounts  WHERE account_id = 'DU123456';
```

> `ib_positions.db` holds your real position history — closed positions are never hard-deleted,
> so it is the only record of them. Copy it before any `DELETE`, and never "reset" it by deleting
> the file unless you mean to lose that history.

---

## Playwright (optional)

Installed as a devDependency for UI checks:

```powershell
npx playwright install chromium   # one-time
```

Intercept the SSE stream to inject fixtures when the live IB session is empty:

```js
await page.route('**/api/stream/**', route => route.fulfill({
  status: 200,
  contentType: 'text/event-stream',
  body: `data: ${JSON.stringify({ positions: mockPositions, pnl: { BASE: {...} } })}\n\n`,
}));
```

`verify-fix.js` at the repo root is an old one-off Playwright check for Iron Condor grouping.

---

## Superseded files

Kept for history; don't follow them. Their "10/10 PASSED" and "ready for production" status lines
were snapshots, and several commands in them point at paths that no longer exist.

| File | Problem |
|---|---|
| `RUN_TESTS.md` | Runs `python test_api.py` from the wrong directory; SSE every 5 s (it's 600 s) |
| `TEST_EXECUTION_GUIDE.md` | Stale pass claims; starts the gateway via `start.bat` |
| `TESTING_CHECKLIST.md` | Duplicates `test-scenarios.md` |
