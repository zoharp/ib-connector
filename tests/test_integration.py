#!/usr/bin/env python3
"""
Integration test for offline-first IB Dashboard with mock IB data.
Tests the actual reconciliation logic with realistic position data.
"""

import sys
import os
import sqlite3
import json

# Add parent directory to path
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from main import reconcile_positions, normalize_ib_position

# Mock IB position responses (actual field names from IB Gateway)
MOCK_IB_POSITIONS = [
    {
        "conid": 265598,
        "ticker": "AAPL",
        "contractDesc": "AAPL",
        "assetClass": "STK",
        "position": 10,
        "mktPrice": 150.50,
        "mktValue": 1505.00,
        "unrealizedPnl": 50.00,
        "unrealizedPnlPct": 3.43,
        "avgCost": 145.00,
        "avgPrice": 145.00,
        "currency": "USD",
        "name": "Apple Inc",
        "type": ""
    },
    {
        "conid": 756733,
        "ticker": "SPY",
        "contractDesc": "SPY JUN2025 450 C",
        "assetClass": "OPT",
        "position": 2,
        "mktPrice": 5.50,
        "mktValue": 1100.00,
        "unrealizedPnl": 200.00,
        "unrealizedPnlPct": 22.22,
        "avgCost": 4.50,
        "avgPrice": 4.50,
        "delta": "0.65",
        "gamma": "0.02",
        "theta": "-0.08",
        "vega": "0.12",
        "iv": "0.28",
        "expiry": "20250620",
        "lastTradingDay": "20250620",
        "putOrCall": "C",
        "strike": 450,
        "undSym": "SPY",
        "undConid": 756031,
        "currency": "USD"
    }
]

def test_normalize_ib_position():
    """Test that normalize_ib_position handles IB field names correctly."""
    print("\n[TEST] normalize_ib_position with mock IB data")

    for ib_pos in MOCK_IB_POSITIONS:
        try:
            norm = normalize_ib_position(ib_pos)
            display_name = ib_pos.get('contractDesc', ib_pos.get('ticker', 'UNKNOWN'))
            print(f"  [OK] Normalized {display_name}")
            print(f"    - conid: {norm['conid']}")
            print(f"    - symbol: {norm['symbol']}")
            print(f"    - qty: {norm['qty']}")
            print(f"    - price: {norm['price']}")
            print(f"    - market_value: {norm['market_value']}")
            print(f"    - type: {norm['type']}")
        except Exception as e:
            display_name = ib_pos.get('contractDesc', ib_pos.get('ticker', 'UNKNOWN'))
            print(f"  [FAIL] Failed to normalize {display_name}: {e}")
            import traceback
            traceback.print_exc()
            return False

    return True


def test_reconciliation_with_mock():
    """Test reconciliation with mock IB data."""
    print("\n[TEST] reconciliation with mock IB data")

    # Create temp DB
    db_path = ":memory:"
    db = sqlite3.connect(db_path)
    db.row_factory = sqlite3.Row

    # Create schema
    db.executescript("""
        CREATE TABLE accounts (
            id INTEGER PRIMARY KEY,
            account_id TEXT UNIQUE NOT NULL,
            last_sync TIMESTAMP,
            created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
        );

        CREATE TABLE positions (
            id INTEGER PRIMARY KEY,
            conid INTEGER UNIQUE NOT NULL,
            symbol TEXT NOT NULL,
            type TEXT NOT NULL,
            quantity REAL NOT NULL,
            avg_price REAL,
            current_price REAL,
            market_value REAL,
            pnl REAL,
            pnl_pct REAL,
            delta REAL,
            gamma REAL,
            theta REAL,
            vega REAL,
            iv REAL,
            expiry_date TEXT,
            underlying_symbol TEXT,
            underlying_conid INTEGER,
            account_id TEXT NOT NULL,
            is_closed BOOLEAN DEFAULT 0,
            closed_at TIMESTAMP,
            synced_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
            created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
            updated_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
            FOREIGN KEY (account_id) REFERENCES accounts(account_id)
        );
    """)

    account_id = "TEST123"

    # Insert account
    db.execute("INSERT INTO accounts (account_id) VALUES (?)", (account_id,))
    db.commit()

    # Fetch DB positions (empty initially)
    db_positions = db.execute(
        "SELECT * FROM positions WHERE account_id = ? AND is_closed = 0",
        (account_id,)
    ).fetchall()

    print(f"  Initial DB positions: {len(db_positions)}")

    # Reconcile with mock IB data
    try:
        counts, error = reconcile_positions(db_positions, MOCK_IB_POSITIONS, account_id, db)

        if error:
            print(f"  [FAIL] Reconciliation failed: {error}")
            return False

        print(f"  [OK] Reconciliation succeeded")
        print(f"    - Added: {counts['added']}")
        print(f"    - Updated: {counts['updated']}")
        print(f"    - Removed: {counts['removed']}")

        # Verify data in DB
        db_positions = db.execute(
            "SELECT symbol, quantity, type, is_closed FROM positions WHERE account_id = ?",
            (account_id,)
        ).fetchall()

        print(f"  [OK] Final DB positions: {len(db_positions)}")
        for pos in db_positions:
            print(f"    - {pos['symbol']}: {pos['quantity']} {pos['type']} (closed={pos['is_closed']})")

        if counts['added'] != 2:
            print(f"  [FAIL] Expected 2 added positions, got {counts['added']}")
            return False

        return True

    except Exception as e:
        print(f"  [FAIL] Reconciliation threw exception: {e}")
        import traceback
        traceback.print_exc()
        return False


def test_reconciliation_update():
    """Test that reconciliation updates existing positions."""
    print("\n[TEST] reconciliation updates existing positions")

    db_path = ":memory:"
    db = sqlite3.connect(db_path)
    db.row_factory = sqlite3.Row

    # Create schema
    db.executescript("""
        CREATE TABLE accounts (
            id INTEGER PRIMARY KEY,
            account_id TEXT UNIQUE NOT NULL,
            last_sync TIMESTAMP,
            created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
        );

        CREATE TABLE positions (
            id INTEGER PRIMARY KEY,
            conid INTEGER UNIQUE NOT NULL,
            symbol TEXT NOT NULL,
            type TEXT NOT NULL,
            quantity REAL NOT NULL,
            avg_price REAL,
            current_price REAL,
            market_value REAL,
            pnl REAL,
            pnl_pct REAL,
            delta REAL,
            gamma REAL,
            theta REAL,
            vega REAL,
            iv REAL,
            expiry_date TEXT,
            underlying_symbol TEXT,
            underlying_conid INTEGER,
            account_id TEXT NOT NULL,
            is_closed BOOLEAN DEFAULT 0,
            closed_at TIMESTAMP,
            synced_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
            created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
            updated_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
            FOREIGN KEY (account_id) REFERENCES accounts(account_id)
        );
    """)

    account_id = "TEST123"

    # Insert account and initial position
    db.execute("INSERT INTO accounts (account_id) VALUES (?)", (account_id,))
    db.execute("""
        INSERT INTO positions
        (conid, symbol, type, quantity, current_price, market_value, pnl, pnl_pct, account_id)
        VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
    """, (265598, "AAPL", "STK", 10, 145.00, 1450.00, 0, 0, account_id))
    db.commit()

    # Fetch DB positions
    db_positions = db.execute(
        "SELECT * FROM positions WHERE account_id = ? AND is_closed = 0",
        (account_id,)
    ).fetchall()

    print(f"  Initial position: AAPL @ ${db_positions[0]['current_price']}")

    # Reconcile with updated mock data
    try:
        counts, error = reconcile_positions(db_positions, [MOCK_IB_POSITIONS[0]], account_id, db)

        if error:
            print(f"  [FAIL] Reconciliation failed: {error}")
            return False

        print(f"  [OK] Reconciliation succeeded")
        print(f"    - Updated: {counts['updated']}")

        # Verify update
        updated = db.execute(
            "SELECT current_price, pnl FROM positions WHERE conid = ? AND account_id = ?",
            (265598, account_id)
        ).fetchone()

        if updated['current_price'] == 150.50 and updated['pnl'] == 50.00:
            print(f"  [OK] Position updated: AAPL @ ${updated['current_price']}, PnL: ${updated['pnl']}")
            return True
        else:
            print(f"  [FAIL] Position not updated correctly")
            return False

    except Exception as e:
        print(f"  [FAIL] Reconciliation failed: {e}")
        import traceback
        traceback.print_exc()
        return False


if __name__ == "__main__":
    print("="*60)
    print("INTEGRATION TESTS - Mock IB Data Reconciliation")
    print("="*60)

    results = []
    results.append(("normalize_ib_position", test_normalize_ib_position()))
    results.append(("reconciliation_add", test_reconciliation_with_mock()))
    results.append(("reconciliation_update", test_reconciliation_update()))

    print("\n" + "="*60)
    print("RESULTS")
    print("="*60)

    for name, result in results:
        status = "[PASS]" if result else "[FAIL]"
        print(f"{status} {name}")

    passed = sum(1 for _, r in results if r)
    total = len(results)

    print(f"\nTotal: {passed}/{total} passed")

    sys.exit(0 if passed == total else 1)
