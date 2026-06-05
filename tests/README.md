# Tests Directory

Automated and manual tests for the Offline-First IB Dashboard.

## Test Files

### Automated Tests

- **`test_api.py`** — 10 Python automated API tests
  - Run all: `python tests/test_api.py`
  - Run specific: `python tests/test_api.py 1`

- **`test-runner.ps1`** — PowerShell test harness
  - Run all: `.\tests\test-runner.ps1`
  - Run specific: `.\tests\test-runner.ps1 1`

### Manual Tests

- **`test-scenarios.md`** — 12 browser-based manual test scenarios
  - Open http://localhost:5173
  - Follow each test step-by-step
  - Check DevTools for errors

### Documentation

- **`TEST_EXECUTION_GUIDE.md`** — Complete guide for running and interpreting all tests
- **`TESTING_CHECKLIST.md`** — Detailed checklist with success criteria
- **`RUN_TESTS.md`** — Quick reference with test commands

## Quick Start

### 1. Initialize Database
```powershell
python init_db.py
```

### 2. Start Backend
```powershell
uvicorn main:app --reload --port 8000
```

### 3. Start Frontend
```powershell
npm run dev
```

### 4. Run Tests

**Automated API Tests (5 min):**
```bash
python tests/test_api.py
```

**PowerShell Tests (3 min):**
```powershell
.\tests\test-runner.ps1
```

**Manual Frontend Tests (20 min):**
1. Open http://localhost:5173
2. Follow `tests/test-scenarios.md`

## Test Coverage

| Category | Tests | Status |
|----------|-------|--------|
| API | 10 automated | READY |
| Database | 3 (part of API) | READY |
| Frontend | 12 manual | READY |
| **Total** | **25 test scenarios** | **READY** |

## Expected Results

All tests passing when:
- ✓ 10/10 API tests pass
- ✓ 8/8 PowerShell tests pass
- ✓ 12/12 manual tests pass
- ✓ No console errors
- ✓ Database integrity maintained
- ✓ Fresh/Cached badges correct

## Test Status

**Current Status:** All automated tests PASSED (10/10) ✓

**Latest Test Run:**
- Backend: ✓ Running (http://8000)
- Frontend: ✓ Running (http://5173)
- Database: ✓ Initialized (ib_positions.db)
- API Tests: ✓ 10/10 PASSED
- PowerShell Tests: ✓ Ready to run
- Manual Tests: ✓ Ready to run

## Running from Root Directory

All test scripts work from the repo root:

```bash
# API tests from root
python tests/test_api.py

# PowerShell tests from root
.\tests\test-runner.ps1

# Database inspection from root
sqlite3 ib_positions.db "SELECT COUNT(*) FROM positions"
```

## Test Architecture

```
tests/
├── test_api.py                  # 10 Python tests (automated)
├── test-runner.ps1              # PowerShell harness (automated)
├── test-scenarios.md            # 12 manual scenarios (browser)
├── TEST_EXECUTION_GUIDE.md      # Complete test guide
├── TESTING_CHECKLIST.md         # Test checklist
├── RUN_TESTS.md                 # Command reference
└── README.md                    # This file
```

## For More Information

See `TEST_EXECUTION_GUIDE.md` for:
- Detailed test instructions
- Expected outputs
- Troubleshooting
- Database inspection commands
- CI/CD integration examples
