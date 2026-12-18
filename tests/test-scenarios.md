# Manual Frontend Test Scenarios

Run these in the browser against `http://localhost:5173` (dev, `.\run.bat`) or
`http://localhost:8000` (prod, `.\run.bat -Prod`).

## Notes

- The dashboard renders from SQLite first. With the gateway down or logged out you get the cached
  positions plus a yellow **"IB is not logged in"** banner; the full-screen login overlay only
  appears when the database is empty.
- Rows synced before schema v2 lack the stored IB payload, so their underlying price, daily P&L
  and realized P&L show `—` until the next Refresh.
- Expired options are hidden from the Options table even while still open in the database.

## Test data

Rows must belong to the account the dashboard selects — the **first account** returned by
`/api/accounts` — not `DU123456`. `sqlite3.exe` usually isn't installed; use Python. Back up
`ib_positions.db` first.

```powershell
copy ib_positions.db ib_positions.backup.db
python -c "import sqlite3; c=sqlite3.connect('ib_positions.db'); c.execute(\"INSERT INTO positions (conid, symbol, type, quantity, account_id) VALUES (77777, 'VTI', 'STK', 10.5, 'U1234567')\"); c.commit()"
```

Remove test rows afterwards with `DELETE FROM positions WHERE conid IN (12345, 77777, 99999)`.

---

## Test 1: Load with cached data
**Steps:**
1. Stop the gateway (or `.\run.bat -NoGateway`). Open DevTools (F12) → Network.
2. Open the dashboard.

**Expected:**
- Positions render immediately from SQLite — no login overlay.
- Yellow banner "IB is not logged in — showing positions from the last sync".
- Status bar: `⚠ Cached · <date, time>` and `N open · M closed`.
- Network: `GET /api/accounts/local`, `GET .../positions/cached`, then `/api/auth/status` polled
  every 5 s. **No** EventSource until IB is logged in.
- No console errors.

**With a live session:** badge `● LIVE`, no banner, and an EventSource on `/api/stream/{id}`.
**With the backend down:** the overlay says the backend isn't reachable.

---

## Test 2: Refresh with the gateway down
**Steps:** stop the gateway (or start with `.\run.bat -NoGateway`), then click **↺ Refresh**.

**Expected:**
- Button shows `Syncing…`, then returns to `↺ Refresh`.
- Orange toast: **"IB Gateway unavailable. Showing cached data."** (backend returned 503).
- Database unchanged.

## Test 2b: Refresh with a live session
**Expected:** green toast `Synced: +A added, U updated, R removed`; badge `✓ Fresh`.

---

## Test 3: 409 rapid refresh
**Steps:** click **Refresh** twice within a second (a live session makes the sync slow enough).

**Expected:**
- Second click: blue toast `Sync in progress. Retrying...`; it retries every 2 s.
- After 5 failed retries: red toast `Sync stuck. Please try again manually.`
- Otherwise the final toast shows the sync result.

---

## Test 4: Freshness badge
**Steps:** read `last_synced` from the `/cached` response in the Network tab.

**Expected:**
- `is_fresh` is `true` only when `last_synced` (UTC) is under 1 hour old.
- `✓ Fresh` green / `⚠ Cached` orange matches `is_fresh`.
- The displayed date/time is local time (the backend stores UTC).

---

## Test 5: Login modal
**Steps:** with the gateway running but **not** logged in (or after the ~24 h session expiry),
click **Refresh**. (To fake it, override the `/refresh` response with status 401 in DevTools.)

**Expected:**
- Modal titled **IB Session Expired** with **Open Gateway Login** and **Cancel**.
- The dashboard stays up, switching to the yellow "not logged in" banner.
- **Open Gateway Login** opens `https://localhost:5000` in a popup and sets
  `sessionStorage.ib_login_pending = "true"`.
- **Cancel** closes the modal.

---

## Test 6: Toast auto-dismiss
**Expected:** any toast disappears after ~4 seconds with no click.

---

## Test 7: Closed-position filtering
**Setup:**
```powershell
python -c "import sqlite3; c=sqlite3.connect('ib_positions.db'); c.execute(\"INSERT INTO positions (conid, symbol, type, quantity, account_id, is_closed, closed_at) VALUES (12345, 'TEST', 'STK', 10, 'U1234567', 1, CURRENT_TIMESTAMP)\"); c.commit()"
```

**Steps:** reload the page.

**Expected:**
- `TEST` is not in either table and not in the `/cached` response.
- Status bar closed count goes up by one.

---

## Test 8: Greeks display for options
**Expected (Options table):**
- Δ Γ Θ ν shown to 4 decimals; missing values show `—`.
- IV as a percentage; orange above 50 %, yellow above 30 %.
- Stocks show no Greeks.

---

## Test 9: Fractional shares
**Setup:** the VTI insert under [Test data](#test-data).

**Expected:**
- `/cached` returns `"quantity": 10.5` — not 10 or 11.
- The Equities table shows VTI with quantity 10.5 (whole numbers show without decimals).

---

## Test 10: SSE stream
**Steps:** DevTools → Network → filter `stream` → open the EventSource → **EventStream** tab.

**Expected:**
- Opens only once IB is logged in.
- One message immediately on connect, then one every **600 s** (10 min).
- Each message is `{positions, pnl}` with live IB data, or `{error}` if IB failed — the backend
  never substitutes cached positions. The stream doesn't write to SQLite; Refresh does.
- The backend tickles the IB session on every iteration; the frontend also tickles every 55 s.

---

## Test 11: Network error handling
**Steps:** DevTools → Network → **Offline**, then click **Refresh**.

**Expected:**
- Red toast `Sync failed: Failed to fetch`.
- Button returns to `↺ Refresh` — not stuck on `Syncing…`.
- Going back online and clicking Refresh works.

---

## Test 12: Login-pending flag
**Steps:** after Test 5, check DevTools → Application → **Session Storage**.

**Expected:**
- `ib_login_pending = true` after clicking **Open Gateway Login**.
- After logging in in the popup, within ~5 s the auth poll notices, the banner disappears, one
  automatic Refresh runs (green toast), and the flag is cleared.

---

## Checklist

- [ ] 1 Cached load
- [ ] 2 Refresh, gateway down / 2b live
- [ ] 3 409 rapid refresh
- [ ] 4 Freshness badge
- [ ] 5 Login modal
- [ ] 6 Toast auto-dismiss
- [ ] 7 Closed-position filtering
- [ ] 8 Greeks
- [ ] 9 Fractional shares
- [ ] 10 SSE stream
- [ ] 11 Network errors
- [ ] 12 Login-pending flag
