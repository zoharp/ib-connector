import { useState, useEffect, useCallback, useRef } from "react";

// Dev (vite on :5173) talks to the backend cross-origin; the production build is
// served by FastAPI itself on :8000, so a same-origin relative path is correct there.
// Override with VITE_API_BASE in .env if the backend lives elsewhere.
const API = import.meta.env.VITE_API_BASE
  || (import.meta.env.DEV ? "http://localhost:8000/api" : "/api");

const fmt = (n, d = 2) => n == null ? "—" : Number(n).toLocaleString("en-US", { minimumFractionDigits: d, maximumFractionDigits: d });
const fmtCurrency = (n) => n == null ? "—" : new Intl.NumberFormat("en-US", { style: "currency", currency: "USD" }).format(n);
const fmtPct = (n) => n == null ? "—" : `${n >= 0 ? "+" : ""}${fmt(n)}%`;
const fmtQty = (n) => n == null ? "—" : fmt(n, Number.isInteger(Number(n)) ? 0 : 2);
const fmtGreek = (n) => n == null ? "—" : fmt(Number(n), 4);
const colorClass = (n) => n > 0 ? "positive" : n < 0 ? "negative" : "neutral";

// Delta bar — color based on assignment/exercise risk relative to position direction
// Short: |delta| <0.2 green, 0.2-0.3 yellow, >0.3 red
// Long:  |delta| <0.2 red,   0.2-0.5 yellow, >0.5 green
function DeltaBar({ delta, position }) {
  if (delta == null) return <span className="neutral">—</span>;
  const d   = Number(delta);
  const abs = Math.abs(d);
  const isShort = position < 0;

  let color;
  if (isShort) {
    if (abs < 0.2)      color = "var(--positive)";
    else if (abs <= 0.3) color = "#fbbf24";
    else                color = "var(--negative)";
  } else {
    if (abs < 0.2)      color = "var(--negative)";
    else if (abs <= 0.5) color = "#fbbf24";
    else                color = "var(--positive)";
  }

  return (
    <div style={{ display: "flex", alignItems: "center", gap: 8, justifyContent: "flex-end" }}>
      <span className="mono" style={{ color }}>{fmt(d, 4)}</span>
      <div style={{ width: 48, height: 6, background: "var(--border)", borderRadius: 3, overflow: "hidden" }}>
        <div style={{ width: `${Math.min(abs * 100, 100)}%`, height: "100%", background: color, borderRadius: 3, transition: "width .4s" }} />
      </div>
    </div>
  );
}

// IV shown as percentage
function IVCell({ iv }) {
  if (iv == null) return <span className="neutral">—</span>;
  const pct = (Number(iv) * 100).toFixed(1);
  const heat = Number(iv) > 0.5 ? "high-iv" : Number(iv) > 0.3 ? "med-iv" : "";
  return <span className={`mono ${heat}`}>{pct}%</span>;
}

// ── Mock data ─────────────────────────────────────────────────────────────────

const MOCK_STOCKS = [
  { contractDesc: "AAPL", position: 150, mktPrice: 213.49, mktValue: 32023.5, avgCost: 178.3, unrealizedPnl: 5278.5, dailyPnl: 312.75, realizedPnl: 0, assetClass: "STK" },
  { contractDesc: "MSFT", position: 80, mktPrice: 415.2, mktValue: 33216, avgCost: 380.5, unrealizedPnl: 2776, dailyPnl: -184.0, realizedPnl: 450, assetClass: "STK" },
  { contractDesc: "NVDA", position: 40, mktPrice: 875.3, mktValue: 35012, avgCost: 620.0, unrealizedPnl: 10212, dailyPnl: 540.0, realizedPnl: 0, assetClass: "STK" },
  { contractDesc: "TSLA", position: -20, mktPrice: 182.6, mktValue: -3652, avgCost: 220.1, unrealizedPnl: 750, dailyPnl: -96.0, realizedPnl: -320, assetClass: "STK" },
];

const MOCK_OPTIONS = [
  { contractDesc: "AAPL  250620C00215000", position: 10, mktPrice: 4.85, mktValue: 4850, avgCost: 3.20, unrealizedPnl: 1650, dailyPnl: 215.0, realizedPnl: 0, assetClass: "OPT", putOrCall: "C", strike: 215, expiry: "2025-06-20", underlyingSymbol: "AAPL", underlyingPrice: 213.49, delta: 0.4821, gamma: 0.0312, theta: -0.0543, vega: 0.2841, iv: 0.2934 },
  { contractDesc: "SPY   250620P00520000", position: -5, mktPrice: 6.10, mktValue: -3050, avgCost: 8.40, unrealizedPnl: 1150, dailyPnl: 87.5, realizedPnl: 0, assetClass: "OPT", putOrCall: "P", strike: 520, expiry: "2025-06-20", underlyingSymbol: "SPY", underlyingPrice: 531.20, delta: -0.3812, gamma: 0.0214, theta: -0.0721, vega: 0.3102, iv: 0.1821 },
  { contractDesc: "NVDA  250919C00900000", position: 5, mktPrice: 28.50, mktValue: 14250, avgCost: 18.0, unrealizedPnl: 5250, dailyPnl: -320.0, realizedPnl: 0, assetClass: "OPT", putOrCall: "C", strike: 900, expiry: "2025-09-19", underlyingSymbol: "NVDA", underlyingPrice: 875.30, delta: 0.6201, gamma: 0.0089, theta: -0.1832, vega: 0.8821, iv: 0.4512 },
  { contractDesc: "TSLA  250718P00180000", position: 8, mktPrice: 9.20, mktValue: 7360, avgCost: 12.50, unrealizedPnl: -2640, dailyPnl: -148.0, realizedPnl: 0, assetClass: "OPT", putOrCall: "P", strike: 180, expiry: "2025-07-18", underlyingSymbol: "TSLA", underlyingPrice: 182.60, delta: -0.4103, gamma: 0.0198, theta: -0.0932, vega: 0.4120, iv: 0.5832 },
];

const MOCK_POSITIONS = [...MOCK_STOCKS, ...MOCK_OPTIONS];
const MOCK_PNL = {
  BASE: { netliquidationvalue: 178430, unrealizedpnl: 23496.5, realizedpnl: 130, cashbalance: 3350.5 },
};

// ── Components ────────────────────────────────────────────────────────────────

function StatusBadge({ connected, authenticated, usingMock }) {
  if (usingMock) return <span className="badge badge-mock">● DEMO MODE</span>;
  if (connected && authenticated) return <span className="badge badge-live">● LIVE</span>;
  if (connected) return <span className="badge badge-warn">● NOT AUTH</span>;
  return <span className="badge badge-off">● DISCONNECTED</span>;
}

function SummaryCard({ label, value, highlight }) {
  return (
    <div className={`card ${highlight ? "hl-" + highlight : ""}`}>
      <div className="card-label">{label}</div>
      <div className="card-value">{value}</div>
    </div>
  );
}

function PnlSplitCard({ label, total, daily }) {
  return (
    <div className="card">
      <div className="card-label">{label}</div>
      <div className={`card-value ${total != null ? colorClass(total) : ""}`}>{fmtCurrency(total)}</div>
      <div className="card-daily-row">
        <span className="card-daily-label">Daily</span>
        <span className={`mono card-daily-val ${daily != null ? colorClass(daily) : "neutral"}`}>
          {daily != null ? (daily >= 0 ? "+" : "") + fmtCurrency(daily) : "—"}
        </span>
      </div>
    </div>
  );
}

function StocksTable({ positions }) {
  const stocks = positions.filter(p => p.assetClass !== "OPT");
  if (!stocks.length) return <div className="empty">No equity positions.</div>;
  return (
    <div className="table-wrap">
      <table>
        <thead>
          <tr>
            <th>Symbol</th><th>Type</th>
            <th className="right">Qty</th>
            <th className="right">Avg Cost</th>
            <th className="right">Last</th>
            <th className="right">Mkt Value</th>
            <th className="right">Unreal P&L</th>
            <th className="right">Real P&L</th>
            <th className="right">Return</th>
          </tr>
        </thead>
        <tbody>
          {stocks.map((p, i) => {
            const pct = p.avgCost ? ((p.mktPrice - p.avgCost) / p.avgCost) * 100 * Math.sign(p.position) : null;
            return (
              <tr key={i}>
                <td className="symbol">{p.contractDesc}</td>
                <td><span className="badge-type">{p.assetClass}</span></td>
                <td className={`right mono ${p.position < 0 ? "negative" : ""}`}>{fmtQty(p.position)}</td>
                <td className="right mono">{fmtCurrency(p.avgCost)}</td>
                <td className="right mono">{fmtCurrency(p.mktPrice)}</td>
                <td className="right mono">{fmtCurrency(p.mktValue)}</td>
                <td className={`right mono ${colorClass(p.unrealizedPnl)}`}>{fmtCurrency(p.unrealizedPnl)}</td>
                <td className={`right mono ${colorClass(p.realizedPnl)}`}>{fmtCurrency(p.realizedPnl)}</td>
                <td className={`right mono ${colorClass(pct)}`}>{fmtPct(pct)}</td>
              </tr>
            );
          })}
        </tbody>
      </table>
    </div>
  );
}

// Parse IB expiry: "20250620" or "2025-06-20"
function parseExpiry(exp) {
  if (!exp) return null;
  const s = String(exp);
  if (/^\d{8}$/.test(s))
    return new Date(+s.slice(0,4), +s.slice(4,6) - 1, +s.slice(6,8));
  if (/^\d{4}-\d{2}-\d{2}$/.test(s)) {
    const [y, m, d] = s.split('-');
    return new Date(+y, +m - 1, +d);
  }
  const d = new Date(exp);
  return isNaN(d) ? null : d;
}

function fmtExpiry(exp) {
  const d = parseExpiry(exp);
  if (!d) return "—";
  return d.toLocaleDateString("en-US", { month: "short", day: "numeric", year: "2-digit" });
}

function daysToExpiry(exp) {
  const d = parseExpiry(exp);
  if (!d) return null;
  return Math.ceil((d - new Date()) / 86400000);
}

// Normalize IV: IB may return as decimal (0.29) or percentage (29.34)
function normalizeIV(iv) {
  if (iv == null) return null;
  const n = Number(String(iv).replace('%', '').trim());
  if (isNaN(n) || n === 0) return null;
  return n > 1 ? n / 100 : n;
}

// The backend stores naive UTC ("2026-10-09 12:00:00" or "...T12:00:00.123").
// Without a zone suffix the browser would read it as local time.
function parseUtc(ts) {
  if (!ts) return null;
  const s = String(ts).trim().replace(" ", "T");
  const d = new Date(/([zZ]|[+-]\d\d:?\d\d)$/.test(s) ? s : s + "Z");
  return isNaN(d) ? null : d;
}

// OCC option code, e.g. "META  260618P00580000" (IB puts it in brackets in contractDesc)
function parseOcc(desc) {
  const m = /([A-Z.]{1,6})\s*(\d{6})([CP])(\d{8})/.exec(desc ?? "");
  if (!m) return null;
  return { underlying: m[1], expiry: "20" + m[2], right: m[3], strike: Number(m[4]) / 1000 };
}

// IB's live payload (SSE stream) names the underlying `undSym`; DB rows and mocks use
// `underlyingSymbol`. Fall back to the OCC code, then the first word of the description.
function underlyingOf(p) {
  return p.underlyingSymbol || p.undSym || parseOcc(p.contractDesc)?.underlying
    || p.contractDesc?.trim().split(/\s+/)[0] || "?";
}

// /cached and /refresh return DB rows (symbol, type, quantity, …) plus `raw`, the IB
// payload stored at the last sync. The tables read IB's field names, so map DB rows to
// that shape. Rows that already have IB's shape (SSE stream, mock data) pass through.
function toView(r) {
  if (!r || r.assetClass) return r;
  const raw = r.raw || {};
  const type = raw.assetClass ?? r.type;
  const occ = type === "OPT" ? parseOcc(raw.contractDesc ?? r.symbol) : null;
  const num = (v) => (v == null || v === "" ? null : Number(v));
  return {
    ...raw,
    conid: r.conid,
    contractDesc: raw.contractDesc ?? r.symbol,
    assetClass: type,
    position: r.quantity,
    mktPrice: raw.mktPrice ?? r.current_price,
    mktValue: raw.mktValue ?? r.market_value,
    // IB's avgCost for options is per contract (avgPrice × 100); avg_price is per share
    avgCost: raw.avgCost ?? (r.avg_price != null && type === "OPT" ? r.avg_price * 100 : r.avg_price),
    unrealizedPnl: raw.unrealizedPnl ?? r.pnl,
    realizedPnl: raw.realizedPnl ?? null,
    dailyPnl: raw.dailyPnl ?? null,
    delta: num(r.delta ?? raw.delta),
    gamma: num(r.gamma ?? raw.gamma),
    theta: num(r.theta ?? raw.theta),
    vega: num(r.vega ?? raw.vega),
    iv: r.iv ?? raw.iv ?? null,
    expiry: raw.expiry ?? r.expiry_date ?? occ?.expiry,
    putOrCall: raw.putOrCall ?? occ?.right,
    strike: num(raw.strike) || occ?.strike || null,
    underlyingSymbol: raw.underlyingSymbol ?? raw.undSym ?? r.underlying_symbol ?? occ?.underlying,
    underlyingPrice: raw.underlyingPrice ?? null,
    // market_cap is computed on every /cached read (SEC shares × stored price), so prefer it
    marketCap: r.market_cap ?? raw.marketCap ?? null,
    is_closed: !!r.is_closed,
  };
}

function calcMultiplier(legs) {
  const g = (a, b) => b === 0 ? a : g(b, a % b);
  return legs.map(l => Math.abs(l.position)).reduce(g);
}

function detectStrategy(legs) {
  // Normalize to ±1 so 3× Iron Condor detects the same as 1× Iron Condor
  const norm = legs.map(l => ({ ...l, position: Math.sign(l.position) }));
  const n = norm.length;
  const calls = norm.filter(p => p.putOrCall === "C");
  const puts  = norm.filter(p => p.putOrCall === "P");

  if (n === 1) {
    const p = norm[0];
    return p.position > 0
      ? (p.putOrCall === "C" ? "Long Call" : "Long Put")
      : (p.putOrCall === "C" ? "Short Call" : "Short Put");
  }

  if (n === 2) {
    const [a, b] = norm;
    if (a.putOrCall === b.putOrCall) {
      const longLeg  = norm.find(p => p.position > 0);
      const shortLeg = norm.find(p => p.position < 0);
      if (!longLeg || !shortLeg) return "Spread";
      if (a.putOrCall === "C")
        return longLeg.strike < shortLeg.strike ? "Bull Call Spread" : "Bear Call Spread";
      else
        return longLeg.strike > shortLeg.strike ? "Bear Put Spread" : "Bull Put Spread";
    }
    if (a.strike === b.strike)
      return Math.sign(a.position) === Math.sign(b.position) ? "Straddle" : "Short Straddle";
    if (Math.sign(a.position) === Math.sign(b.position)) return "Strangle";
    return "Risk Reversal";
  }

  if (n === 4 && calls.length === 2 && puts.length === 2) {
    const lc = calls.filter(p => p.position > 0), sc = calls.filter(p => p.position < 0);
    const lp = puts.filter(p => p.position > 0),  sp = puts.filter(p => p.position < 0);
    if (lc.length === 1 && sc.length === 1 && lp.length === 1 && sp.length === 1)
      return "Iron Condor";
  }

  if (n === 3) return "Butterfly / BWB";
  return `${n}-Leg`;
}

// Risk warning: uses delta, DTE, IV to compute risk score
// Score = |delta| × sqrt(30 / DTE) × (1 + IV)
// danger ≥ 1.0, warning ≥ 0.55
function legRisk(p) {
  const delta = Math.abs(Number(p.delta ?? 0));
  const iv    = normalizeIV(p.iv) ?? 0.2;
  const dte   = daysToExpiry(p.expiry) ?? 45;
  if (delta < 0.1 || dte <= 0) return null;
  const score = delta * Math.sqrt(30 / Math.max(dte, 1)) * (1 + iv);
  if (score >= 1.0) return "danger";
  if (score >= 0.55) return "warning";
  return null;
}

const strategyExposure = (strategy, legs) => {
  if (legs.length === 1) {
    // Short: assignment notional (strike × 100 × qty). Long: premium paid = max loss.
    const p = legs[0];
    if (p.position < 0) return Math.abs(p.position) * Math.abs(Number(p.strike) || 0) * 100;
    const cost = Math.abs(p.position) * Math.abs(Number(p.avgCost) || 0);
    return cost || Math.abs(p.mktValue ?? 0);
  }
  if (strategy === "Iron Condor") {
    const puts = legs.filter(l => l.putOrCall === "P");
    const calls = legs.filter(l => l.putOrCall === "C");
    if (puts.length === 2 && calls.length === 2) {
      const shortPut = puts.find(l => l.position < 0);
      const longPut = puts.find(l => l.position > 0);
      const multiplier = Math.abs(shortPut?.position ?? 0);
      if (shortPut && longPut && multiplier > 0) {
        return Math.abs(shortPut.strike - longPut.strike) * multiplier * 100;
      }
    }
    return 0;
  }
  if (strategy?.includes("Spread")) {
    const long = legs.find(l => l.position > 0);
    const short = legs.find(l => l.position < 0);
    if (long && short) {
      const width = Math.abs(short.strike - long.strike);
      const multiplier = Math.abs(long.position);
      return width * multiplier * 100;
    }
    return 0;
  }
  if (strategy?.includes("Straddle") || strategy?.includes("Strangle")) {
    const short = legs.find(l => l.position < 0);
    if (short) return Math.abs(short.position) * Math.abs(short.strike) * 100;
    return 0;
  }
  return 0;
};

const SORT_KEYS = {
  sym:      (g) => g.sym,
  expiry:   (g) => parseExpiry(g.legs[0]?.expiry)?.getTime() ?? 0,
  dte:      (g) => daysToExpiry(g.legs[0]?.expiry) ?? 9999,
  pnl:      (g) => g.legs.reduce((s, p) => s + (p.unrealizedPnl ?? 0), 0),
  val:      (g) => g.legs.reduce((s, p) => s + (p.mktValue ?? 0), 0),
  netval:   (g) => g.legs.filter(p => p.position < 0).reduce((s, p) => s + (p.unrealizedPnl ?? 0) - (p.mktValue ?? 0), 0),
  exposure: (g) => strategyExposure(detectStrategy(g.legs), g.legs),
  delta:    (g) => Math.abs(g.legs.reduce((s, p) => s + Number(p.delta ?? 0) * p.position * 100, 0)),
  theta:    (g) => g.legs.reduce((s, p) => s + Number(p.theta ?? 0) * p.position * 100, 0),
};

function SortTh({ label, col, sort, onSort, className }) {
  const active = sort.col === col;
  return (
    <th className={className} onClick={() => onSort(col)} style={{ cursor: "pointer", userSelect: "none", whiteSpace: "nowrap" }}>
      {label} <span style={{ opacity: active ? 1 : 0.3, fontSize: 9 }}>{active ? (sort.dir === "asc" ? "▲" : "▼") : "▼"}</span>
    </th>
  );
}

function OptionsTable({ positions, accountId }) {
  const today = new Date(); today.setHours(0, 0, 0, 0);
  const opts = positions.filter(p => {
    if (p.assetClass !== "OPT") return false;
    if (!p.position || p.position === 0) return false;
    const exp = parseExpiry(p.expiry);
    return !exp || exp >= today;
  });
  const [collapsed, setCollapsed] = useState({});
  const [allCollapsed, setAllCollapsed] = useState(false);
  const [sort, setSort] = useState({ col: "expiry", dir: "asc" });
  const [trades, setTrades] = useState({});  // conid -> openDate string

  // Fetch trade dates once on mount / when positions change
  useEffect(() => {
    if (!opts.length) return;
    fetch(`${API}/account/${accountId}/trades`).then(r => r.ok ? r.json() : []).then(data => {
      if (!Array.isArray(data)) return;
      const map = {};
      data.forEach(t => {
        const key = t.conid ?? t.conidEx ?? t.contract_id;
        if (!key || (t.account && t.account !== accountId)) return;
        // trade_time_r is epoch ms; trade_time is "YYYYMMDD-HH:MM:SS" in UTC
        const m = /^(\d{4})(\d\d)(\d\d)-(\d\d:\d\d:\d\d)$/.exec(t.trade_time ?? "");
        const time = Number(t.trade_time_r) || (m ? Date.parse(`${m[1]}-${m[2]}-${m[3]}T${m[4]}Z`) : null);
        if (!time) return;
        // Keep the earliest fill — that's when the position was opened (within IB's window)
        const k = String(key);
        if (!map[k] || time < map[k]) map[k] = time;
      });
      setTrades(map);
    }).catch(() => {});
  // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [positions.length]);

  if (!opts.length) return <div className="empty">No option positions.</div>;

  // Group by sym + expiry, but only merge legs that form a valid strategy
  // (must have at least one long AND one short leg — no grouping of same-direction legs)
  const rawGroups = opts.reduce((acc, p) => {
    const sym = underlyingOf(p);
    const key = `${sym}|${p.expiry ?? ""}`;
    if (!acc[key]) acc[key] = { sym, key, legs: [] };
    acc[key].legs.push(p);
    return acc;
  }, {});

  // Split groups where all legs go same direction (e.g. 2 short puts = 2 separate positions)
  const groups = Object.values(rawGroups).flatMap(({ sym, key, legs }) => {
    if (legs.length <= 1) return [{ sym, key, legs }];
    const hasLong  = legs.some(p => p.position > 0);
    const hasShort = legs.some(p => p.position < 0);
    if (hasLong && hasShort) return [{ sym, key, legs }];
    // Same direction — split each leg into its own group
    return legs.map((leg, i) => ({ sym, key: `${key}|${i}`, legs: [leg] }));
  });

  const sortFn = SORT_KEYS[sort.col] ?? SORT_KEYS.expiry;
  const sorted = [...groups].sort((a, b) => {
    const av = sortFn(a), bv = sortFn(b);
    return sort.dir === "asc" ? (av > bv ? 1 : -1) : (av < bv ? 1 : -1);
  });

  const onSort = (col) => setSort(s => ({ col, dir: s.col === col && s.dir === "asc" ? "desc" : "asc" }));

  const toggleAll = () => {
    const next = !allCollapsed;
    setAllCollapsed(next);
    setCollapsed(Object.fromEntries(groups.map(g => [g.key, next])));
  };

  const isCollapsed = (key) => collapsed[key] ?? false;
  const toggle = (key) => setCollapsed(c => ({ ...c, [key]: !c[key] }));

  return (
    <div>
      <div style={{ display: "flex", justifyContent: "flex-end", marginBottom: 8 }}>
        <button onClick={toggleAll} style={{ fontFamily: "var(--font)", fontSize: 11, background: "var(--surface2)", color: "var(--text-muted)", border: "1px solid var(--border)", borderRadius: 6, padding: "4px 12px", cursor: "pointer" }}>
          {allCollapsed ? "Expand All" : "Collapse All"}
        </button>
      </div>
      <div className="table-wrap">
        <table>
          <thead>
            <tr>
              <th style={{ width: 24 }} />
              <SortTh label="Underlying" col="sym"    sort={sort} onSort={onSort} />
              <th>Strategy</th>
              <SortTh label="Expiry" col="expiry" sort={sort} onSort={onSort} />
              <SortTh label="DTE"        col="dte"    sort={sort} onSort={onSort} className="right" />
              <th className="right">Legs</th>
              <th className="right">Strike(s)</th>
              <th className="right">Underlying $</th>
              <SortTh label="Mkt Value"  col="val"      sort={sort} onSort={onSort} className="right" />
              <SortTh label="Unreal P&L" col="pnl"      sort={sort} onSort={onSort} className="right" />
              <SortTh label="Max Profit" col="netval"   sort={sort} onSort={onSort} className="right" />
              <SortTh label="Exposure"   col="exposure" sort={sort} onSort={onSort} className="right" />
              <th className="right">% Profit</th>
              <SortTh label="Net Δ"      col="delta"    sort={sort} onSort={onSort} className="right" />
              <SortTh label="Theta"      col="theta"  sort={sort} onSort={onSort} className="right" />
              <th>Opened</th>
              <th style={{ width: 28 }} />
            </tr>
          </thead>
          <tbody>
            {sorted.map(({ sym, key, legs }) => {
              const strategy    = detectStrategy(legs);
              const multiplier  = calcMultiplier(legs);
              const netDelta    = legs.reduce((s, p) => s + Number(p.delta ?? 0) * p.position * 100, 0);
              const netPnl      = legs.reduce((s, p) => s + (p.unrealizedPnl ?? 0), 0);
              const netMktValue = legs.reduce((s, p) => s + (p.mktValue ?? 0), 0);
              const netTheta    = legs.reduce((s, p) => s + Number(p.theta ?? 0) * p.position * 100, 0);
              const netVega     = legs.reduce((s, p) => s + Number(p.vega ?? 0) * p.position * 100, 0);
              const netPremium = legs.reduce((s, p) => {
                if (!p.position || p.mktValue === undefined) return s;
                const mktPrice = Math.abs(p.mktValue) / (Math.abs(p.position) * 100);
                const unrealPnl = p.unrealizedPnl ?? 0;
                let entryPrice;
                if (p.position < 0) {
                  entryPrice = (unrealPnl / (Math.abs(p.position) * 100)) + mktPrice;
                  const prem = entryPrice * Math.abs(p.position) * 100;
                  return s + (isNaN(prem) ? 0 : prem);
                } else {
                  entryPrice = mktPrice - (unrealPnl / (p.position * 100));
                  const prem = entryPrice * p.position * 100;
                  return s - (isNaN(prem) ? 0 : prem);
                }
              }, 0);
              const netValue    = netPremium;
              const netExposure = strategyExposure(strategy, legs);
              const netPctProfit = netExposure !== 0 ? (netValue / Math.abs(netExposure)) * 100 : netValue > 0 ? 100 : null;
              const rep         = legs[0];
              const expLabel    = fmtExpiry(rep.expiry);
              const dte         = daysToExpiry(rep.expiry);
              const strikes     = [...new Set(legs.map(p => Number(p.strike)).filter(Boolean))].sort((a,b)=>a-b).map(s=>`$${fmt(s,0)}`).join(" / ");
              const multiLeg    = legs.length > 1;
              const col         = isCollapsed(key);

              // Risk: check worst leg
              const maxRisk = legs.reduce((worst, p) => {
                const r = legRisk(p);
                if (r === "danger") return "danger";
                if (r === "warning" && worst !== "danger") return "warning";
                return worst;
              }, null);

              const renderLeg = (p, i, isChild) => {
                const isCall      = p.putOrCall === "C";
                const iv          = normalizeIV(p.iv);
                const legDte      = daysToExpiry(p.expiry);
                const risk        = legRisk(p);
                const rawOpen     = trades[String(p.conid)];
                const openDate    = rawOpen ? (() => { const d = new Date(rawOpen); const p = n => String(n).padStart(2,"0"); return `${p(d.getDate())}/${p(d.getMonth()+1)}/${d.getFullYear()} ${p(d.getHours())}:${p(d.getMinutes())}`; })() : "";
                const value       = !isChild && p.position < 0 ? (p.unrealizedPnl ?? 0) - (p.mktValue ?? 0) : null;
                // Standalone legs only (child legs show — per the multi-leg column rule).
                // Short: max profit / exposure, like the group row. Long: unrealized P&L / premium paid.
                const exposure    = isChild ? null : strategyExposure(strategy, [p]);
                const pctProfit   = isChild || !exposure ? null
                  : p.position < 0 ? (value / exposure) * 100
                  : ((p.unrealizedPnl ?? 0) / exposure) * 100;
                return (
                  <tr key={`${key}-${i}`} className={`${isChild ? "leg-row" : ""} ${p.position < 0 ? "short-row" : ""}`}>
                    <td />
                    {isChild
                      ? <td style={{ paddingLeft: 20, color: "var(--text-muted)", fontSize: 11, fontFamily: "var(--font)" }}>└</td>
                      : <td className="symbol">{sym}</td>
                    }
                    <td><span className={`badge-pc ${isCall ? "call" : "put"}`}>{isCall ? "CALL" : "PUT"}</span></td>
                    <td><span className="mono" style={{ fontSize: 12 }}>{fmtExpiry(p.expiry)}</span></td>
                    <td className="right">{legDte != null ? <span className={`dte ${legDte <= 7 ? "dte-hot" : legDte <= 30 ? "dte-warm" : ""}`}>{legDte}d</span> : "—"}</td>
                    <td className={`right mono ${p.position < 0 ? "negative" : ""}`}>{fmtQty(p.position)}</td>
                    <td className="right mono">{Number(p.strike) ? `$${fmt(p.strike, Number.isInteger(Number(p.strike)) ? 0 : 2)}` : "—"}</td>
                    <td className="right mono" style={{ color: "var(--text-dim)" }}>{p.underlyingPrice ? fmtCurrency(p.underlyingPrice) : "—"}</td>
                    <td className="right mono">{fmtCurrency(p.mktValue)}</td>
                    <td className={`right mono ${colorClass(p.unrealizedPnl)}`}>{fmtCurrency(p.unrealizedPnl)}</td>
                    <td className="right mono positive">{value != null ? fmtCurrency(value) : "—"}</td>
                    <td className="right mono" style={{ color: "var(--text-dim)" }}>{exposure ? fmtCurrency(exposure) : "—"}</td>
                    <td className={`right mono ${pctProfit != null ? colorClass(pctProfit) : "neutral"}`}>{pctProfit != null ? fmt(pctProfit, 1) + "%" : "—"}</td>
                    <td className="right"><DeltaBar delta={p.delta} position={p.position} /></td>
                    <td className={`right mono ${p.theta != null ? "negative" : ""}`}>{fmtGreek(p.theta)}</td>
                    <td style={{ color: "var(--text-muted)", fontSize: 11, fontFamily: "var(--font)" }}>{openDate || "—"}</td>
                    <td style={{ textAlign: "center" }}>
                      {risk === "danger"  && <span title="High risk" style={{ fontSize: 13 }}>🔴</span>}
                      {risk === "warning" && <span title="Elevated risk" style={{ fontSize: 13 }}>🟡</span>}
                    </td>
                  </tr>
                );
              };

              // Single leg — no group header, just the row
              if (!multiLeg) return [renderLeg(legs[0], 0, false)];

              return [
                <tr key={`${key}-hdr`} className="group-row" onClick={() => toggle(key)} style={{ cursor: "pointer" }}>
                  <td style={{ textAlign: "center", color: "var(--text-muted)", fontSize: 10 }}>{col ? "▶" : "▼"}</td>
                  <td className="symbol">{sym}</td>
                  <td><span className="strategy-badge">{strategy}{multiplier > 1 ? ` ×${multiplier}` : ""}</span></td>
                  <td><span className="mono" style={{ fontSize: 12 }}>{expLabel}</span></td>
                  <td className="right">{dte != null ? <span className={`dte ${dte <= 7 ? "dte-hot" : dte <= 30 ? "dte-warm" : ""}`}>{dte}d</span> : "—"}</td>
                  <td className="right" style={{ color: "var(--text-muted)", fontSize: 11 }}>{legs.length}</td>
                  <td className="right mono" style={{ fontSize: 12, color: "var(--text-dim)" }}>{strikes}</td>
                  <td className="right mono" style={{ color: "var(--text-dim)", fontSize: 12 }}>{rep.underlyingPrice ? fmtCurrency(rep.underlyingPrice) : "—"}</td>
                  <td className={`right mono ${colorClass(netMktValue)}`}>{fmtCurrency(netMktValue)}</td>
                  <td className={`right mono ${colorClass(netPnl)}`}>{fmtCurrency(netPnl)}</td>
                  <td className="right mono positive">{netValue > 0 ? fmtCurrency(netValue) : "—"}</td>
                  <td className="right mono" style={{ color: "var(--text-dim)" }}>{fmtCurrency(netExposure)}</td>
                  <td className={`right mono ${netPctProfit != null ? colorClass(netPctProfit) : "neutral"}`}>{netPctProfit != null ? fmt(netPctProfit, 1) + "%" : "—"}</td>
                  <td className={`right mono ${colorClass(netDelta)}`}>{netDelta >= 0 ? "+" : ""}{fmt(netDelta, 1)} Δ</td>
                  <td className={`right mono ${colorClass(netTheta)}`}>{fmt(netTheta, 2)}</td>
                  <td /><td style={{ textAlign: "center" }}>
                    {maxRisk === "danger"  && <span title="High risk" style={{ fontSize: 14 }}>🔴</span>}
                    {maxRisk === "warning" && <span title="Elevated risk" style={{ fontSize: 14 }}>🟡</span>}
                  </td>
                </tr>,
                ...(!col ? (() => {
                  const puts = legs.filter(l => l.putOrCall === "P").sort((a, b) => b.strike - a.strike);
                  const calls = legs.filter(l => l.putOrCall === "C").sort((a, b) => b.strike - a.strike);
                  const sorted = [...puts, ...calls];
                  return sorted.map((p, i) => renderLeg(p, i, true));
                })() : []),
              ];
            })}
          </tbody>
        </table>
      </div>
    </div>
  );
}

// Net delta summary card — per underlying, how many shares the options behave like
function DeltaSummary({ positions }) {
  const [showHint, setShowHint] = useState(false);
  const [sortBy, setSortBy] = useState("size"); // "size" (biggest |Δ| first) | "name"
  const [collapsed, setCollapsed] = useState(() => {
    try { return localStorage.getItem("deltaSummaryCollapsed") === "1"; } catch { return false; }
  });
  const toggleCollapsed = () => setCollapsed(c => {
    try { localStorage.setItem("deltaSummaryCollapsed", c ? "0" : "1"); } catch { /* storage blocked */ }
    return !c;
  });
  const opts = positions.filter(p => p.assetClass === "OPT" && !p.is_closed && p.position);
  if (!opts.length) return null;
  // `expiring`: a leg expires today or tomorrow — its delta is unreliable (it can only be
  // worth its current price, or turn into shares on assignment).
  const byUnderlying = opts.reduce((acc, p) => {
    const sym = underlyingOf(p);
    const row = acc[sym] ??= { sym, delta: 0, expiring: false };
    row.delta += Number(p.delta ?? 0) * p.position * 100;
    const dte = daysToExpiry(p.expiry);
    if (dte != null && dte <= 1) row.expiring = true;
    return acc;
  }, {});
  const chips = Object.values(byUnderlying).sort(sortBy === "name"
    ? (a, b) => a.sym.localeCompare(b.sym)
    : (a, b) => Math.abs(b.delta) - Math.abs(a.delta));
  const sortBtn = (key, label) => (
    <button type="button" onClick={() => setSortBy(key)} style={{
      background: "none", border: "none", cursor: "pointer", font: "inherit", padding: "0 4px",
      color: "inherit", opacity: sortBy === key ? 1 : 0.45,
      textDecoration: sortBy === key ? "underline" : "none",
    }}>{label}</button>
  );

  return (
    <div className="delta-summary">
      <div className="delta-summary-title" style={{ position: "relative", display: "flex", alignItems: "center", gap: 6, marginBottom: collapsed ? 0 : undefined }}>
        <button
          type="button"
          onClick={toggleCollapsed}
          aria-expanded={!collapsed}
          aria-label={collapsed ? "Show section" : "Hide section"}
          style={{ background: "none", border: "none", color: "inherit", cursor: "pointer", font: "inherit", padding: 0, display: "flex", alignItems: "center", gap: 6, textTransform: "inherit", letterSpacing: "inherit" }}
        >
          <span style={{ display: "inline-block", width: 10, transition: "transform .15s", transform: collapsed ? "rotate(-90deg)" : "none" }}>▾</span>
          Options act like
        </button>
        {collapsed && <span style={{ opacity: 0.6, textTransform: "none", letterSpacing: 0 }}>· {chips.length} underlyings</span>}
        <button
          type="button"
          onClick={() => setShowHint(v => !v)}
          onBlur={() => setShowHint(false)}
          aria-label="What does this show?"
          style={{ background: "none", border: "none", color: "inherit", cursor: "pointer", opacity: 0.7, font: "inherit", padding: 0 }}
        >ⓘ</button>
        {showHint && (
          <div style={{
            position: "absolute", top: "100%", left: 0, marginTop: 6, zIndex: 10, maxWidth: 360,
            padding: "8px 10px", background: "#1a2230", border: "1px solid #2e3b4e", borderRadius: 6,
            color: "#c9d4e3", fontSize: 12, lineHeight: 1.5, textTransform: "none", letterSpacing: 0,
            fontFamily: "'IBM Plex Sans', sans-serif", boxShadow: "0 4px 14px rgba(0,0,0,.4)",
          }}>
            <b>AXP +149 sh</b> = your AXP options move about like owning 149 AXP shares.
            <div style={{ marginTop: 6 }}>
              <span style={{ color: "var(--positive)" }}>Green</span>: you gain when the stock goes up.{" "}
              <span style={{ color: "var(--negative)" }}>Red</span>: you gain when it goes down.
            </div>
            <div style={{ marginTop: 6 }}>
              ⏳ = includes an option expiring today or tomorrow, so the number is rough.
            </div>
            <div style={{ marginTop: 6, opacity: 0.75 }}>
              A rough guide for small moves only, as of the last Refresh.
            </div>
          </div>
        )}
        {!collapsed && (
          <span style={{ marginLeft: "auto" }}>
            Sort:{sortBtn("size", "Biggest")}{sortBtn("name", "A–Z")}
          </span>
        )}
      </div>
      {!collapsed && <div className="delta-chips">
        {chips.map(({ sym, delta: d, expiring }) => (
          <div key={sym} className={`delta-chip ${d >= 0 ? "chip-pos" : "chip-neg"}`}
               title={expiring ? "Includes an option expiring today or tomorrow — number is rough" : undefined}>
            <span className="chip-sym">{sym}</span>
            <span className="chip-val">{d >= 0 ? "+" : "−"}{fmt(Math.abs(d), 0)} sh</span>
            {expiring && <span>⏳</span>}
          </div>
        ))}
      </div>}
    </div>
  );
}

// Today's price move in %. Prefer IB's change % (field 83, stored at Refresh); otherwise
// derive it from the position's daily P&L: dailyPnl / (mktValue − dailyPnl) is the
// price change for longs and shorts alike (both terms flip sign for a short).
function dayPctOf(p) {
  if (p.dayChangePct != null && p.dayChangePct !== "") return Number(p.dayChangePct);
  const d = Number(p.dailyPnl), v = Number(p.mktValue);
  if (p.dailyPnl == null || !isFinite(d) || !isFinite(v) || v === d) return null;
  return d / (v - d) * 100;
}

// Position-level $ impact of today's move.
// The price change wins over dailyPnl: it is what the live poll keeps current.
function dayPnlOf(p) {
  if (p.dayChange != null && isFinite(Number(p.dayChange))) {
    const mult = Number(p.multiplier) || (p.assetClass === "OPT" ? 100 : 1);
    return Number(p.dayChange) * p.position * mult;
  }
  if (p.dailyPnl != null && isFinite(Number(p.dailyPnl))) return Number(p.dailyPnl);
  return null;
}

function moverLabel(p) {
  if (p.assetClass !== "OPT") return p.contractDesc?.trim().split(/\s+/)[0] ?? "?";
  const e = String(p.expiry ?? "").replace(/-/g, "");
  const exp = e.length === 8
    ? new Date(+e.slice(0, 4), +e.slice(4, 6) - 1, +e.slice(6, 8)).toLocaleDateString([], { month: "short", day: "numeric" })
    : "";
  return `${underlyingOf(p)} ${p.strike ?? ""}${p.putOrCall ?? ""} ${exp}`.trim();
}

// Top 5 gainers / losers by today's price move (or by $ impact on the position)
// `live` is {conid: {dayChange, dayChangePct, last}} from the 30 s /daychanges poll;
// it overrides the values stored at the last Refresh. `liveAt` is when it last succeeded.
function TodayMovers({ positions, live, liveAt }) {
  const [rankBy, setRankBy] = useState("pct");   // "pct" | "pnl"
  const [scope, setScope] = useState("all");     // "all" | "stocks" | "options"
  const rows = positions
    .filter(p => !p.is_closed && p.position)
    .map(p => {
      const l = live?.[p.conid];
      return l ? { ...p, dayChange: l.dayChange, dayChangePct: l.dayChangePct } : p;
    })
    .filter(p => scope === "all" || (scope === "options") === (p.assetClass === "OPT"))
    .map(p => ({ p, pct: dayPctOf(p), pnl: dayPnlOf(p) }))
    .filter(r => r[rankBy] != null && isFinite(r[rankBy]) && r[rankBy] !== 0);
  const up = rows.filter(r => r[rankBy] > 0).sort((a, b) => b[rankBy] - a[rankBy]).slice(0, 5);
  const down = rows.filter(r => r[rankBy] < 0).sort((a, b) => a[rankBy] - b[rankBy]).slice(0, 5);

  const toggle = (value, set, key, label) => (
    <button type="button" onClick={() => set(key)} style={{
      background: "none", border: "none", cursor: "pointer", font: "inherit", padding: "0 4px",
      color: "inherit", opacity: value === key ? 1 : 0.45,
      textDecoration: value === key ? "underline" : "none",
    }}>{label}</button>
  );
  const signed = (v, s) => `${v >= 0 ? "+" : ""}${s}`;
  const list = (items, title, cls) => (
    <div className="movers-col">
      <div className={`movers-col-title ${cls}`}>{title}</div>
      {items.length === 0 ? <div className="movers-empty">—</div> : items.map(({ p, pct, pnl }, i) => (
        <div key={p.conid ?? i} className="mover-row">
          <span className="mover-rank">{i + 1}</span>
          <span className="mover-sym" title={p.contractDesc}>{moverLabel(p)}</span>
          {p.position < 0 && <span className="badge-type">short</span>}
          <span className={`mover-pct ${pct == null ? "neutral" : pct >= 0 ? "positive" : "negative"}`}>
            {pct == null ? "—" : signed(pct, `${fmt(pct, 2)}%`)}
          </span>
          <span className={`mover-pnl ${pnl == null ? "neutral" : pnl >= 0 ? "positive" : "negative"}`}>
            {pnl == null ? "—" : signed(pnl, fmtCurrency(pnl))}
          </span>
        </div>
      ))}
    </div>
  );

  return (
    <div className="delta-summary">
      <div className="delta-summary-title" style={{ display: "flex", alignItems: "center", gap: 6, flexWrap: "wrap" }}>
        Today's Movers
        <span style={{ textTransform: "none", letterSpacing: 0, fontFamily: "var(--font)", color: liveAt ? "var(--positive)" : "var(--text-muted)" }}>
          {liveAt
            ? `● live · ${liveAt.toLocaleTimeString([], { hour: "2-digit", minute: "2-digit", second: "2-digit" })}`
            : "· as of last sync"}
        </span>
        <span style={{ marginLeft: "auto" }}>
          {toggle(scope, setScope, "all", "All")}{toggle(scope, setScope, "stocks", "Stocks")}{toggle(scope, setScope, "options", "Options")}
          <span style={{ margin: "0 8px", opacity: 0.4 }}>|</span>
          Rank:{toggle(rankBy, setRankBy, "pct", "% Move")}{toggle(rankBy, setRankBy, "pnl", "$ P&L")}
        </span>
      </div>
      {rows.length === 0 ? (
        <div className="movers-empty">No intraday change data yet — click Refresh while IB is logged in.</div>
      ) : (
        <div className="movers-grid">
          {list(up, "▲ Top Gainers", "positive")}
          {list(down, "▼ Top Losers", "negative")}
        </div>
      )}
    </div>
  );
}

// ── Filters ───────────────────────────────────────────────────────────────────
// Industry is IB's `group` (e.g. "Software"), nested under `sector`; options carry the
// underlying's. Market cap (billions) comes from snapshot field 7289, set at sync time.
const CAP_BUCKETS = [
  { key: "lt5",   label: "<5B",   hint: "under $5B", test: b => b < 5 },
  { key: "lt25",  label: "<25B",  hint: "$5B – $25B", test: b => b >= 5 && b < 25 },
  { key: "lt100", label: "<100B", hint: "$25B – $100B", test: b => b >= 25 && b < 100 },
  { key: "lt250", label: "<250B", hint: "$100B – $250B", test: b => b >= 100 && b < 250 },
  { key: "lt1t",  label: "<1T",   hint: "$250B – $1T", test: b => b >= 250 && b < 1000 },
  { key: "gt1t",  label: ">1T",   hint: "over $1T", test: b => b >= 1000 },
];

const industryOf = p => p.group ? p.group.replace(/&amp;/g, "&") : null;
const capOf = p => (p.marketCap == null || p.marketCap === "" ? null : Number(p.marketCap));

function applyFilters(positions, { industry, caps }) {
  return positions.filter(p => {
    if (industry && industryOf(p) !== industry) return false;
    if (caps.length) {
      const b = capOf(p);
      if (b == null || !CAP_BUCKETS.some(c => caps.includes(c.key) && c.test(b))) return false;
    }
    return true;
  });
}

function FilterBar({ positions, filters, setFilters, shown }) {
  const live = positions.filter(p => !p.is_closed);
  // sector -> sorted industries, for <optgroup>s
  const bySector = {};
  live.forEach(p => {
    const ind = industryOf(p);
    if (ind) (bySector[p.sector || "Other"] ??= new Set()).add(ind);
  });
  const sectors = Object.keys(bySector).sort();
  const noCapData = !live.some(p => capOf(p) != null);
  const active = filters.industry || filters.caps.length;
  const toggleCap = key => setFilters(f => ({
    ...f, caps: f.caps.includes(key) ? f.caps.filter(k => k !== key) : [...f.caps, key],
  }));

  return (
    <div className="filter-bar">
      <span className="filter-label">Industry</span>
      <select value={filters.industry} onChange={e => setFilters(f => ({ ...f, industry: e.target.value }))}>
        <option value="">All industries</option>
        {sectors.map(s => (
          <optgroup key={s} label={s}>
            {[...bySector[s]].sort().map(ind => <option key={ind} value={ind}>{ind}</option>)}
          </optgroup>
        ))}
      </select>
      <span className="filter-label" style={{ marginLeft: 12 }}>Market cap</span>
      {CAP_BUCKETS.map(c => (
        <button key={c.key} type="button"
          className={`tab filter-chip ${filters.caps.includes(c.key) ? "active" : ""}`}
          title={c.hint} onClick={() => toggleCap(c.key)}>{c.label}</button>
      ))}
      {noCapData && <span className="filter-note">no market-cap data yet — Refresh while logged in</span>}
      {active ? (
        <>
          <span className="filter-note">showing {shown} of {live.length}</span>
          <button type="button" className="tab filter-chip" onClick={() => setFilters({ industry: "", caps: [] })}>✕ Clear</button>
        </>
      ) : null}
    </div>
  );
}

// ── Main App ──────────────────────────────────────────────────────────────────

export default function App() {
  // Existing state
  const [connected, setConnected] = useState(false);
  const [authenticated, setAuthenticated] = useState(false);
  const [usingMock, setUsingMock] = useState(false);
  const [accounts, setAccounts] = useState([]);
  const [selectedAccount, setSelectedAccount] = useState("");
  const [positions, setPositions] = useState([]);
  const [pnl, setPnl] = useState(null);
  const [lastUpdate, setLastUpdate] = useState(null);
  const [error, setError] = useState(null);
  const [loading, setLoading] = useState(true);
  const [activeTab, setActiveTab] = useState("all");
  const [filters, setFilters] = useState({ industry: "", caps: [] });
  const [refreshing, setRefreshing] = useState(false);

  // Offline-first state
  const [lastSynced, setLastSynced] = useState(null);
  const [isFresh, setIsFresh] = useState(false);
  const [openCount, setOpenCount] = useState(0);
  const [closedCount, setClosedCount] = useState(0);
  const [hasCache, setHasCache] = useState(false);   // SQLite data is on screen

  // Modal and toast state
  const [modalVisible, setModalVisible] = useState(false);
  const [modalContent, setModalContent] = useState(null);
  const [toast, setToast] = useState(null);

  // Live day changes for Today's Movers (polled; never written to SQLite)
  const [liveChanges, setLiveChanges] = useState(null);
  const [liveAt, setLiveAt] = useState(null);

  const esRef = useRef(null);
  const tickleRef = useRef(null);
  const retryRef = useRef(null);
  const initRef = useRef(null);
  const selectedRef = useRef("");          // selectedAccount, readable from stable callbacks
  const loadedAccountRef = useRef(null);   // account whose cached rows are on screen
  useEffect(() => { selectedRef.current = selectedAccount; }, [selectedAccount]);

  // Helper functions
  function showModal(title, message, { buttons = [] } = {}) {
    setModalContent({ title, message, buttons });
    setModalVisible(true);
  }

  function showToast(message, type = 'info') {
    setToast({ message, type });
    setTimeout(() => setToast(null), 4000);
  }

  // Load one account's positions from SQLite. Works with the IB Gateway down.
  const loadCached = useCallback(async (accountId) => {
    if (!accountId) return false;
    try {
      const res = await fetch(`${API}/account/${accountId}/positions/cached`);
      if (!res.ok) return false;
      const data = await res.json();
      setPositions((data.positions || []).map(toView));
      setLastSynced(data.last_synced);
      setIsFresh(data.is_fresh);
      setOpenCount(data.open_count);
      setClosedCount(data.closed_count);
      setHasCache(true);
      loadedAccountRef.current = accountId;
      return true;
    } catch (e) {
      console.warn('Could not load cached positions:', e);
      return false;
    }
  }, []);

  // Poll IB auth every 5 s; re-run init() once the user has logged in.
  const startAuthPoll = useCallback(() => {
    clearInterval(retryRef.current);
    retryRef.current = setInterval(async () => {
      try {
        const a = await (await fetch(`${API}/auth/status`)).json();
        if (a.authenticated) {
          clearInterval(retryRef.current);
          initRef.current?.();
        }
      } catch {}
    }, 5000);
  }, []);

  const init = useCallback(async () => {
    // 1. Offline-first: render whatever SQLite has before asking IB anything.
    try {
      const localRes = await fetch(`${API}/accounts/local`);
      setConnected(true);
      setError(null);
      const local = localRes.ok ? await localRes.json() : [];
      if (!selectedRef.current && Array.isArray(local) && local.length) {
        const accountId = local[0].account_id;
        setSelectedAccount(accountId);
        selectedRef.current = accountId;
        await loadCached(accountId);
        setLoading(false);
      }
    } catch {
      setConnected(false);
      setAuthenticated(false);
      setError("Backend not reachable — start it with .\run.bat");
      setLoading(false);
      return;
    }

    // 2. Is the IB session logged in? If not, keep showing the cached data and poll.
    let auth = {};
    try {
      auth = await (await fetch(`${API}/auth/status`)).json();
    } catch {}
    if (!auth.authenticated) {
      setAuthenticated(false);
      setLoading(false);
      startAuthPoll();
      return;
    }

    // 3. Logged in: take IB's account list (keeping the current selection if it's there).
    clearInterval(retryRef.current);
    setAuthenticated(true);
    try {
      const accts = await (await fetch(`${API}/accounts`)).json();
      if (Array.isArray(accts) && accts.length) {
        setAccounts(accts);
        const ids = accts.map(a => a.accountId ?? a.id);
        const accountId = ids.includes(selectedRef.current) ? selectedRef.current : ids[0];
        setSelectedAccount(accountId);
        selectedRef.current = accountId;
        if (loadedAccountRef.current !== accountId) await loadCached(accountId);
      }
    } catch {
      setError("Could not load accounts from IB — showing cached data.");
    } finally {
      setLoading(false);
    }
  }, [loadCached, startAuthPoll]);
  initRef.current = init;

  useEffect(() => {
    init();
    return () => clearInterval(retryRef.current);
  }, [init]);

  const openStream = useCallback((accountId, onReady) => {
    if (esRef.current) esRef.current.close();
    const es = new EventSource(`${API}/stream/${accountId}`);
    esRef.current = es;
    es.onmessage = (e) => {
      const data = JSON.parse(e.data);
      if (data.error) { setError(data.error); setRefreshing(false); return; }
      // The stream only carries live IB data (the backend no longer substitutes its
      // stale cache). An empty list means IB had nothing to say — keep what's shown.
      // IB also lists positions closed earlier today with position 0 — not holdings.
      const next = (data.positions ?? []).filter(p => Number(p.position) !== 0);
      if (next.length) setPositions(next.map(toView));
      setPnl(data.pnl ?? null);
      setLastUpdate(new Date());
      setError(null);
      if (onReady) { onReady(); }
    };
    es.onerror = () => { setError("Stream interrupted — retrying…"); setRefreshing(false); };
  }, []);

  // Cached rows for the selected account (also covers switching accounts in the header).
  useEffect(() => {
    if (!selectedAccount || usingMock || loadedAccountRef.current === selectedAccount) return;
    loadCached(selectedAccount);
  }, [selectedAccount, usingMock, loadCached]);

  // Live stream — only once IB is logged in.
  useEffect(() => {
    if (!selectedAccount || usingMock || !authenticated) return;
    openStream(selectedAccount);
    return () => { if (esRef.current) esRef.current.close(); };
  }, [selectedAccount, usingMock, authenticated, openStream]);

  const retryCountRef = useRef(0);
  const MAX_RETRIES = 5;

  const handleRefresh = useCallback(async () => {
    if (!selectedAccount) return;
    setRefreshing(true);
    try {
      const syncResp = await fetch(`${API}/account/${selectedAccount}/refresh`, {
        method: 'POST',
        credentials: 'include'
      });

      // IB session not logged in — keep cached data on screen, offer the login,
      // and poll; when the session comes back the login-pending effect re-syncs.
      if (syncResp.status === 401) {
        setAuthenticated(false);
        startAuthPoll();
        showModal(
          'IB Session Expired',
          'Log in to Interactive Brokers; the sync runs again automatically once you are back.',
          {
            buttons: [
              {
                label: 'Open Gateway Login',
                onClick: () => {
                  window.open('https://localhost:5000', 'ib_login', 'width=600,height=700');
                  sessionStorage.setItem('ib_login_pending', 'true');
                }
              },
              { label: 'Cancel', onClick: () => {} }
            ]
          }
        );
        return;
      }

      // Sync in progress — retry after delay (max 5 times)
      if (syncResp.status === 409) {
        if (retryCountRef.current < MAX_RETRIES) {
          retryCountRef.current++;
          showToast('Sync in progress. Retrying...', 'info');
          setTimeout(() => handleRefresh(), 2000);
        } else {
          showToast('Sync stuck. Please try again manually.', 'error');
          retryCountRef.current = 0;
        }
        return;
      }

      // Reset retry count on any other response
      retryCountRef.current = 0;

      // Sync failed — transaction rolled back
      if (syncResp.status === 500) {
        const err = await syncResp.json();
        showToast(`Sync failed: ${err.detail}. No changes applied. Please try again.`, 'error');
        return;
      }

      // IB Gateway down or erroring
      if (syncResp.status === 503) {
        showToast('IB Gateway unavailable. Showing cached data.', 'warning');
        return;
      }

      if (!syncResp.ok) {
        throw new Error(syncResp.statusText || `HTTP ${syncResp.status}`);
      }

      const { added, updated, removed, skipped } = await syncResp.json();
      sessionStorage.removeItem('ib_login_pending');

      if (skipped) {
        // Zero-position guard: IB returned nothing, so nothing was changed.
        showToast('IB returned no positions — nothing changed. Check the IB session.', 'warning');
        return;
      }

      // Re-read from SQLite so positions, counts and last-synced all come from one place.
      await loadCached(selectedAccount);
      showToast(`Synced: +${added} added, ${updated} updated, ${removed} removed`, 'success');

    } catch (error) {
      showToast(`Sync failed: ${error.message}`, 'error');
    } finally {
      setRefreshing(false);
    }
  }, [selectedAccount, loadCached, startAuthPoll]);

  useEffect(() => {
    if (usingMock || !authenticated) return;
    tickleRef.current = setInterval(() => fetch(`${API}/auth/tickle`, { method: "POST" }), 55000);
    return () => clearInterval(tickleRef.current);
  }, [usingMock, authenticated]);

  // Keep Today's Movers current: poll IB's day change every 30 s while logged in.
  // Read-only — the stored positions only change on Refresh.
  useEffect(() => {
    setLiveChanges(null);
    setLiveAt(null);
    if (usingMock || !authenticated || !selectedAccount) return;
    let cancelled = false;
    let pausedUntil = 0;   // IB answered 429: its rate-limit block lasts minutes, so stay off it
    const poll = async () => {
      if (Date.now() < pausedUntil) return;
      try {
        const r = await fetch(`${API}/account/${selectedAccount}/daychanges`);
        if (r.status === 429) pausedUntil = Date.now() + 5 * 60 * 1000;
        if (!r.ok) { if (!cancelled) setLiveAt(null); return; }
        const { changes } = await r.json();
        if (cancelled) return;
        setLiveChanges(changes);
        setLiveAt(new Date());
      } catch { if (!cancelled) setLiveAt(null); }
    };
    poll();
    const id = setInterval(poll, 30000);
    return () => { cancelled = true; clearInterval(id); };
  }, [usingMock, authenticated, selectedAccount, lastSynced]);

  // Re-sync once the user is back from the IB login (flag set by the 401 modal).
  // Waits until both the account and the session are known, so the flag isn't
  // consumed by a refresh that can't run yet.
  useEffect(() => {
    if (!selectedAccount || !authenticated) return;
    if (sessionStorage.getItem('ib_login_pending') !== 'true') return;
    sessionStorage.removeItem('ib_login_pending');
    handleRefresh();
  }, [selectedAccount, authenticated, handleRefresh]);

  const base = pnl?.BASE ?? {};
  const shown = applyFilters(positions, filters);   // everything below reflects the filter bar
  const stocks = shown.filter(p => p.assetClass !== "OPT");
  const opts = shown.filter(p => p.assetClass === "OPT");
  const totalUnrealized = shown.reduce((s, p) => s + (p.unrealizedPnl ?? 0), 0);
  const totalMktValue = shown.reduce((s, p) => s + (p.mktValue ?? 0), 0);
  const optsMktValue = opts.reduce((s, p) => s + (p.mktValue ?? 0), 0);

  const stocksUnrealized = stocks.reduce((s, p) => s + (p.unrealizedPnl ?? 0), 0);
  const optsUnrealized   = opts.reduce((s, p) => s + (p.unrealizedPnl ?? 0), 0);
  const stocksDailyPnl   = stocks.some(p => p.dailyPnl != null)
    ? stocks.reduce((s, p) => s + (p.dailyPnl ?? 0), 0) : null;
  const optsDailyPnl     = opts.some(p => p.dailyPnl != null)
    ? opts.reduce((s, p) => s + (p.dailyPnl ?? 0), 0) : null;

  return (
    <>
      <style>{`
        @import url('https://fonts.googleapis.com/css2?family=IBM+Plex+Mono:wght@300;400;500;600&family=IBM+Plex+Sans:wght@300;400;500;600&display=swap');
        *, *::before, *::after { box-sizing: border-box; margin: 0; padding: 0; }
        :root {
          --bg: #080d16;
          --surface: #0f1621;
          --surface2: #161f30;
          --border: #1c2740;
          --accent: #38bdf8;
          --positive: #34d399;
          --negative: #f87171;
          --call: #a78bfa;
          --put: #fb923c;
          --neutral: #475569;
          --text: #e2e8f0;
          --text-muted: #64748b;
          --text-dim: #94a3b8;
          --font: 'IBM Plex Mono', monospace;
          --sans: 'IBM Plex Sans', sans-serif;
        }
        body { background: var(--bg); color: var(--text); font-family: var(--sans); font-size: 14px; min-height: 100vh; }

        /* Header */
        .header { display:flex; align-items:center; justify-content:space-between; padding:16px 28px; border-bottom:1px solid var(--border); background:var(--surface); position:sticky; top:0; z-index:100; }
        .header-left { display:flex; align-items:center; gap:14px; }
        .logo { font-family:var(--font); font-size:16px; font-weight:600; color:var(--accent); letter-spacing:-.5px; }
        .logo span { color:var(--text-muted); font-weight:300; }
        .header-right { display:flex; align-items:center; gap:10px; }

        /* Badges */
        .badge { font-family:var(--font); font-size:10px; font-weight:500; padding:3px 9px; border-radius:99px; letter-spacing:.5px; }
        .badge-live { background:rgba(52,211,153,.12); color:var(--positive); border:1px solid rgba(52,211,153,.25); }
        .badge-warn { background:rgba(251,191,36,.1); color:#fbbf24; border:1px solid rgba(251,191,36,.2); }
        .badge-off  { background:rgba(248,113,113,.1); color:var(--negative); border:1px solid rgba(248,113,113,.2); }
        .badge-mock { background:rgba(124,58,237,.15); color:#a78bfa; border:1px solid rgba(124,58,237,.3); animation:pulse 2s infinite; }
        @keyframes pulse { 0%,100%{opacity:1} 50%{opacity:.55} }
        .badge-type { font-family:var(--font); font-size:10px; padding:2px 6px; border-radius:4px; background:var(--border); color:var(--text-dim); }
        .badge-pc { font-family:var(--font); font-size:10px; font-weight:600; padding:2px 8px; border-radius:4px; letter-spacing:.5px; }
        .badge-pc.call { background:rgba(167,139,250,.15); color:var(--call); border:1px solid rgba(167,139,250,.25); }
        .badge-pc.put  { background:rgba(251,146,60,.15);  color:var(--put);  border:1px solid rgba(251,146,60,.25); }

        /* Account select */
        select { background:var(--surface2); color:var(--text); border:1px solid var(--border); border-radius:6px; padding:5px 10px; font-family:var(--font); font-size:12px; cursor:pointer; }
        select:focus { outline:1px solid var(--accent); }
        .filter-bar { display:flex; align-items:center; flex-wrap:wrap; gap:6px; margin-bottom:16px; font-size:12px; }
        .filter-label { color:var(--text-muted); text-transform:uppercase; letter-spacing:.06em; font-size:10px; margin-right:2px; }
        .tab.filter-chip { padding:4px 10px; border:1px solid var(--border); }
        .filter-note { color:var(--text-muted); font-size:11px; margin-left:6px; }

        /* Main */
        main { padding:24px 28px; max-width:1600px; margin:0 auto; }

        /* Error */
        .error-banner { background:rgba(248,113,113,.07); border:1px solid rgba(248,113,113,.2); color:#fca5a5; border-radius:8px; padding:10px 16px; margin-bottom:20px; font-family:var(--font); font-size:12px; }
        .offline-banner { display:flex; align-items:center; justify-content:space-between; gap:12px; background:rgba(251,191,36,.07); border-color:rgba(251,191,36,.25); color:#fcd34d; }

        /* Summary cards */
        .summary-grid { display:grid; grid-template-columns:repeat(auto-fit,minmax(180px,1fr)); gap:14px; margin-bottom:24px; }
        .card { background:var(--surface); border:1px solid var(--border); border-radius:10px; padding:18px 20px; }
        .card-label { font-size:10px; text-transform:uppercase; letter-spacing:1px; color:var(--text-muted); margin-bottom:7px; }
        .card-value { font-family:var(--font); font-size:20px; font-weight:600; }
        .hl-positive .card-value { color:var(--positive); }
        .hl-negative .card-value { color:var(--negative); }
        .hl-accent .card-value { color:var(--accent); }
        .hl-call .card-value { color:var(--call); }
        .card-daily-row { display:flex; align-items:center; justify-content:space-between; margin-top:10px; padding-top:8px; border-top:1px solid var(--border); }
        .card-daily-label { font-size:9px; text-transform:uppercase; letter-spacing:1px; color:var(--text-muted); }
        .card-daily-val { font-size:12px; }

        /* Delta summary */
        .delta-summary { background:var(--surface); border:1px solid var(--border); border-radius:10px; padding:16px 20px; margin-bottom:24px; }
        .delta-summary-title { font-size:10px; text-transform:uppercase; letter-spacing:1px; color:var(--text-muted); margin-bottom:12px; }
        .delta-chips { display:flex; flex-wrap:wrap; gap:8px; }
        .delta-chip { display:flex; align-items:center; gap:8px; border-radius:8px; padding:7px 14px; border:1px solid; }
        .chip-pos { background:rgba(52,211,153,.07); border-color:rgba(52,211,153,.2); }
        .chip-neg { background:rgba(248,113,113,.07); border-color:rgba(248,113,113,.2); }
        .chip-total { font-weight:600; }
        .chip-sym { font-family:var(--font); font-size:11px; color:var(--text-dim); }
        .chip-val { font-family:var(--font); font-size:13px; font-weight:500; }
        .chip-pos .chip-val { color:var(--positive); }
        .chip-neg .chip-val { color:var(--negative); }

        /* Today's movers */
        .movers-grid { display:grid; grid-template-columns:repeat(auto-fit,minmax(320px,1fr)); gap:20px; }
        .movers-col-title { font-family:var(--font); font-size:11px; font-weight:600; letter-spacing:.5px; margin-bottom:6px; }
        .mover-row { display:flex; align-items:center; gap:10px; padding:6px 0; border-bottom:1px solid var(--border); font-family:var(--font); font-size:12px; }
        .mover-row:last-child { border-bottom:none; }
        .mover-rank { width:14px; color:var(--text-muted); font-size:10px; }
        .mover-sym { flex:1; min-width:0; overflow:hidden; text-overflow:ellipsis; white-space:nowrap; color:var(--accent); font-weight:600; }
        .mover-pct { width:72px; text-align:right; font-weight:500; }
        .mover-pnl { width:96px; text-align:right; }
        .movers-empty { font-family:var(--font); font-size:12px; color:var(--text-muted); padding:6px 0; }

        /* Tabs */
        .tabs { display:flex; gap:2px; margin-bottom:14px; background:var(--surface); border:1px solid var(--border); border-radius:8px; padding:4px; width:fit-content; }
        .tab { font-family:var(--font); font-size:11px; font-weight:500; padding:6px 16px; border-radius:6px; cursor:pointer; color:var(--text-muted); border:none; background:transparent; transition:all .15s; letter-spacing:.3px; }
        .tab:hover { color:var(--text); }
        .tab.active { background:var(--surface2); color:var(--accent); border:1px solid var(--border); }

        /* Section head */
        .section-head { display:flex; align-items:center; justify-content:space-between; margin-bottom:12px; }
        .section-title { font-size:12px; font-weight:600; text-transform:uppercase; letter-spacing:1px; color:var(--text-dim); }
        .last-update { font-family:var(--font); font-size:10px; color:var(--text-muted); }
        .section-gap { margin-top:28px; }

        /* Table */
        /* The wrap is the scroll container (both axes) so the sticky <th> row stays visible;
           max-height leaves room for the sticky page header. */
        .table-wrap { overflow:auto; max-height:calc(100vh - 90px); border-radius:10px; border:1px solid var(--border); }
        table { width:100%; border-collapse:collapse; }
        thead { background:var(--surface2); }
        th { font-family:var(--font); font-size:10px; font-weight:500; text-transform:uppercase; letter-spacing:.7px; color:var(--text-muted); padding:11px 14px; text-align:left; border-bottom:1px solid var(--border); white-space:nowrap; position:sticky; top:0; z-index:2; background:var(--surface2); box-shadow:inset 0 -1px 0 var(--border); }
        td { padding:12px 14px; border-bottom:1px solid var(--border); color:var(--text); vertical-align:middle; }
        tbody tr:last-child td { border-bottom:none; }
        tbody tr { background:var(--surface); transition:background .12s; }
        tbody tr:hover { background:var(--surface2); }
        tbody tr.short-row td { opacity:.85; }
        tbody tr.group-row { background:var(--surface2); }
        tbody tr.group-row:hover { background:#1a2540; }
        tbody tr.group-row td { border-top:1px solid var(--border); padding-top:10px; padding-bottom:10px; }
        tbody tr.leg-row td { background:var(--surface); padding-top:9px; padding-bottom:9px; }
        .strategy-badge { font-family:var(--font); font-size:11px; font-weight:600; padding:3px 10px; border-radius:6px; background:rgba(56,189,248,.1); color:var(--accent); border:1px solid rgba(56,189,248,.2); letter-spacing:.3px; }
        .right { text-align:right; }
        .mono { font-family:var(--font); font-size:13px; }
        .symbol { font-family:var(--font); font-weight:600; color:var(--accent); font-size:13px; }
        .positive { color:var(--positive); }
        .negative { color:var(--negative); }
        .neutral  { color:var(--text-muted); }
        .greek-val { color:#93c5fd; }
        .high-iv { color:#fb923c; font-weight:600; }
        .med-iv { color:#fbbf24; }
        .empty { color:var(--text-muted); text-align:center; padding:40px; font-family:var(--font); font-size:13px; }

        /* DTE badge */
        .dte { font-family:var(--font); font-size:10px; padding:1px 5px; border-radius:4px; margin-left:5px; background:var(--border); color:var(--text-muted); }
        .dte-hot { background:rgba(248,113,113,.15); color:var(--negative); }
        .dte-warm { background:rgba(251,191,36,.1); color:#fbbf24; }

        /* Loading */
        .loading { display:flex; flex-direction:column; align-items:center; justify-content:center; min-height:60vh; gap:14px; }
        .spinner { width:36px; height:36px; border:2px solid var(--border); border-top-color:var(--accent); border-radius:50%; animation:spin .8s linear infinite; }
        @keyframes spin { to { transform:rotate(360deg); } }

        /* Login overlay */
        .login-overlay { position:fixed; inset:0; background:rgba(8,13,22,.92); backdrop-filter:blur(6px); display:flex; align-items:center; justify-content:center; z-index:999; }
        .login-card { background:var(--surface); border:1px solid var(--border); border-radius:16px; padding:40px 48px; text-align:center; max-width:420px; width:100%; }
        .login-logo { font-family:var(--font); font-size:22px; font-weight:600; color:var(--accent); margin-bottom:8px; }
        .login-subtitle { color:var(--text-muted); font-size:13px; margin-bottom:32px; }
        .login-status { font-family:var(--font); font-size:11px; color:var(--text-muted); margin-bottom:24px; display:flex; align-items:center; justify-content:center; gap:8px; }
        .login-btn { display:inline-block; font-family:var(--font); font-size:13px; font-weight:600; padding:12px 28px; border-radius:8px; border:none; cursor:pointer; transition:all .15s; }
        .login-btn-primary { background:var(--accent); color:#080d16; }
        .login-btn-primary:hover { opacity:.85; }
        .login-btn-secondary { background:var(--surface2); color:var(--text-dim); border:1px solid var(--border); margin-top:10px; }
        .login-btn-secondary:hover { color:var(--text); }
        .login-step { background:var(--surface2); border-radius:8px; padding:14px 18px; margin-bottom:20px; text-align:left; }
        .login-step-title { font-size:11px; text-transform:uppercase; letter-spacing:1px; color:var(--text-muted); margin-bottom:10px; }
        .login-step ol { padding-left:16px; line-height:2; color:var(--text-dim); font-size:12px; }
        /* Setup */
        .setup-card { background:var(--surface); border:1px solid var(--border); border-radius:10px; padding:22px; margin-top:22px; }
        .setup-card h3 { font-size:13px; font-weight:600; color:var(--accent); margin-bottom:14px; }
        .setup-card ol { padding-left:18px; line-height:2.2; color:var(--text-dim); font-size:13px; }
        .setup-card code { font-family:var(--font); font-size:12px; background:var(--surface2); padding:2px 7px; border-radius:4px; color:var(--accent); }

        /* Modal overlay */
        .modal-overlay { position:fixed; inset:0; background:rgba(8,13,22,.7); backdrop-filter:blur(4px); display:flex; align-items:center; justify-content:center; z-index:1000; }
        .modal { background:var(--surface); border:1px solid var(--border); border-radius:12px; padding:32px; max-width:420px; width:100%; box-shadow:0 20px 60px rgba(0,0,0,.5); }
        .modal h2 { margin:0 0 12px 0; font-size:18px; color:var(--text); font-family:var(--sans); font-weight:600; }
        .modal p { margin:0 0 24px 0; font-size:14px; color:var(--text-muted); }
        .modal-buttons { display:flex; gap:12px; justify-content:flex-end; }
        .modal-buttons button { padding:10px 20px; border-radius:6px; border:1px solid var(--border); background:var(--surface2); color:var(--text); cursor:pointer; font-size:14px; font-family:var(--sans); transition:all .15s; }
        .modal-buttons button:first-child { background:var(--accent); color:#080d16; border:none; font-weight:600; }
        .modal-buttons button:first-child:hover { opacity:.85; }
        .modal-buttons button:hover { background:var(--surface2); border-color:#3d4d5c; }

        /* Toast notification */
        .toast { position:fixed; bottom:20px; right:20px; padding:14px 20px; border-radius:6px; font-size:14px; z-index:999; animation:slideIn .3s ease-in-out; font-family:var(--font); }
        .toast-success { background:#10b981; color:white; }
        .toast-error { background:#ef4444; color:white; }
        .toast-warning { background:#f59e0b; color:white; }
        .toast-info { background:#3b82f6; color:white; }
        @keyframes slideIn { from { transform:translateX(100%); opacity:0; } to { transform:translateX(0); opacity:1; } }
      `}</style>

      <div className="header">
        <div className="header-left">
          <div className="logo">IB<span>/</span>Dashboard</div>
          <StatusBadge connected={connected} authenticated={authenticated} usingMock={usingMock} />
        </div>
        <div className="header-right">
          {accounts.length > 0 && (
            <select value={selectedAccount} onChange={e => setSelectedAccount(e.target.value)}>
              {accounts.map(a => (
                <option key={a.accountId ?? a.id} value={a.accountId ?? a.id}>
                  {a.accountId ?? a.id} {a.accountTitle ? `— ${a.accountTitle}` : ""}
                </option>
              ))}
            </select>
          )}
        </div>
      </div>

      {/* Login overlay — shown when not authenticated */}
      {!loading && !authenticated && !hasCache && (
        <div className="login-overlay">
          <div className="login-card">
            <div className="login-logo">IB / Dashboard</div>
            <div className="login-subtitle">Interactive Brokers Session Required</div>

            <div className="login-step">
              <div className="login-step-title">How to connect</div>
              <ol>
                <li>Run <strong>.\run.bat</strong> (starts the IB Gateway)</li>
                <li>Click the button below to log in</li>
                <li>Enter your IB credentials</li>
                <li>Return here — dashboard loads automatically</li>
              </ol>
            </div>

            <div className="login-status">
              <div className="spinner" style={{ width: 12, height: 12, borderWidth: 1.5 }} />
              {connected ? "Waiting for IB login…" : (error ?? "Checking connection…")}
            </div>

            <button className="login-btn login-btn-primary" onClick={() => window.open("https://localhost:5000", "_blank")}>
              Open IB Gateway Login ↗
            </button>
            <br />
            <button className="login-btn login-btn-secondary" onClick={init}>
              Check Connection
            </button>
          </div>
        </div>
      )}

      <main>
        {loading ? (
          <div className="loading">
            <div className="spinner" />
            <span style={{ color: "var(--text-muted)", fontFamily: "var(--font)", fontSize: 12 }}>Connecting to IB Gateway…</span>
          </div>
        ) : (authenticated || hasCache) ? (
          <>
            {!authenticated && (
              <div className="error-banner offline-banner">
                <span>⚠ IB is not logged in — showing positions from the last sync. Refresh needs a live session.</span>
                <button className="tab" onClick={() => window.open("https://localhost:5000", "_blank")}>Log in to IB ↗</button>
              </div>
            )}
            {error && <div className="error-banner">⚠ {error}</div>}

            {/* Industry / market-cap filters */}
            {positions.length > 0 && (
              <FilterBar positions={positions} filters={filters} setFilters={setFilters}
                shown={shown.filter(p => !p.is_closed).length} />
            )}

            {/* Summary cards */}
            <div className="summary-grid">
              <SummaryCard label="Portfolio Value" value={fmtCurrency(totalMktValue)} highlight="accent" />
              <SummaryCard label="Unrealized P&L" value={fmtCurrency(totalUnrealized)} highlight={totalUnrealized >= 0 ? "positive" : "negative"} />
              <SummaryCard label="Net Liquidation" value={fmtCurrency(base.netliquidationvalue)} />
              <SummaryCard label="Cash" value={fmtCurrency(base.cashbalance)} />
              <SummaryCard label="Options Exposure" value={fmtCurrency(optsMktValue)} highlight="call" />
              <SummaryCard label="Option Positions" value={opts.length} />
              <PnlSplitCard label="Unreal P&L — Shares" total={stocks.length ? stocksUnrealized : null} daily={stocksDailyPnl} />
              <PnlSplitCard label="Unreal P&L — Options" total={opts.length ? optsUnrealized : null} daily={optsDailyPnl} />
            </div>

            {/* Delta exposure */}
            {opts.length > 0 && <DeltaSummary positions={shown} />}

            {/* Today's movers */}
            {shown.length > 0 && <TodayMovers positions={shown} live={liveChanges} liveAt={liveAt} />}

            {/* Tab controls */}
            <div className="section-head">
              <div className="tabs">
                <button className={`tab ${activeTab === "all" ? "active" : ""}`} onClick={() => setActiveTab("all")}>All</button>
                <button className={`tab ${activeTab === "stocks" ? "active" : ""}`} onClick={() => setActiveTab("stocks")}>Equities ({stocks.length})</button>
                <button className={`tab ${activeTab === "options" ? "active" : ""}`} onClick={() => setActiveTab("options")}>Options ({opts.length})</button>
              </div>
              <div style={{ display: "flex", alignItems: "center", gap: 15 }}>
                {/* Status bar with freshness indicator */}
                {!usingMock && (
                  <div style={{ display: "flex", alignItems: "center", gap: 20, fontSize: 12 }}>
                    <span style={{ color: isFresh ? "var(--positive)" : "var(--put)" }}>
                      {isFresh ? "✓ Fresh" : "⚠ Cached"}
                      {parseUtc(lastSynced) && ` · ${parseUtc(lastSynced).toLocaleString([], { month: "short", day: "numeric", hour: "2-digit", minute: "2-digit" })}`}
                      {!lastSynced && " · never synced"}
                    </span>
                    <span style={{ color: "var(--text-muted)", fontFamily: "var(--font)" }}>
                      {openCount} open {openCount === 1 ? "position" : "positions"}
                      {closedCount > 0 && ` · ${closedCount} closed`}
                    </span>
                  </div>
                )}
                {lastUpdate && usingMock && <span className="last-update">Updated {lastUpdate.toLocaleTimeString()} · auto 10m</span>}
                {usingMock && <span className="last-update" style={{ color: "#a78bfa" }}>Demo data</span>}
                {!usingMock && (
                  <button
                    className="tab"
                    onClick={handleRefresh}
                    disabled={refreshing}
                    title="Refresh now"
                    style={{ opacity: refreshing ? 0.5 : 1, cursor: refreshing ? "default" : "pointer" }}
                  >
                    {refreshing ? "Syncing…" : "↺ Refresh"}
                  </button>
                )}
              </div>
            </div>

            {/* Equities */}
            {(activeTab === "all" || activeTab === "stocks") && (
              <div className={activeTab === "all" ? "" : ""}>
                {activeTab === "all" && (
                  <div className="section-head" style={{ marginBottom: 10 }}>
                    <div className="section-title">Equities & ETFs</div>
                  </div>
                )}
                <StocksTable positions={shown.filter(p => !p.is_closed)} />
              </div>
            )}

            {/* Options */}
            {(activeTab === "all" || activeTab === "options") && (
              <div className={activeTab === "all" ? "section-gap" : ""}>
                {activeTab === "all" && (
                  <div className="section-head" style={{ marginBottom: 10 }}>
                    <div className="section-title">Options — Greeks</div>
                  </div>
                )}
                <OptionsTable positions={shown.filter(p => !p.is_closed)} accountId={selectedAccount} />
              </div>
            )}

          </>
        ) : null}
      </main>

      {/* Modal overlay */}
      {modalVisible && (
        <div className="modal-overlay" onClick={() => setModalVisible(false)}>
          <div className="modal" onClick={e => e.stopPropagation()}>
            <h2>{modalContent?.title}</h2>
            <p>{modalContent?.message}</p>
            <div className="modal-buttons">
              {modalContent?.buttons?.map((btn, i) => (
                <button key={i} onClick={() => { btn.onClick?.(); setModalVisible(false); }}>
                  {btn.label}
                </button>
              ))}
            </div>
          </div>
        </div>
      )}

      {/* Toast notification */}
      {toast && (
        <div className={`toast toast-${toast.type}`}>
          {toast.message}
        </div>
      )}
    </>
  );
}
