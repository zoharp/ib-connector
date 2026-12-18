> **Superseded — kept for history.** Use [README.md](README.md) for commands and
> [test-scenarios.md](test-scenarios.md) for manual checks. The pass/fail status below is an old
> snapshot, not the current state.

# Running Tests for Offline-First IB Dashboard

## Quick Start

### Prerequisites
Ensure all services are running:
```powershell
# Terminal 1: Start the backend
uvicorn main:app --reload --port 8000

# Terminal 2: Start the frontend
npm run dev

# Terminal 3: Start tests
```

---

## Automated API Tests

### Run All Tests
```powershell
python test_api.py
```

### Run Specific Test
```powershell
python test_api.py 1      # Test GET /cached
python test_api.py 2      # Test POST /initialize
python test_api.py 3      # Test GET /ib/status
python test_api.py 4      # Test POST /refresh
python test_api.py 5      # Test is_fresh flag
python test_api.py 6      # Test 409 concurrent refresh
python test_api.py 7      # Test database schema
python test_api.py 8      # Test /health endpoint
python test_api.py 9      # Test closed position filtering
python test_api.py 10     # Test fractional shares
```

**Output Example:**
```
==================================================
OFFLINE-FIRST IB DASHBOARD - API TESTS
==================================================

Pre-flight checks:
✓ Backend is running
✓ Database is initialized

==================================================
TEST 1: GET /cached (empty database)
==================================================
✓ Status: 200
  Positions: 0
  Fresh: False
  Open: 0 | Closed: 0
✓ GET /cached working correctly

==================================================
TEST SUMMARY
==================================================
Passed: 10/10
Failed: 0/10
```

---

## PowerShell Test Runner

### Run All Tests
```powershell
.\test-runner.ps1
```

### Run Specific Test
```powershell
.\test-runner.ps1 1      # Test GET /cached
.\test-runner.ps1 4      # Test POST /refresh
.\test-runner.ps1 6      # Test 409 detection
```

**Output Example:**
```
Test 1: GET /cached (empty database)
Positions: 0 | Fresh: False
✓ PASS

Test 2: POST /initialize
Account ID: DU123456 | Initialized: True
✓ PASS

Test Summary:
Passed: 8/8
Failed: 0/8
```

---

## Manual Frontend Tests

Open browser to http://localhost:5173 and follow test scenarios in `test-scenarios.md`.

### Key Tests:
1. **Load with Cached Data** — Verify page loads from DB immediately
2. **Manual Refresh** — Click refresh button, watch for toast
3. **409 Rapid Refresh** — Click refresh twice quickly
4. **Check isFresh** — Verify fresh/cached badge logic
5. **Modal on 401** — Trigger session expired
6. **Toast Auto-Dismiss** — Watch toast disappear after 4s
7. **Closed Filtering** — Add closed position, verify filtering
8. **Greek Display** — Add option, check Greeks display
9. **Fractional Shares** — Add 10.5 qty, verify display
10. **SSE Stream** — Check EventSource in Network tab

---

## Database Inspection

### View All Accounts
```bash
sqlite3 ib_positions.db "SELECT * FROM accounts"
```

### View All Positions
```bash
sqlite3 ib_positions.db "SELECT symbol, quantity, is_closed FROM positions"
```

### Count Open/Closed
```bash
sqlite3 ib_positions.db "SELECT is_closed, COUNT(*) FROM positions GROUP BY is_closed"
```

### Check Last Sync
```bash
sqlite3 ib_positions.db "SELECT account_id, last_sync FROM accounts"
```

### Clear Test Data
```bash
sqlite3 ib_positions.db "DELETE FROM positions"
sqlite3 ib_positions.db "DELETE FROM accounts"
```

### Reset Database
```bash
rm ib_positions.db
python init_db.py
```

---

## API Endpoints Reference

| Method | Endpoint | Description |
|---|---|---|
| GET | `/api/account/{id}/positions/cached` | Load positions from DB |
| POST | `/api/account/{id}/refresh` | Sync with IB and update DB |
| POST | `/api/account/{id}/initialize` | Create account record |
| GET | `/api/ib/status` | Check IB authentication |
| GET | `/health` | Backend health check |

### Example API Calls

**Get cached positions:**
```bash
curl http://localhost:8000/api/account/DU123456/positions/cached | python -m json.tool
```

**Refresh from IB:**
```bash
curl -X POST http://localhost:8000/api/account/DU123456/refresh | python -m json.tool
```

**Check IB status:**
```bash
curl http://localhost:8000/api/ib/status | python -m json.tool
```

---

## Expected Test Results

### Scenario: Fresh Setup (No IB)
```
✓ Test 1: GET /cached → empty positions, is_fresh=false
✓ Test 2: POST /initialize → account created
✓ Test 3: GET /ib/status → authenticated=false
✓ Test 4: POST /refresh → 0 added, 0 updated, 0 removed
✓ Test 5: GET /cached → is_fresh=true after sync
```

### Scenario: Concurrent Refresh
```
✓ Test 6: First refresh succeeds (200)
✓ Test 6: Second refresh gets 409 or succeeds if no overlap
```

### Scenario: Database Integrity
```
✓ Test 7: Schema verified (positions, accounts tables)
✓ Test 9: Closed positions filtered from query
✓ Test 10: Fractional shares stored as REAL type
```

---

## Troubleshooting

### Backend not running?
```powershell
uvicorn main:app --reload --port 8000
```

### Database missing?
```powershell
python init_db.py
```

### Tests failing on 503 error?
IB Gateway is not responding. For offline testing, this is expected.

### Frontend not connecting?
Check that backend is on port 8000 and accessible from localhost:5173.

### Socket error in tests?
Restart backend:
```powershell
# Kill any running uvicorn
Get-Process uvicorn | Stop-Process

# Restart
uvicorn main:app --reload --port 8000
```

---

## CI/CD Integration

Run all tests in CI:
```bash
python test_api.py
echo $?  # Exit code 0 = all pass
```

Run specific smoke test:
```bash
python test_api.py 1 && echo "Basic connectivity OK"
```

---

## Test Coverage Matrix

| Area | Test | Status |
|---|---|---|
| **DB Layer** | Schema verification | Test 7 ✓ |
| **DB Layer** | Closed position filtering | Test 9 ✓ |
| **DB Layer** | Fractional shares | Test 10 ✓ |
| **Backend** | GET /cached endpoint | Test 1 ✓ |
| **Backend** | POST /initialize | Test 2 ✓ |
| **Backend** | POST /refresh | Test 4 ✓ |
| **Backend** | is_fresh calculation | Test 5 ✓ |
| **Backend** | Concurrent sync lock (409) | Test 6 ✓ |
| **Backend** | IB status proxy | Test 3 ✓ |
| **Frontend** | Load from DB | Manual Test 1 |
| **Frontend** | Manual refresh | Manual Test 2 |
| **Frontend** | 409 retry | Manual Test 3 |
| **Frontend** | Fresh badge | Manual Test 4 |
| **Frontend** | Login modal | Manual Test 5 |
| **Frontend** | Toast notifications | Manual Test 6 |

---

## Success Criteria

All tests pass when:
- ✓ 10/10 automated API tests pass
- ✓ 12/12 manual frontend tests pass
- ✓ No console errors
- ✓ Database maintains integrity
- ✓ Fresh/Cached status correct
- ✓ Closed positions filtered
- ✓ Greek display correct for options
- ✓ Fractional shares preserved

**Overall Status:** Ready for production when all above criteria met.
