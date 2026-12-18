# Changelog

## 2026-10-09 — Delta summary made simple

- The delta card is now called **"Options act like"**. Each chip shows, in shares, how your
  options on that stock move: `AXP +149 sh` means they move about like owning 149 AXP shares.
  Green means you gain when the stock goes up; red means you gain when it goes down.
- **Sort: Biggest | A–Z.** Biggest puts the largest numbers first, so the order matches what's
  on screen.
- **⏳** marks a stock with an option expiring today or tomorrow. Its number is rough: an
  expiring option can only earn its current price, or turns into shares if it's assigned.
- Removed the NET chip. Share counts of different stocks don't add up to anything meaningful.
- The ⓘ popover is down to a few plain lines.
- Tried and dropped: ranking and labelling by dollar delta (Δ × price, then "$ per 1% move").
  It overstated real exposure. On AXP it showed +$459 per 1%, because two-thirds of the delta
  came from a put expiring that day that could earn at most $260. It was also harder to read.

## 2026-10-09 — Industry and market-cap filters

- New filter bar above the summary cards. **Industry** is a dropdown of IB's `group` field
  (e.g. Software, Semiconductors), grouped by `sector`; options use their underlying's industry.
  **Market cap** is a set of toggle chips: <5B, 5–25B, 25–100B, 100–250B, 250B–1T, >1T. Chips
  are mutually exclusive ranges, so select several to widen the range. The filter applies to the
  summary cards (except Net Liquidation and Cash, which are account-wide), the delta summary,
  Today's Movers and both tables.
- Refresh now stores `marketCap` (billions) in `raw_json`: SEC EDGAR shares outstanding × IB's
  price (the underlying's for options). IB's own market-cap field (`7289`) turned out to be empty
  without a fundamentals subscription. Share counts are cached in a new `share_counts` table
  (created automatically, no schema-version bump) for 7 days, so only the first sync after a
  new holding talks to sec.gov (~5 s for ~35 companies). ETFs and foreign listings have no
  market cap and are hidden while any market-cap chip is selected. Rows synced before this
  change have no market cap until the next Refresh.
- Market cap is also computed on every `/positions/cached` read (new `market_cap` field), from
  the prices stored at the last sync. Before this, the filter only worked after a successful
  Refresh, so with the IB session logged out it hid everything.
- IB's snapshot returns nothing for a field the first time it is requested, so
  `fetch_snapshot()` now re-asks for missing conids (3 attempts, 1.5 s apart). Greeks,
  underlying prices and day change all go through it, batched ≤100 conids per call. Greeks used to be one request per option fired in parallel
  (64 at once), which tripped IB's rate limit and got the IP temporarily blocked
  ("Too Many Requests").

## 2026-10-09 — Today's Movers

- New **Today's Movers** card under the delta summary: top 5 gainers and top 5 losers across open
  positions. You can switch the ranking between today's price move (%) and the $ P&L impact on
  the position, and limit it to All / Stocks / Options. Short positions are tagged, so a falling
  price that makes you money is easy to spot.
- Refresh now pulls each contract's day change from IB (snapshot fields `82` change, `83`
  change %) and stores it in `raw_json`, so the card also works offline from the last sync.
  These fields are never backfilled from `ib_cache.db`, because that would show an old day's
  move as today's.
- **Live updates.** While IB is logged in, the card re-checks every stock's and option's day
  change every 30 s (`GET /api/account/{id}/daychanges`) and shows `● live · <time>`.
  Logged out, it shows the values from the last sync and says *"as of last sync"*. The poll
  only reads from IB; it never changes the stored positions. If IB answers 429 (rate limit),
  the poll pauses for 5 minutes.

## 2026-10-09 — Offline-first actually works end to end

A review of the docs against the code found that the offline-first design was only half
implemented, and that some sync paths could show stale or closed positions as current. This
release fixes those, upgrades the database schema, and brings the docs in line with the code.

### What you'll notice

- **The dashboard opens with IB down or logged out.** It renders your last-synced positions from
  SQLite straight away, with a yellow *"IB is not logged in"* banner. The full-screen login
  overlay now only appears when the database is empty.
- **An expired IB session is handled.** Refresh shows a login prompt; after you log in in the
  popup, the dashboard re-syncs by itself within about 5 seconds.
- **Cached positions display correctly.** Before, rows loaded from SQLite landed in the Equities
  table with blank cells.
- **"Last synced" shows the right time**, in local time with the date (it was off by your UTC
  offset).
- **Fractional shares** show as `10.5`, not rounded to `11`.
- **Honest sync results.** If IB returns no positions, you get *"nothing changed"* instead of a
  false `✓ Fresh`.

### Sync correctness fixes (`main.py`)

| Problem | Effect before | Now |
|---|---|---|
| Refresh fell back to the legacy `ib_cache.db` when IB returned an error | With an expired session, closed positions were re-opened with old prices and marked `✓ Fresh` | IB is called strictly: an IB 401/403 → **401**, other errors → **503**, never cached data |
| IB lists positions closed earlier the same day with `position: 0` | They were saved as **open** (13 such rows found after the first live sync) | Qty-0 rows count as closed: never inserted, soft-deleted if open |
| `positions.conid` was UNIQUE across all accounts | Re-buying a previously closed contract made **every later sync fail and roll back**; one contract couldn't sit in two accounts | `UNIQUE(account_id, conid)` + UPSERT re-opens the existing row |
| Zero-position guard reported success | Response claimed `last_synced = now`; UI showed `✓ Fresh` | Response has `skipped: true` and the real `last_synced` from the DB |
| `datetime.utcnow()` (deprecated since Python 3.12) | Deprecation warnings on 3.14 | `utc_now()` helper, still naive UTC to match SQLite |

New endpoint: **`GET /api/accounts/local`** — accounts in SQLite, most open positions first, so the
UI can pick an account before any IB login.

`/cached` and `/refresh` positions now include **`raw`**: the IB payload stored at the last sync.

### Database schema v2 (`init_db.py`)

- `UNIQUE (account_id, conid)` replaces the global `conid UNIQUE`.
- New `raw_json` column holds the full IB payload per position.
- Version tracked in `PRAGMA user_version`.
- **Migrates automatically** the first time the new code opens an old database. The original file
  is copied to `ib_positions.db.pre-v2.bak` first, and the migration runs in one transaction.
  Verified on a copy of the live DB: 79/79 rows identical.
- Rows synced before v2 have no `raw_json`; the UI derives strike, put/call and expiry from the OCC
  code until the next Refresh fills them in.

### Frontend (`App.jsx`)

- Boot order is now SQLite → IB auth check → IB accounts → live stream (stream only when logged in).
- `toView()` maps DB rows to the IB field names the tables use; `parseOcc()` covers old rows.
- `parseUtc()` for timestamps; `fmtQty()` for fractional quantities.
- 401 from Refresh drops to the cached view and starts the auth poll; the post-login re-sync now
  fires (it used to consume its flag before an account was selected).
- After a successful Refresh the UI re-reads `/cached`, so positions, counts and last-synced come
  from one place.
- The stream ignores empty lists and qty-0 rows instead of the old `next.length >= prev.length`
  rule, which could keep closed positions on screen.
- Removed console logging of raw trade data.

### Scripts

- **`_launch_gateway.bat`** uses `java` from PATH (override with `IB_JAVA`). It used to hardcode
  `jdk-25.0.2.10-hotspot`, which a Java auto-update deleted, so the gateway wouldn't start and
  `https://localhost:5000` refused connections.
- **`run.ps1`** detects the deploy zip (no `App.jsx`, pre-built `web/`) and runs it without Node
  or a rebuild. The zip previously could not start at all.
- **`restart-gateway.ps1`** stops only the process on port 5000; it used to kill every Java
  process on the machine.
- **`tests/test-runner.ps1`** rewritten as a wrapper over the Python suites; the old one did not
  parse under Windows PowerShell 5.1.
- **`.gitignore` / `deploy.ps1`** also cover `*.db.*` and `*.bak`, so migration backups holding
  live data can't be committed.

### Tests

- `tests/test_integration.py`: **3 → 15 tests**, using the real schema and a fake IB Gateway
  (`httpx.MockTransport`) — soft delete, re-open, qty-0 rows, zero guard, rollback, migration,
  401/503 mapping, no resurrection from cache, `skipped`, `/api/accounts/local`.
- `tests/test_api.py`: tests 4 and 5 assumed a sync could succeed without IB, so they failed
  whenever the gateway was down — which blocked every `deploy.ps1` run. Both now check the real
  contract. 10/10 pass.
- Neither suite needs the IB Gateway.

### Docs

- `CLAUDE.md`, `README.md`, `DEPLOYMENT.md`, `tests/README.md` and `tests/test-scenarios.md`
  rewritten to describe actual behaviour, with a Known Issues section that lists only what is
  still true.
- `design/` documents carry a status note saying what was built and where it differs from the
  original spec.
- `tests/RUN_TESTS.md`, `TEST_EXECUTION_GUIDE.md` and `TESTING_CHECKLIST.md` are marked
  superseded (stale "10/10 PASSED" claims, wrong paths) — safe to delete.

### Upgrading

Nothing to do by hand. On the first start the backend migrates `ib_positions.db` (backup kept as
`ib_positions.db.pre-v2.bak`). Log in at `https://localhost:5000` and click **Refresh** once to
close positions that were stored wrongly and to fill in the stored IB payload for every position.
