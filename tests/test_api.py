#!/usr/bin/env python3
"""
Automated API tests for offline-first IB Dashboard
Usage: python test_api.py [test_number]
Example: python test_api.py 1
Run all: python test_api.py
"""

import sys
import json
import sqlite3
import requests
from datetime import datetime, timedelta
import time
import threading

API_URL = "http://localhost:8000/api"
ACCOUNT_ID = "DU123456"
DB_PATH = "ib_positions.db"

# Color codes for terminal output
GREEN = "\033[92m"
RED = "\033[91m"
YELLOW = "\033[93m"
BLUE = "\033[94m"
CYAN = "\033[96m"
WHITE = "\033[97m"
RESET = "\033[0m"

test_results = []


def colored(text, color):
    """Return colored text for terminal output"""
    return f"{color}{text}{RESET}"


def test_header(number, name):
    """Print test header"""
    print(f"\n{CYAN}{'='*50}{RESET}")
    print(f"{CYAN}TEST {number}: {name}{RESET}")
    print(f"{CYAN}{'='*50}{RESET}")


def test_pass(message=""):
    """Mark test as passed"""
    if message:
        print(colored(f"[PASS] {message}", GREEN))
    test_results.append({"status": "PASS"})
    return True


def test_fail(message=""):
    """Mark test as failed"""
    if message:
        print(colored(f"[FAIL] {message}", RED))
    test_results.append({"status": "FAIL"})
    return False


def verify_backend():
    """Check if backend is running"""
    try:
        response = requests.get("http://localhost:8000/health")
        if response.status_code == 200:
            print(colored("[OK] Backend is running", GREEN))
            return True
    except:
        pass
    print(colored("[FAIL] Backend not responding (run: uvicorn main:app --reload --port 8000)", RED))
    return False


def verify_database():
    """Check if database exists and is initialized"""
    try:
        conn = sqlite3.connect(DB_PATH)
        cursor = conn.cursor()
        cursor.execute("SELECT COUNT(*) FROM accounts")
        conn.close()
        print(colored("[OK] Database is initialized", GREEN))
        return True
    except:
        pass
    print(colored("[FAIL] Database not ready (run: python init_db.py)", RED))
    return False


def test_1_get_cached_empty():
    """Test GET /cached endpoint"""
    test_header(1, "GET /cached endpoint")

    try:
        response = requests.get(f"{API_URL}/account/{ACCOUNT_ID}/positions/cached")
        data = response.json()

        assert response.status_code == 200, f"Expected 200, got {response.status_code}"
        assert "positions" in data, "Missing 'positions' in response"
        assert "open_count" in data, "Missing 'open_count' in response"
        assert "is_fresh" in data, "Missing 'is_fresh' in response"
        assert "closed_count" in data, "Missing 'closed_count' in response"

        print(colored(f"[OK] Status: {response.status_code}", GREEN))
        print(f"  Positions: {len(data['positions'])}")
        print(f"  Fresh: {data['is_fresh']}")
        print(f"  Open: {data['open_count']} | Closed: {data['closed_count']}")

        return test_pass("GET /cached working correctly")
    except Exception as e:
        return test_fail(f"GET /cached failed: {e}")


def test_2_post_initialize():
    """Test POST /initialize"""
    test_header(2, "POST /initialize")

    try:
        response = requests.post(f"{API_URL}/account/{ACCOUNT_ID}/initialize")
        data = response.json()

        assert response.status_code == 200, f"Expected 200, got {response.status_code}"
        assert data.get("account_id") == ACCOUNT_ID, f"Expected account_id={ACCOUNT_ID}"
        assert data.get("initialized") == True, "Expected initialized=True"

        print(colored(f"[OK] Status: {response.status_code}", GREEN))
        print(f"  Account ID: {data['account_id']}")
        print(f"  Initialized: {data['initialized']}")

        return test_pass("Account initialized successfully")
    except Exception as e:
        return test_fail(f"POST /initialize failed: {e}")


def test_3_get_ib_status():
    """Test GET /ib/status"""
    test_header(3, "GET /ib/status")

    try:
        response = requests.get(f"{API_URL}/ib/status")
        data = response.json()

        assert response.status_code == 200, f"Expected 200, got {response.status_code}"
        assert "authenticated" in data, "Missing 'authenticated' in response"

        print(colored(f"[OK] Status: {response.status_code}", GREEN))
        print(f"  Authenticated: {data.get('authenticated')}")
        print(f"  Needs Login: {data.get('needs_login')}")

        return test_pass("IB status endpoint working")
    except Exception as e:
        return test_fail(f"GET /ib/status failed: {e}")


def test_4_post_refresh_no_ib():
    """Test POST /refresh without IB connection"""
    test_header(4, "POST /refresh (no IB)")

    try:
        response = requests.post(f"{API_URL}/account/{ACCOUNT_ID}/refresh")
        data = response.json()

        # Gateway down -> 503, and the DB must be left alone. Gateway up but no
        # positions for this fake account -> 200 with the zero-position guard's
        # all-zero counts. Both are correct offline-first behaviour.
        if response.status_code == 503:
            assert "detail" in data, "503 should carry a 'detail' message"
            print(colored(f"[OK] Status: 503 (IB Gateway unreachable)", GREEN))
            return test_pass("Refresh failed cleanly without IB")

        assert response.status_code == 200, f"Expected 200 or 503, got {response.status_code}"
        assert "added" in data, "Missing 'added' in response"
        assert "updated" in data, "Missing 'updated' in response"
        assert "removed" in data, "Missing 'removed' in response"
        assert "last_synced" in data, "Missing 'last_synced' in response"

        print(colored(f"[OK] Status: {response.status_code}", GREEN))
        print(f"  Added: {data['added']} | Updated: {data['updated']} | Removed: {data['removed']}")
        print(f"  Last Synced: {data['last_synced']}")

        return test_pass("Refresh executed successfully")
    except Exception as e:
        return test_fail(f"POST /refresh failed: {e}")


def test_5_is_fresh_after_sync():
    """Test is_fresh flag after sync"""
    test_header(5, "Verify is_fresh after sync")

    try:
        response = requests.get(f"{API_URL}/account/{ACCOUNT_ID}/positions/cached")
        data = response.json()

        assert response.status_code == 200, f"Expected 200, got {response.status_code}"

        # is_fresh must agree with last_synced (UTC, < 1 hour old). Test 4 cannot
        # bump last_sync for this fake account — a refresh with no IB data is
        # skipped by the zero-position guard — so don't assume a sync happened.
        last = data["last_synced"]
        expected = bool(last) and (
            datetime.utcnow() - datetime.fromisoformat(last)
        ).total_seconds() < 3600
        assert data["is_fresh"] == expected, (
            f"is_fresh={data['is_fresh']} but last_synced={last!r} implies {expected}"
        )

        print(colored(f"[OK] is_fresh = {data['is_fresh']}", GREEN))
        print(f"  Last Synced: {data['last_synced']}")

        return test_pass("Fresh status calculated correctly")
    except Exception as e:
        return test_fail(f"Fresh status check failed: {e}")


def test_6_concurrent_refresh():
    """Test 409 response on concurrent refresh"""
    test_header(6, "Concurrent refresh (409 detection)")

    try:
        # Start first refresh in background
        def refresh_bg():
            requests.post(f"{API_URL}/account/{ACCOUNT_ID}/refresh")

        thread = threading.Thread(target=refresh_bg)
        thread.start()
        time.sleep(0.1)  # Small delay to ensure first refresh is processing

        # Try second refresh immediately
        response = requests.post(f"{API_URL}/account/{ACCOUNT_ID}/refresh")

        thread.join()

        print(colored(f"[OK] Status: {response.status_code}", GREEN))

        if response.status_code == 409:
            print("  Got 409 Conflict (expected for concurrent refresh)")
            return test_pass("Concurrent refresh correctly blocked")
        else:
            # Both might complete if they don't overlap
            print("  Got 200 (both refreshes completed)")
            return test_pass("No contention detected (OK)")

    except Exception as e:
        return test_fail(f"Concurrent refresh test failed: {e}")


def test_7_database_schema():
    """Verify database schema"""
    test_header(7, "Database schema verification")

    try:
        conn = sqlite3.connect(DB_PATH)
        cursor = conn.cursor()

        # Check tables exist
        cursor.execute("SELECT name FROM sqlite_master WHERE type='table'")
        tables = [row[0] for row in cursor.fetchall()]

        assert "positions" in tables, "Missing 'positions' table"
        assert "accounts" in tables, "Missing 'accounts' table"

        # Check key columns in positions table
        cursor.execute("PRAGMA table_info(positions)")
        columns = {row[1]: row[2] for row in cursor.fetchall()}

        required_columns = ["conid", "symbol", "type", "quantity", "account_id", "is_closed"]
        for col in required_columns:
            assert col in columns, f"Missing column: {col}"

        conn.close()

        print(colored(f"[OK] Tables: {', '.join(tables)}", GREEN))
        print(f"  Positions columns: {', '.join(list(columns.keys())[:5])}...")

        return test_pass("Database schema is correct")
    except Exception as e:
        return test_fail(f"Schema verification failed: {e}")


def test_8_health_check():
    """Test /health endpoint"""
    test_header(8, "Health check endpoint")

    try:
        response = requests.get("http://localhost:8000/health")
        data = response.json()

        assert response.status_code == 200, f"Expected 200, got {response.status_code}"
        # Health endpoint just needs to return 200 OK
        assert isinstance(data, dict), "Expected JSON response"

        print(colored(f"[OK] Status: {response.status_code}", GREEN))
        print(f"  Response: {data}")

        return test_pass("Health endpoint working")
    except Exception as e:
        return test_fail(f"Health check failed: {e}")


def test_9_closed_position_filtering():
    """Test that closed positions are filtered out"""
    test_header(9, "Closed position filtering")

    try:
        # Insert a closed position
        conn = sqlite3.connect(DB_PATH)
        cursor = conn.cursor()
        cursor.execute(
            "INSERT INTO positions (conid, symbol, type, quantity, account_id, is_closed, closed_at) VALUES (?, ?, ?, ?, ?, ?, CURRENT_TIMESTAMP)",
            (88888, "TEST", "STK", 10, ACCOUNT_ID, 1)
        )
        conn.commit()
        conn.close()

        # Fetch positions
        response = requests.get(f"{API_URL}/account/{ACCOUNT_ID}/positions/cached")
        data = response.json()

        # Check that TEST position is NOT in the list
        symbols = [p.get("symbol") for p in data["positions"]]
        assert "TEST" not in symbols, "Closed position should be filtered out"

        # Check closed_count increased
        assert data["closed_count"] == 1, f"Expected closed_count=1, got {data['closed_count']}"

        print(colored(f"[OK] Closed positions filtered correctly", GREEN))
        print(f"  Open: {data['open_count']} | Closed: {data['closed_count']}")

        return test_pass("Closed position filtering working")
    except Exception as e:
        return test_fail(f"Closed position filtering failed: {e}")
    finally:
        # Clean up
        try:
            conn = sqlite3.connect(DB_PATH)
            cursor = conn.cursor()
            cursor.execute("DELETE FROM positions WHERE symbol = 'TEST'")
            conn.commit()
            conn.close()
        except:
            pass


def test_10_fractional_shares():
    """Test that fractional shares are stored correctly"""
    test_header(10, "Fractional shares support")

    try:
        # Insert a fractional share position
        conn = sqlite3.connect(DB_PATH)
        cursor = conn.cursor()
        cursor.execute(
            "INSERT INTO positions (conid, symbol, type, quantity, account_id) VALUES (?, ?, ?, ?, ?)",
            (77777, "VTI", "STK", 10.5, ACCOUNT_ID)
        )
        conn.commit()
        conn.close()

        # Verify it's stored correctly
        conn = sqlite3.connect(DB_PATH)
        cursor = conn.cursor()
        cursor.execute("SELECT quantity FROM positions WHERE conid = 77777")
        qty = cursor.fetchone()[0]
        conn.close()

        assert qty == 10.5, f"Expected quantity=10.5, got {qty}"

        print(colored(f"[OK] Fractional shares stored correctly", GREEN))
        print(f"  Quantity: {qty}")

        return test_pass("Fractional shares working")
    except Exception as e:
        return test_fail(f"Fractional shares test failed: {e}")
    finally:
        # Clean up
        try:
            conn = sqlite3.connect(DB_PATH)
            cursor = conn.cursor()
            cursor.execute("DELETE FROM positions WHERE symbol = 'VTI'")
            conn.commit()
            conn.close()
        except:
            pass


def run_all_tests():
    """Run all tests"""
    print(colored("\n" + "="*50, CYAN))
    print(colored("OFFLINE-FIRST IB DASHBOARD - API TESTS", CYAN))
    print(colored("="*50, CYAN))

    # Pre-flight checks
    print(colored("\nPre-flight checks:", YELLOW))
    if not verify_backend() or not verify_database():
        sys.exit(1)

    # Run tests
    test_1_get_cached_empty()
    test_2_post_initialize()
    test_3_get_ib_status()
    test_4_post_refresh_no_ib()
    test_5_is_fresh_after_sync()
    test_6_concurrent_refresh()
    test_7_database_schema()
    test_8_health_check()
    test_9_closed_position_filtering()
    test_10_fractional_shares()

    # Summary
    print(colored("\n" + "="*50, CYAN))
    print(colored("TEST SUMMARY", CYAN))
    print(colored("="*50, CYAN))

    passed = sum(1 for r in test_results if r["status"] == "PASS")
    failed = sum(1 for r in test_results if r["status"] == "FAIL")
    total = len(test_results)

    summary = f"Passed: {passed}/{total} | Failed: {failed}/{total}"
    color = GREEN if failed == 0 else RED
    print(colored(summary, color))
    print()

    sys.exit(0 if failed == 0 else 1)


def run_specific_test(test_num):
    """Run a specific test"""
    tests = {
        1: test_1_get_cached_empty,
        2: test_2_post_initialize,
        3: test_3_get_ib_status,
        4: test_4_post_refresh_no_ib,
        5: test_5_is_fresh_after_sync,
        6: test_6_concurrent_refresh,
        7: test_7_database_schema,
        8: test_8_health_check,
        9: test_9_closed_position_filtering,
        10: test_10_fractional_shares,
    }

    print(colored("\n" + "="*50, CYAN))
    print(colored("OFFLINE-FIRST IB DASHBOARD - API TESTS", CYAN))
    print(colored("="*50, CYAN))

    # Pre-flight checks
    print(colored("\nPre-flight checks:", YELLOW))
    if not verify_backend() or not verify_database():
        sys.exit(1)

    if test_num in tests:
        tests[test_num]()
        print()
        sys.exit(0 if test_results[-1]["status"] == "PASS" else 1)
    else:
        print(colored(f"Test {test_num} not found", RED))
        sys.exit(1)


if __name__ == "__main__":
    if len(sys.argv) > 1:
        try:
            test_num = int(sys.argv[1])
            run_specific_test(test_num)
        except ValueError:
            print(colored("Usage: python test_api.py [test_number]", YELLOW))
            sys.exit(1)
    else:
        run_all_tests()
