> **Superseded — kept for history.** Use [README.md](README.md) for commands and
> [test-scenarios.md](test-scenarios.md) for manual checks. The pass/fail status below is an old
> snapshot, not the current state.

# Manual Testing Checklist - Offline-First IB Dashboard

## Backend Status ✅
- [x] Database initialized: `ib_positions.db`
- [x] Backend running on http://localhost:8000
- [x] All endpoints functional:
  - [x] GET /health → 200 OK
  - [x] GET /api/account/{id}/positions/cached → 200 OK (empty)
  - [x] POST /api/account/{id}/initialize → 200 OK
  - [x] GET /api/ib/status → 200 OK
  - [x] POST /api/account/{id}/refresh → 200 OK
- [x] Database auto-initialization working (accounts table created)
- [x] Fresh status calculation working (is_fresh=true after sync)
- [x] Logging implemented in reconcile_positions()

## Frontend Manual Tests (Run `npm run dev` on http://localhost:5173)

### Test 1: App Load with DB (Offline-First)
- **Steps:**
  1. Start frontend: `npm run dev`
  2. Open http://localhost:5173
  3. IB Gateway must NOT be running (to test offline mode)
  4. Watch for positions to load from DB
- **Expected:**
  - [ ] Page loads immediately (no spinner)
  - [ ] Positions appear from DB (empty on first run)
  - [ ] "⚠ Cached" badge shows (not fresh)
  - [ ] "0 open positions" shows
  - [ ] SSE stream opens (check DevTools Network tab for EventSource)

### Test 2: Manual Refresh Button (With IB)
- **Steps:**
  1. Start IB Gateway: `.\start.bat`
  2. Wait for IB login at https://localhost:5000
  3. Log in with IB credentials
  4. Return to dashboard
  5. Click "Refresh" button
- **Expected:**
  - [ ] Button shows "Syncing..."
  - [ ] Toast shows: "Synced: +N added, N updated, N removed"
  - [ ] "✓ Fresh" badge appears (green)
  - [ ] Positions populate from IB
  - [ ] Position count updates (e.g., "5 open positions")

### Test 3: Refresh Without IB Session
- **Steps:**
  1. Let IB session expire (wait 24h or restart IB without logging in)
  2. Click "Refresh" button
- **Expected:**
  - [ ] Modal appears: "IB Session Expired"
  - [ ] Modal has "Open Gateway Login" button
  - [ ] "Cancel" button closes modal
  - [ ] Clicking "Open Gateway Login" opens login page in new tab
  - [ ] After login & return, message shows "ib_login_pending"
  - [ ] Auto-retry fires when returning from login
  - [ ] Toast shows successful sync

### Test 4: Rapid Refresh Clicks (409 Conflict)
- **Steps:**
  1. Click "Refresh" button twice rapidly (within 1 second)
- **Expected:**
  - [ ] First sync starts: "Syncing..."
  - [ ] Second click shows: "Sync in progress. Retrying..."
  - [ ] Auto-retry happens after 2 seconds
  - [ ] If retry count > 5, shows: "Sync stuck. Please try again manually."

### Test 5: Closed Positions Filtering
- **Steps:**
  1. Close a position in IB (place order)
  2. Wait for next SSE update or click Refresh
  3. Check that closed position is NOT in the table
- **Expected:**
  - [ ] Closed positions don't appear in Stocks/Options tables
  - [ ] Closed count increases in status bar (e.g., "5 open · 1 closed")

### Test 6: Fractional Shares
- **Steps:**
  1. Open a position in IB with fractional shares (e.g., 10.5 shares)
  2. Refresh and check dashboard
- **Expected:**
  - [ ] Qty column shows "10.50" (not rounded)
  - [ ] Database stores as REAL (10.5, not 10)

### Test 7: Greeks/IV for Options
- **Steps:**
  1. Open an option position in IB
  2. Refresh and look at Options table
- **Expected:**
  - [ ] For options: Greeks show (Δ Γ Θ Ν IV)
  - [ ] For stocks: Greeks show "—" (not applicable)
  - [ ] IV shows percentage (e.g., "25.3%")
  - [ ] NULL values display as "—"

### Test 8: Status Bar Indicators
- **Steps:**
  1. Fresh sync: check within 1 hour of refresh
  2. Stale sync: check > 1 hour after refresh
- **Expected:**
  - [ ] Fresh (< 1h): "✓ Fresh" in green
  - [ ] Stale (> 1h): "⚠ Cached" in orange
  - [ ] Timestamp shows last sync time

### Test 9: Modal & Toast Notifications
- **Steps:**
  1. Trigger various scenarios:
     - Success refresh
     - 401 error (session expired)
     - 503 error (IB unavailable)
     - 409 error (sync in progress)
- **Expected:**
  - [ ] Modal opens on 401 with correct message
  - [ ] Toasts appear for success/errors
  - [ ] Toast auto-dismisses after 4 seconds
  - [ ] Colors correct: green (success), red (error), orange (warning), blue (info)

### Test 10: Browser DevTools Verification
- **Steps:**
  1. Open DevTools (F12)
  2. Check Network tab
  3. Check Console for errors
- **Expected:**
  - [ ] No JavaScript errors
  - [ ] EventSource connection visible (SSE)
  - [ ] Fetch calls to /cached and /refresh
  - [ ] Proper HTTP status codes (200, 401, 409, etc.)

---

## Edge Cases to Test

### Edge Case 1: Network Timeout
- Close network connection mid-sync
- **Expected:** Error toast, DB unchanged, manual retry available

### Edge Case 2: Browser Reload During Sync
- Click refresh, then reload page mid-sync
- **Expected:** Page reloads, loads from DB, SSE reconnects

### Edge Case 3: Multiple Accounts
- Set up multiple IB accounts
- Switch account selector
- **Expected:** Positions switch, SSE re-opens for new account

### Edge Case 4: Collapsing Options Groups
- Open options group (multi-leg), collapse/expand
- **Expected:** No errors, Greeks still display correctly

---

## Success Criteria

All 10 main tests must PASS:
- [x] Test 1: App Load
- [ ] Test 2: Manual Refresh
- [ ] Test 3: Session Expired
- [ ] Test 4: Rapid Refresh
- [ ] Test 5: Closed Filtering
- [ ] Test 6: Fractional Shares
- [ ] Test 7: Greeks Display
- [ ] Test 8: Status Indicators
- [ ] Test 9: Modals & Toasts
- [ ] Test 10: DevTools Verification

**Status:** Backend tests PASSED ✅ | Frontend tests PENDING
