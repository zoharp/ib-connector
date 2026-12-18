# Handover — Industry & market-cap filters

**Status (2026-10-09):** working and tested against the live database; **not committed**.
The working tree also holds other, unrelated uncommitted work (Today's Movers, `/daychanges`,
offline-first fixes), so review the diff by file section, not by file.

## What the user gets

A filter bar above the summary cards:

- **Industry:** dropdown of IB's `group` field (e.g. Software, Semiconductors), grouped by
  `sector`. Options use their underlying's industry.
- **Market cap:** toggle chips `<5B`, `<25B`, `<100B`, `<250B`, `<1T`, `>1T`. Each chip is a
  **range** (`<25B` = $5–25B, see the hover title). Select several to widen it.
- The filter applies to the summary cards, the delta summary, Today's Movers and both tables.
  Net Liquidation and Cash stay account-wide. "showing X of Y" and ✕ Clear appear while a
  filter is active.

## How it works

| Piece | Where | Notes |
|---|---|---|
| `FilterBar`, `applyFilters`, `CAP_BUCKETS` | `App.jsx` | `shown = applyFilters(positions, filters)` feeds everything below the bar. `industryOf()` decodes IB's `&amp;`. |
| `toView()` | `App.jsx` | `marketCap: r.market_cap ?? raw.marketCap` |
| `add_market_caps()` | `main.py` | Called during sync (`fetch_positions_with_greeks`) → `raw.marketCap`. |
| `add_market_caps_to_rows()` | `main.py` | Called on every `/positions/cached` read → `market_cap`, from stored prices. Waits ≤ 8 s (`MARKET_CAP_LOAD_BUDGET`). |
| `fetch_share_counts()` | `main.py` | SEC EDGAR lookup, cached in the `share_counts` table for 7 days (misses too). |
| `share_counts` table | `init_db.py` | `CREATE TABLE IF NOT EXISTS`, no schema-version bump. |
| `fetch_snapshot()` | `main.py` | Shared batched IB snapshot with warm-up retries; Greeks now use it too. |

**Market cap = SEC shares outstanding × IB price.** Options use the underlying's price.

## Decisions and why

1. **SEC EDGAR, not IB.** IB's market-cap field (`7289`) and other fundamentals (P/E, EPS)
   come back empty on this account, most likely because they need a fundamentals data
   subscription. The user chose SEC over Yahoo, FMP or an IB subscription. It is free and
   needs no key, but covers **US-listed companies only**. ETFs (SPY, SOXX, DRAM) and foreign
   listings get no market cap and are hidden while any market-cap chip is selected.
2. **Computed on read, not only at sync.** The first version filled market cap only during
   Refresh. With the IB session logged out, Refresh never ran and the filter hid everything.
   Computing it on `/cached` from stored prices keeps the app offline-first.
3. **Share-count fallback chain:** `dei:EntityCommonStockSharesOutstanding` →
   `us-gaap:CommonStockSharesOutstanding` → `us-gaap:WeightedAverageNumberOfDilutedSharesOutstanding`.
   Only figures for periods ending within ~18 months are used. Multi-class companies (Alphabet)
   and some others (Robinhood) only have the later concepts. Weighted diluted runs a few
   percent high, which doesn't matter at bucket granularity.
4. **Greeks are batched.** They used to be one IB request per option, all fired in parallel
   (64 at once), which likely caused IB's "Too Many Requests" IP block seen today.

## Verified

- `python tests\test_integration.py` → **15/15**. FakeIB now also fakes SEC (no network). It
  asserts the market cap value, that the SEC cache is reused, and that `/cached` returns market
  cap with IB answering 401.
- Live DB, IB logged out: `/cached` returns `market_cap` for 60/81 rows. The other 21 are ETFs
  and quantity-0 rows. First load ~5 s (SEC), then 0.14 s.
- Playwright against the built UI: `>1T` → AMZN MU NVDA TSLA; `<5B` → ONDS SEDG;
  `<5B` + Semiconductors → none; `<1T` → COST INTC JPM LRCX ORCL.

## Not verified / open items

- **`tests/test_api.py` not run.** It writes a `DU123456` account into the live DB; run it via
  `deploy.ps1`, which backs the DB up first.
- **Sync path not exercised against live IB.** The session was logged out and IB had rate-limited
  the IP. The `/cached` path makes the filter work regardless, but the next Refresh is the first
  live run of batched Greeks and `fetch_snapshot()`. Check that the backend log shows
  `Snapshot [...]: N/M contracts` lines and no 429s.
- **SEC contact header** defaults to `IB-Dashboard/1.0 ib-dashboard@example.com`. SEC asks for
  a real contact; set the `SEC_USER_AGENT` env var to one.
- **Stale prices:** market cap uses the price from the last sync, which is fine for buckets.
  Share counts refresh every 7 days.
- **Chip semantics:** if the user wants cumulative chips ("<25B" = everything under $25B), only
  the `test` functions in `CAP_BUCKETS` need changing.
