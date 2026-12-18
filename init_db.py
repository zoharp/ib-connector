"""Initialize SQLite database for offline-first positions storage.

Idempotent: safe to call on every start. Schema versions are tracked with
PRAGMA user_version:

  0/1  original schema — conid UNIQUE globally, no raw_json
  2    UNIQUE(account_id, conid) so one contract can sit in several accounts and
       a closed position can be re-opened by UPSERT; raw_json keeps the full IB
       payload so cached rows render exactly like live ones.

Before migrating an existing database the file is copied to
<db>.pre-v2.bak, so the old data is never lost.
"""

import shutil
import sqlite3
from pathlib import Path

SCHEMA_VERSION = 2

POSITIONS_COLUMNS = """
            id INTEGER PRIMARY KEY,
            conid INTEGER NOT NULL,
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
            raw_json TEXT,
            UNIQUE (account_id, conid),
            FOREIGN KEY (account_id) REFERENCES accounts(account_id)
"""

# Columns that exist in both v1 and v2, copied across on migration.
V1_COLUMNS = (
    "id, conid, symbol, type, quantity, avg_price, current_price, market_value, "
    "pnl, pnl_pct, delta, gamma, theta, vega, iv, expiry_date, underlying_symbol, "
    "underlying_conid, account_id, is_closed, closed_at, synced_at, created_at, updated_at"
)


def _create_indexes(db):
    db.execute("CREATE INDEX IF NOT EXISTS idx_conid ON positions(conid)")
    db.execute("CREATE INDEX IF NOT EXISTS idx_account_id ON positions(account_id)")
    db.execute("CREATE INDEX IF NOT EXISTS idx_is_closed ON positions(is_closed)")


def _migrate_v1_to_v2(db, db_path):
    if db_path != ":memory:" and Path(db_path).exists():
        backup = f"{db_path}.pre-v2.bak"
        if not Path(backup).exists():
            shutil.copy2(db_path, backup)

    db.execute("BEGIN EXCLUSIVE")
    try:
        db.execute(f"CREATE TABLE positions_v2 ({POSITIONS_COLUMNS})")
        db.execute(
            f"INSERT INTO positions_v2 ({V1_COLUMNS}) SELECT {V1_COLUMNS} FROM positions"
        )
        db.execute("DROP TABLE positions")
        db.execute("ALTER TABLE positions_v2 RENAME TO positions")
        _create_indexes(db)
        db.execute(f"PRAGMA user_version = {SCHEMA_VERSION}")
        db.commit()
    except Exception:
        db.rollback()
        raise


def init_db(db_path='ib_positions.db'):
    """Create or upgrade the SQLite schema for the offline-first positions DB."""
    db = sqlite3.connect(db_path, isolation_level=None)  # explicit transactions only
    try:
        db.execute("""
            CREATE TABLE IF NOT EXISTS accounts (
                id INTEGER PRIMARY KEY,
                account_id TEXT UNIQUE NOT NULL,
                account_name TEXT,
                last_sync TIMESTAMP,
                created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
            )
        """)

        # Shares outstanding from SEC EDGAR, keyed by ticker (feeds the market-cap filter).
        # shares NULL = looked up, nothing found (ETFs, foreign listings); retried after the TTL.
        db.execute("""
            CREATE TABLE IF NOT EXISTS share_counts (
                symbol TEXT PRIMARY KEY,
                cik TEXT,
                shares REAL,
                source TEXT,
                fetched_at TIMESTAMP NOT NULL
            )
        """)

        has_positions = db.execute(
            "SELECT 1 FROM sqlite_master WHERE type='table' AND name='positions'"
        ).fetchone()
        version = db.execute("PRAGMA user_version").fetchone()[0]

        if not has_positions:
            db.execute(f"CREATE TABLE positions ({POSITIONS_COLUMNS})")
            _create_indexes(db)
            db.execute(f"PRAGMA user_version = {SCHEMA_VERSION}")
        elif version < SCHEMA_VERSION:
            _migrate_v1_to_v2(db, db_path)
    finally:
        db.close()


if __name__ == "__main__":
    init_db()
    print(f"Database initialized: ib_positions.db (schema v{SCHEMA_VERSION})")
