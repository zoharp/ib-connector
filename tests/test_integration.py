#!/usr/bin/env python3
"""
Integration tests for offline-first IB Dashboard with mock IB data.
Exercises the real schema (init_db.py) and reconciliation logic — no server,
no IB Gateway. Each test gets its own throwaway database file.

Usage: python tests/test_integration.py
"""

import copy
import json
import os
import shutil
import sqlite3
import sys
import tempfile

# Add parent directory to path
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from init_db import init_db, SCHEMA_VERSION
from main import reconcile_positions, normalize_ib_position, position_row_to_dict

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

ACCOUNT = "TEST123"

# The schema before migration v2: conid UNIQUE globally, no raw_json.
V1_POSITIONS_DDL = """
    CREATE TABLE positions (
        id INTEGER PRIMARY KEY,
        conid INTEGER UNIQUE NOT NULL,
        symbol TEXT NOT NULL,
        type TEXT NOT NULL,
        quantity REAL NOT NULL,
        avg_price REAL, current_price REAL, market_value REAL, pnl REAL, pnl_pct REAL,
        delta REAL, gamma REAL, theta REAL, vega REAL, iv REAL,
        expiry_date TEXT, underlying_symbol TEXT, underlying_conid INTEGER,
        account_id TEXT NOT NULL,
        is_closed BOOLEAN DEFAULT 0,
        closed_at TIMESTAMP,
        synced_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
        created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
        updated_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
        FOREIGN KEY (account_id) REFERENCES accounts(account_id)
    )
"""


class TempDB:
    """A fresh ib_positions.db-style file in its own temp directory."""

    def __enter__(self):
        self.dir = tempfile.mkdtemp(prefix="ibdash_test_")
        self.path = os.path.join(self.dir, "ib_positions.db")
        return self

    def connect(self):
        db = sqlite3.connect(self.path)
        db.row_factory = sqlite3.Row
        return db

    def __exit__(self, *exc):
        shutil.rmtree(self.dir, ignore_errors=True)


def fresh_db(tmp, accounts=(ACCOUNT,)):
    init_db(tmp.path)
    db = tmp.connect()
    for acct in accounts:
        db.execute("INSERT INTO accounts (account_id) VALUES (?)", (acct,))
    db.commit()
    return db


def open_rows(db, account=ACCOUNT):
    return db.execute(
        "SELECT * FROM positions WHERE account_id = ? AND is_closed = 0", (account,)
    ).fetchall()


def sync(db, ib_positions, account=ACCOUNT):
    counts, error = reconcile_positions(open_rows(db, account), ib_positions, account, db)
    assert error is None, f"reconcile failed: {error}"
    return counts


def row(db, conid, account=ACCOUNT):
    return db.execute(
        "SELECT * FROM positions WHERE conid = ? AND account_id = ?", (conid, account)
    ).fetchone()


# ── tests ────────────────────────────────────────────────────────────────────

def test_normalize_ib_position():
    for ib_pos in MOCK_IB_POSITIONS:
        norm = normalize_ib_position(ib_pos)
        assert norm['conid'] == ib_pos['conid']
        assert norm['type'] == ib_pos['assetClass']
        assert norm['qty'] == ib_pos['position']
        assert json.loads(norm['raw'])['contractDesc'] == ib_pos['contractDesc']
    opt = normalize_ib_position(MOCK_IB_POSITIONS[1])
    assert opt['delta'] == 0.65 and opt['iv'] == 0.28, "Greeks should be parsed to floats"
    assert opt['underlying'] == "SPY"


def test_reconciliation_add():
    with TempDB() as tmp:
        db = fresh_db(tmp)
        counts = sync(db, MOCK_IB_POSITIONS)
        assert counts == {'added': 2, 'updated': 0, 'removed': 0, 'skipped': False}, counts
        assert len(open_rows(db)) == 2
        assert db.execute("SELECT last_sync FROM accounts").fetchone()[0] is not None


def test_reconciliation_update():
    with TempDB() as tmp:
        db = fresh_db(tmp)
        sync(db, MOCK_IB_POSITIONS)
        moved = copy.deepcopy(MOCK_IB_POSITIONS)
        moved[0]["mktPrice"] = 160.0
        moved[0]["unrealizedPnl"] = 150.0
        counts = sync(db, moved)
        assert counts == {'added': 0, 'updated': 2, 'removed': 0, 'skipped': False}, counts
        aapl = row(db, 265598)
        assert aapl['current_price'] == 160.0 and aapl['pnl'] == 150.0


def test_soft_delete():
    with TempDB() as tmp:
        db = fresh_db(tmp)
        sync(db, MOCK_IB_POSITIONS)
        counts = sync(db, [MOCK_IB_POSITIONS[0]])        # SPY option closed in IB
        assert counts['removed'] == 1, counts
        spy = row(db, 756733)
        assert spy['is_closed'] == 1 and spy['closed_at'] is not None
        assert len(open_rows(db)) == 1


def test_reopen_closed_position():
    """Re-buying a contract that was closed must UPSERT, not fail on UNIQUE."""
    with TempDB() as tmp:
        db = fresh_db(tmp)
        sync(db, MOCK_IB_POSITIONS)
        sync(db, [MOCK_IB_POSITIONS[0]])                 # close SPY
        counts = sync(db, MOCK_IB_POSITIONS)             # SPY bought back
        assert counts == {'added': 1, 'updated': 1, 'removed': 0, 'skipped': False}, counts
        spy = row(db, 756733)
        assert spy['is_closed'] == 0 and spy['closed_at'] is None
        assert db.execute("SELECT COUNT(*) FROM positions").fetchone()[0] == 2


def test_zero_position_guard():
    with TempDB() as tmp:
        db = fresh_db(tmp)
        sync(db, MOCK_IB_POSITIONS)
        before = db.execute("SELECT last_sync FROM accounts").fetchone()[0]
        counts = sync(db, [])
        assert counts == {'added': 0, 'updated': 0, 'removed': 0, 'skipped': True}, counts
        assert len(open_rows(db)) == 2, "an empty IB list must not soft-delete anything"
        assert db.execute("SELECT last_sync FROM accounts").fetchone()[0] == before


def test_closed_today_qty_zero():
    """IB lists positions closed earlier today with position 0: they are closed, not held."""
    with TempDB() as tmp:
        db = fresh_db(tmp)
        sync(db, MOCK_IB_POSITIONS)
        flat_spy = copy.deepcopy(MOCK_IB_POSITIONS[1])
        flat_spy["position"] = 0
        flat_new = {**copy.deepcopy(MOCK_IB_POSITIONS[0]), "conid": 999, "position": 0}
        counts = sync(db, [MOCK_IB_POSITIONS[0], flat_spy, flat_new])
        assert counts == {'added': 0, 'updated': 1, 'removed': 1, 'skipped': False}, counts
        assert row(db, 756733)['is_closed'] == 1, "qty-0 SPY must be closed"
        assert row(db, 999) is None, "a qty-0 contract we never held must not be inserted"

        # Everything closed today: IB's list is all qty-0, not empty -> sync still applies
        flat_aapl = {**copy.deepcopy(MOCK_IB_POSITIONS[0]), "position": 0}
        counts = sync(db, [flat_aapl, flat_spy])
        assert counts['removed'] == 1 and counts['skipped'] is False, counts
        assert len(open_rows(db)) == 0


def test_same_conid_two_accounts():
    with TempDB() as tmp:
        db = fresh_db(tmp, accounts=(ACCOUNT, "OTHER456"))
        sync(db, MOCK_IB_POSITIONS, ACCOUNT)
        counts = sync(db, [MOCK_IB_POSITIONS[0]], "OTHER456")
        assert counts['added'] == 1, counts
        assert db.execute("SELECT COUNT(*) FROM positions WHERE conid = 265598").fetchone()[0] == 2


def test_raw_json_round_trip():
    with TempDB() as tmp:
        db = fresh_db(tmp)
        sync(db, MOCK_IB_POSITIONS)
        d = position_row_to_dict(row(db, 756733))
        assert 'raw_json' not in d
        assert d['raw']['putOrCall'] == "C" and d['raw']['strike'] == 450


def test_failed_sync_rolls_back():
    with TempDB() as tmp:
        db = fresh_db(tmp)
        sync(db, MOCK_IB_POSITIONS)
        bad = copy.deepcopy(MOCK_IB_POSITIONS)
        bad[0]["mktPrice"] = 999.0
        bad.append({"conid": 1, "position": 5, "contractDesc": None, "ticker": None})  # can't normalise
        counts, error = reconcile_positions(open_rows(db), bad, ACCOUNT, db)
        assert counts is None and error
        assert row(db, 265598)['current_price'] == 150.50, "partial changes must roll back"


def test_migration_from_v1():
    with TempDB() as tmp:
        db = sqlite3.connect(tmp.path)
        db.execute("CREATE TABLE accounts (id INTEGER PRIMARY KEY, account_id TEXT UNIQUE NOT NULL,"
                   " account_name TEXT, last_sync TIMESTAMP, created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP)")
        db.execute(V1_POSITIONS_DDL)
        db.execute("INSERT INTO accounts (account_id) VALUES (?)", (ACCOUNT,))
        db.execute("INSERT INTO positions (conid, symbol, type, quantity, account_id, is_closed)"
                   " VALUES (265598, 'AAPL', 'STK', 10.5, ?, 0)", (ACCOUNT,))
        db.execute("INSERT INTO positions (conid, symbol, type, quantity, account_id, is_closed, closed_at)"
                   " VALUES (756733, 'SPY JUN2025 450 C', 'OPT', 2, ?, 1, CURRENT_TIMESTAMP)", (ACCOUNT,))
        db.commit()
        db.close()

        init_db(tmp.path)
        init_db(tmp.path)                                 # idempotent

        assert os.path.exists(tmp.path + ".pre-v2.bak"), "migration must back up the old file"
        db = tmp.connect()
        assert db.execute("PRAGMA user_version").fetchone()[0] == SCHEMA_VERSION
        cols = [r[1] for r in db.execute("PRAGMA table_info(positions)")]
        assert "raw_json" in cols
        assert row(db, 265598)['quantity'] == 10.5
        assert row(db, 756733)['is_closed'] == 1, "closed history must survive migration"
        # and the old closed row can now be re-opened by a sync
        counts = sync(db, MOCK_IB_POSITIONS)
        assert counts['added'] == 1 and row(db, 756733)['is_closed'] == 0, counts


# ── /refresh against a fake IB Gateway (httpx.MockTransport, no network) ────

def main_today():
    import datetime
    return datetime.date.today().isoformat()


class FakeIB:
    """Swaps main's HTTP client and both DB paths for test doubles."""

    def __init__(self, positions_status=200, positions=None, connect_error=False):
        self.positions_status = positions_status
        self.positions = positions if positions is not None else MOCK_IB_POSITIONS
        self.connect_error = connect_error
        self.sec_calls = 0

    def handler(self, request):
        import httpx
        if self.connect_error:
            raise httpx.ConnectError("gateway down", request=request)
        if request.url.path.endswith("/positions/0"):
            if self.positions_status != 200:
                return httpx.Response(self.positions_status, json={"error": "nope"})
            return httpx.Response(200, json=copy.deepcopy(self.positions))
        if "marketdata/snapshot" in request.url.path:
            return httpx.Response(200, json=[])
        if request.url.path.endswith("company_tickers.json"):          # fake SEC EDGAR
            return httpx.Response(200, json={"0": {"cik_str": 320193, "ticker": "AAPL"}})
        if "companyfacts/CIK0000320193" in request.url.path:
            self.sec_calls += 1
            return httpx.Response(200, json={"facts": {"dei": {"EntityCommonStockSharesOutstanding": {
                "units": {"shares": [{"end": main_today(), "val": 15_000_000_000, "filed": main_today()}]}}}}})
        return httpx.Response(200, json={})

    def __enter__(self):
        import httpx
        import main
        from fastapi.testclient import TestClient
        self.main = main
        self.tmp = TempDB().__enter__()
        self.saved = (main.NEW_DB_PATH, main.DB_PATH, main._client, main._sec_client)
        main.NEW_DB_PATH = self.tmp.path
        main.DB_PATH = os.path.join(self.tmp.dir, "ib_cache.db")
        init_db(main.NEW_DB_PATH)
        main.init_db()                                   # legacy cache tables
        main._client = httpx.AsyncClient(transport=httpx.MockTransport(self.handler))
        main._sec_client = httpx.AsyncClient(transport=httpx.MockTransport(self.handler))
        main._sec_tickers.update(loaded_at=None, map={})
        self.client = TestClient(main.app)
        self.client.post(f"/api/account/{ACCOUNT}/initialize")
        return self

    def __exit__(self, *exc):
        self.main.NEW_DB_PATH, self.main.DB_PATH, self.main._client, self.main._sec_client = self.saved
        self.main._sec_tickers.update(loaded_at=None, map={})
        self.tmp.__exit__(*exc)


def test_refresh_ib_session_expired_returns_401():
    with FakeIB(positions_status=401) as ib:
        r = ib.client.post(f"/api/account/{ACCOUNT}/refresh")
        assert r.status_code == 401, r.text
        assert ib.client.get(f"/api/account/{ACCOUNT}/positions/cached").json()["last_synced"] is None


def test_refresh_ib_error_returns_503():
    with FakeIB(positions_status=500) as ib:
        assert ib.client.post(f"/api/account/{ACCOUNT}/refresh").status_code == 503
    with FakeIB(connect_error=True) as ib:
        assert ib.client.post(f"/api/account/{ACCOUNT}/refresh").status_code == 503


def test_refresh_does_not_resurrect_from_cache():
    """A failed IB call must not reconcile against ib_cache.db's stale rows."""
    with FakeIB() as ib:
        ib.client.post(f"/api/account/{ACCOUNT}/refresh")            # fills ib_cache.db
        ib.positions = [MOCK_IB_POSITIONS[0]]
        ib.client.post(f"/api/account/{ACCOUNT}/refresh")            # SPY closed
        ib.positions_status = 401
        assert ib.client.post(f"/api/account/{ACCOUNT}/refresh").status_code == 401
        data = ib.client.get(f"/api/account/{ACCOUNT}/positions/cached").json()
        assert data["open_count"] == 1 and data["closed_count"] == 1, data


def test_refresh_success_and_skip():
    with FakeIB() as ib:
        r = ib.client.post(f"/api/account/{ACCOUNT}/refresh")
        body = r.json()
        assert r.status_code == 200 and body["added"] == 2 and body["skipped"] is False, body
        assert body["last_synced"] and " " in body["last_synced"], "last_synced comes from SQLite"
        cached = ib.client.get(f"/api/account/{ACCOUNT}/positions/cached").json()
        assert cached["is_fresh"] is True and cached["last_synced"] == body["last_synced"]
        assert all(p["raw"] for p in cached["positions"]), "raw IB payload should be stored"
        caps = {p["symbol"]: p["raw"].get("marketCap") for p in cached["positions"]}
        assert caps["AAPL"] == 15_000_000_000 * 150.50 / 1e9, caps     # SEC shares x IB price
        assert caps["SPY JUN2025 450 C"] is None, caps                  # not on SEC: no cap
        ib.client.post(f"/api/account/{ACCOUNT}/refresh")
        assert ib.sec_calls == 1, "share counts are cached in SQLite between syncs"
        cached = ib.client.get(f"/api/account/{ACCOUNT}/positions/cached").json()

        ib.positions = []
        body = ib.client.post(f"/api/account/{ACCOUNT}/refresh").json()
        assert body["skipped"] is True and body["last_synced"] == cached["last_synced"], body

        # /cached computes market cap from stored prices: works with IB logged out
        ib.positions_status = 401
        rows = {p["symbol"]: p for p in ib.client.get(f"/api/account/{ACCOUNT}/positions/cached").json()["positions"]}
        assert rows["AAPL"]["market_cap"] == 15_000_000_000 * 150.50 / 1e9, rows["AAPL"]
        assert rows["SPY JUN2025 450 C"]["market_cap"] is None
        ib.positions_status = 200

        local = ib.client.get("/api/accounts/local").json()
        assert local[0]["account_id"] == ACCOUNT and local[0]["open_count"] == 2, local


TESTS = [
    test_normalize_ib_position,
    test_reconciliation_add,
    test_reconciliation_update,
    test_soft_delete,
    test_reopen_closed_position,
    test_zero_position_guard,
    test_closed_today_qty_zero,
    test_same_conid_two_accounts,
    test_raw_json_round_trip,
    test_failed_sync_rolls_back,
    test_migration_from_v1,
    test_refresh_ib_session_expired_returns_401,
    test_refresh_ib_error_returns_503,
    test_refresh_does_not_resurrect_from_cache,
    test_refresh_success_and_skip,
]


if __name__ == "__main__":
    print("=" * 60)
    print("INTEGRATION TESTS - schema + reconciliation (no server)")
    print("=" * 60)

    passed = 0
    for test in TESTS:
        name = test.__name__.removeprefix("test_")
        try:
            test()
            print(f"[PASS] {name}")
            passed += 1
        except Exception as e:
            print(f"[FAIL] {name}: {type(e).__name__}: {e}")

    print(f"\nTotal: {passed}/{len(TESTS)} passed")
    sys.exit(0 if passed == len(TESTS) else 1)
