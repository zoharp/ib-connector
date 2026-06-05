# Manual Frontend Test Scenarios

Run these in your browser while frontend is running on http://localhost:5173

## Test 1: Load with Cached Data
**Steps:**
1. Open DevTools (F12)
2. Go to Network tab
3. Open http://localhost:5173
4. Check browser console for errors

**Expected:**
- ✓ Page loads immediately (no spinner > 1s)
- ✓ "⚠ Cached" badge visible
- ✓ "0 open positions" shows
- ✓ EventSource connection visible in Network tab
- ✓ No console errors

**Verify:** Check DevTools → Network → filter "stream" → should see EventSource connection

---

## Test 2: Manual Refresh (IB Offline)
**Steps:**
1. Click the "Refresh" button in status bar
2. Watch for response

**Expected:**
- ✓ Button shows "Syncing..." (briefly)
- ✓ Toast appears: "Synced: 0 added, 0 updated, 0 removed"
- ✓ No errors in console

---

## Test 3: 409 Rapid Refresh
**Steps:**
1. Click "Refresh" button
2. Click again immediately (within 1 second)
3. Watch console and UI

**Expected:**
- ✓ First sync starts: "Syncing..."
- ✓ Second click: toast shows "Sync in progress. Retrying..."
- ✓ Auto-retry happens after ~2 seconds
- ✓ Final toast shows sync result

---

## Test 4: Check isFresh Calculation
**Steps:**
1. Get timestamp from GET /cached response
2. Calculate: `now - timestamp > 1 hour`
3. Check "✓ Fresh" vs "⚠ Cached" badge

**Expected:**
- ✓ Fresh (< 1h): green "✓ Fresh" badge
- ✓ Stale (> 1h): orange "⚠ Cached" badge

**Verify:** Use Network tab to see:
```json
{
  "is_fresh": true,
  "last_synced": "2026-06-05 01:54:37"
}
```

---

## Test 5: Modal Visibility
**Steps:**
1. Mock a 401 response for /refresh
   - DevTools → right-click on fetch → Override response
   - Set status 401, body `{"detail":"Unauthorized"}`
2. Click "Refresh" button
3. Check modal appears

**Expected:**
- ✓ Modal overlay shows
- ✓ Title: "IB Session Expired"
- ✓ "Open Gateway Login" button visible
- ✓ "Cancel" button closes modal

---

## Test 6: Toast Auto-Dismiss
**Steps:**
1. Click "Refresh" button
2. Watch the toast message
3. Count seconds until it disappears

**Expected:**
- ✓ Toast appears on screen
- ✓ Auto-dismisses after ~4 seconds
- ✓ No manual close needed

---

## Test 7: Closed Position Filtering
**Setup:** Manually add a closed position to DB:
```bash
sqlite3 ib_positions.db "INSERT INTO positions (conid, symbol, type, quantity, account_id, is_closed, closed_at) VALUES (12345, 'TEST', 'STK', 10, 'DU123456', 1, CURRENT_TIMESTAMP)"
```

**Steps:**
1. Reload page
2. Check Stocks table
3. Look for "TEST" position

**Expected:**
- ✓ TEST position NOT in Stocks table
- ✓ Status bar shows: "0 open · 1 closed"
- ✓ SQL query filtered by `is_closed=0`

---

## Test 8: Greek Display for Options
**Setup:** Manually add an option to DB:
```bash
sqlite3 ib_positions.db "INSERT INTO positions (conid, symbol, type, quantity, delta, gamma, theta, vega, iv, expiry_date, account_id) VALUES (99999, 'SPY 250620 C500', 'OPT', 1, 0.5, 0.02, -0.05, 0.1, 0.25, '2025-06-20', 'DU123456')"
```

**Steps:**
1. Reload page
2. Check Options table
3. Look for Greeks columns (Δ Γ Θ Ν IV)

**Expected:**
- ✓ Options row shows Greeks: 0.5 | 0.02 | -0.05 | 0.1 | 25%
- ✓ IV displays as percentage with color (orange if > 50%, yellow if > 30%)

---

## Test 9: Fractional Shares
**Setup:** Add fractional share:
```bash
sqlite3 ib_positions.db "INSERT INTO positions (conid, symbol, type, quantity, account_id) VALUES (77777, 'VTI', 'STK', 10.5, 'DU123456')"
```

**Steps:**
1. Reload page
2. Look for VTI position
3. Check Qty column

**Expected:**
- ✓ Shows "10.50" (not rounded to 10 or 11)
- ✓ Stored as REAL in database

---

## Test 10: SSE Stream Updates (Keep-Alive)
**Steps:**
1. Open DevTools → Network
2. Filter "stream"
3. Expand the EventSource connection
4. Watch for data messages

**Expected:**
- ✓ EventSource connection shows "active" or "connected"
- ✓ Messages appear every ~5 seconds
- ✓ Each message contains positions and pnl JSON

---

## Test 11: Network Error Handling
**Setup:** Disable network or mock error:
1. DevTools → Network → Offline

**Steps:**
1. Click "Refresh" button
2. Watch for error handling

**Expected:**
- ✓ Toast shows error message
- ✓ Button returns to normal (not stuck in "Syncing...")
- ✓ Can retry manually

---

## Test 12: LocalStorage Flags
**Steps:**
1. Open DevTools → Application → LocalStorage
2. Look for `ib_login_pending` flag after 401 error

**Expected:**
- ✓ Flag exists after login modal (401 error)
- ✓ Flag cleared after successful refresh post-login

---

## Checklist

- [ ] Test 1: Load with Cached Data — PASS
- [ ] Test 2: Manual Refresh (IB Offline) — PASS
- [ ] Test 3: 409 Rapid Refresh — PASS
- [ ] Test 4: Check isFresh Calculation — PASS
- [ ] Test 5: Modal Visibility — PASS
- [ ] Test 6: Toast Auto-Dismiss — PASS
- [ ] Test 7: Closed Position Filtering — PASS
- [ ] Test 8: Greek Display for Options — PASS
- [ ] Test 9: Fractional Shares — PASS
- [ ] Test 10: SSE Stream Updates — PASS
- [ ] Test 11: Network Error Handling — PASS
- [ ] Test 12: LocalStorage Flags — PASS

**Status:** Ready for manual testing
