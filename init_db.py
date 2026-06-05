"""Initialize SQLite database for offline-first positions storage."""

import sqlite3


def init_db(db_path='ib_positions.db'):
    """Create SQLite schema for offline-first positions DB."""
    db = sqlite3.connect(db_path)
    db.row_factory = sqlite3.Row

    db.execute("""
        CREATE TABLE IF NOT EXISTS accounts (
            id INTEGER PRIMARY KEY,
            account_id TEXT UNIQUE NOT NULL,
            account_name TEXT,
            last_sync TIMESTAMP,
            created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
        )
    """)

    db.execute("""
        CREATE TABLE IF NOT EXISTS positions (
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
        )
    """)

    db.execute("CREATE INDEX IF NOT EXISTS idx_conid ON positions(conid)")
    db.execute("CREATE INDEX IF NOT EXISTS idx_account_id ON positions(account_id)")
    db.execute("CREATE INDEX IF NOT EXISTS idx_is_closed ON positions(is_closed)")

    db.commit()
    db.close()


if __name__ == "__main__":
    init_db()
    print("Database initialized: ib_positions.db")
