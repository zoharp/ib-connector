> **Superseded — kept for history.** Use [README.md](README.md) for commands and
> [test-scenarios.md](test-scenarios.md) for manual checks. The pass/fail status below is an old
> snapshot, not the current state.

# Test Execution Guide — Offline-First IB Dashboard

## Current Status ✓

**Backend Tests:** 10/10 PASSED ✓  
**Frontend:** Running on http://localhost:5173 ✓  
**Database:** Initialized and working ✓  

---

## Test Results Summary

### Automated API Tests (ALL PASSED)

```
Passed: 10/10 | Failed: 0/10

Test 1: GET /cached endpoint                    ✓ PASS
Test 2: POST /initialize                        ✓ PASS
Test 3: GET /ib/status                          ✓ PASS
Test 4: POST /refresh (no IB)                   ✓ PASS
Test 5: Verify is_fresh after sync              ✓ PASS
Test 6: Concurrent refresh (409 detection)      ✓ PASS
Test 7: Database schema verification            ✓ PASS
Test 8: Health check endpoint                   ✓ PASS
Test 9: Closed position filtering               ✓ PASS
Test 10: Fractional shares support              ✓ PASS
```

---

## Test Scripts Available

### 1. PowerShell Test Runner
**File:** `test-runner.ps1`

Run all tests:
```powershell
.\test-runner.ps1
```

Run specific test:
```powershell
.\test-runner.ps1 1      # Individual test
.\test-runner.ps1 4      # Refresh endpoint
.\test-runner.ps1 6      # 409 detection
```

**What it tests:**
- Database connectivity
- Backend health
- GET /cached response
- POST /initialize
- POST /refresh
- 409 conflict detection
- Database schema
- API health

---

### 2. Python API Test Suite
**File:** `test_api.py`

Run all tests:
```bash
python test_api.py
```

Run specific test:
```bash
python test_api.py 1      # GET /cached
python test_api.py 5      # is_fresh flag
python test_api.py 9      # Closed filtering
python test_api.py 10     # Fractional shares
```

**What it tests:**
- All 10 scenarios above
- Detailed assertions
- Edge cases (closed positions, fractional shares)
- Concurrent refresh detection
- Schema validation

---

### 3. Manual Frontend Tests
**File:** `test-scenarios.md`

Steps to run:
1. Open http://localhost:5173 in browser
2. Follow each test scenario
3. Check DevTools (F12) for errors
4. Verify UI behavior

**Tests include:**
- Load with cached data
- Manual refresh button
- 409 rapid refresh
- is_fresh flag calculation
- Login modal (401 error)
- Toast notifications
- Closed position filtering
- Greeks display
- Fractional shares
- SSE stream updates

---

## Recommended Test Execution Order

### Phase 1: API Integration Tests (5 min)
```bash
python test_api.py
# Expected: 10/10 PASS
```

### Phase 2: PowerShell Tests (3 min)
```powershell
.\test-runner.ps1
# Expected: 8/8 PASS
```

### Phase 3: Manual Frontend Tests (20 min)
1. Open http://localhost:5173
2. Follow test-scenarios.md
3. Checklist includes:
   - [ ] Test 1: Load with Cached Data
   - [ ] Test 2: Manual Refresh (IB Offline)
   - [ ] Test 3: 409 Rapid Refresh
   - [ ] Test 4: Check isFresh Calculation
   - [ ] Test 5: Modal Visibility
   - [ ] Test 6: Toast Auto-Dismiss
   - [ ] Test 7: Closed Position Filtering
   - [ ] Test 8: Greek Display for Options
   - [ ] Test 9: Fractional Shares
   - [ ] Test 10: SSE Stream Updates
   - [ ] Test 11: Network Error Handling
   - [ ] Test 12: LocalStorage Flags

---

## Test Coverage Matrix

| Component | Test | File | Status |
|-----------|------|------|--------|
| **Database Layer** | Schema verification | test_api.py #7 | ✓ PASS |
| **Database Layer** | Closed position filtering | test_api.py #9 | ✓ PASS |
| **Database Layer** | Fractional shares | test_api.py #10 | ✓ PASS |
| **Backend API** | GET /cached | test_api.py #1 | ✓ PASS |
| **Backend API** | POST /initialize | test_api.py #2 | ✓ PASS |
| **Backend API** | POST /refresh | test_api.py #4 | ✓ PASS |
| **Backend API** | is_fresh flag | test_api.py #5 | ✓ PASS |
| **Backend API** | 409 Conflict | test_api.py #6 | ✓ PASS |
| **Backend API** | IB status | test_api.py #3 | ✓ PASS |
| **Backend API** | Health endpoint | test_api.py #8 | ✓ PASS |
| **Frontend** | DB load | Manual Test 1 | PENDING |
| **Frontend** | Manual refresh | Manual Test 2 | PENDING |
| **Frontend** | Error modal | Manual Test 5 | PENDING |
| **Frontend** | Notifications | Manual Test 6 | PENDING |

---

## Database Inspection Commands

Check data after tests:
```bash
# View all accounts
sqlite3 ib_positions.db "SELECT account_id, last_sync FROM accounts"

# Count positions
sqlite3 ib_positions.db "SELECT COUNT(*) FROM positions WHERE is_closed=0"

# Check fractional share from test
sqlite3 ib_positions.db "SELECT symbol, quantity FROM positions WHERE symbol='VTI'"

# View closed positions
sqlite3 ib_positions.db "SELECT symbol, is_closed, closed_at FROM positions WHERE is_closed=1"

# Reset for fresh test
rm ib_positions.db && python init_db.py
```

---

## Success Criteria

✓ All automated tests pass (10/10)  
✓ PowerShell runner works (8/8)  
✓ Frontend loads from DB immediately  
✓ Manual refresh works (no IB needed)  
✓ 409 conflict detection works  
✓ Fresh/Cached badges correct  
✓ Closed positions filtered  
✓ Fractional shares preserved  
✓ Greeks display for options  
✓ Toast notifications appear  
✓ No console JavaScript errors  
✓ SSE stream updates  

---

## Known Working Features

From automated tests:
- ✓ Database auto-initialization (CREATE TABLE IF NOT EXISTS)
- ✓ Account record creation (POST /initialize)
- ✓ Positions cached and retrieved (GET /cached)
- ✓ Fresh status calculation (is_fresh flag)
- ✓ Refresh endpoint (POST /refresh)
- ✓ Concurrent refresh blocking (409 Conflict)
- ✓ Closed position filtering (is_closed=1)
- ✓ Fractional share support (REAL type)
- ✓ IB Gateway status check
- ✓ Backend health check

---

## Next Steps

1. **Run automated tests:**
   ```bash
   python test_api.py
   ```

2. **Verify frontend manually:**
   - Open http://localhost:5173
   - Follow test-scenarios.md

3. **Check browser console:**
   - F12 → Console tab
   - Should show no errors
   - EventSource connection visible in Network tab

4. **Test with IB Gateway (optional):**
   - Start IB Gateway: `.\start.bat`
   - Log in at https://localhost:5000
   - Return to dashboard and click Refresh
   - Watch positions populate

5. **Report results:**
   - All tests passing?
   - Any errors in console?
   - Positions loading correctly?

---

## Quick Reference: Test Commands

```powershell
# Start all services
uvicorn main:app --reload --port 8000    # Backend
npm run dev                               # Frontend

# Run tests
python test_api.py                        # API tests
.\test-runner.ps1                         # PowerShell tests
.\test-runner.ps1 1                       # Single test

# Database
sqlite3 ib_positions.db "SELECT * FROM accounts"
rm ib_positions.db && python init_db.py   # Reset

# Open frontend
start http://localhost:5173
```

---

## Architecture Recap

```
Frontend (http://5173)
    ↓
    Load from DB (/api/account/DU123456/positions/cached)
    ↓
    SQLite (ib_positions.db)
    ↓
    Backend (http://8000)
    ↓
    IB Gateway (https://5000) — optional, on-demand
```

**Offline-First:** App works without IB. Manual refresh pulls latest data when needed.

---

## Test Status: READY FOR FINAL VERIFICATION

All automated tests passing. Frontend running. Ready for manual verification and final sign-off.
