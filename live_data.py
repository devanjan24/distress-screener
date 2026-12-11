"""Live mode: fetch ~4 years of annual financials for any NSE-listed company from
Yahoo Finance (free, via yfinance) and map them to the same fields the scorer uses.

Yahoo data is unofficial; fields it doesn't publish for a company stay NaN and
show as n/a -- the tool never guesses. In production this module is the only
thing you'd swap for a paid feed (Capitaline / Prowess / Bloomberg).
"""
from __future__ import annotations

import numpy as np
import pandas as pd

# our field -> candidate Yahoo row labels (first one present wins)
FIELDS = {
    # income statement
    "sales": ["Total Revenue", "Operating Revenue"],
    "gross_profit": ["Gross Profit"],
    "sga_total": ["Selling General And Administration"],
    "ebit": ["EBIT"],
    "ebitda_op": ["Normalized EBITDA", "EBITDA"],
    "interest": ["Interest Expense", "Interest Expense Non Operating"],
    "depreciation": ["Reconciled Depreciation", "Depreciation And Amortization In Income Statement"],
    "net_profit": ["Net Income", "Net Income Common Stockholders"],
    "pbt": ["Pretax Income"],
    # balance sheet
    "total_assets": ["Total Assets"],
    "current_assets": ["Current Assets"],
    "current_liabilities": ["Current Liabilities"],
    "total_liabilities": ["Total Liabilities Net Minority Interest"],
    "equity": ["Stockholders Equity", "Common Stock Equity"],
    "reserves": ["Retained Earnings"],
    "borrowings": ["Total Debt"],
    "net_block": ["Net PPE"],
    "receivables": ["Accounts Receivable", "Receivables"],
    "inventory": ["Inventory"],
    "cash": ["Cash And Cash Equivalents"],
    "shares": ["Ordinary Shares Number", "Share Issued"],
    # cash flow
    "cfo": ["Operating Cash Flow", "Cash Flow From Continuing Operating Activities"],
}
CRORE = 1e7


def to_ticker(name: str) -> str:
    name = name.strip().upper()
    return name if "." in name else f"{name}.NS"


def frames_to_fields(*statements: pd.DataFrame) -> pd.DataFrame:
    """Yahoo statements are rows=line items, cols=period-end dates (in rupees)."""
    combined = pd.concat([s for s in statements if s is not None and not s.empty])
    combined = combined[~combined.index.duplicated()]
    out = {}
    for field, labels in FIELDS.items():
        row = next((combined.loc[l] for l in labels if l in combined.index), None)
        out[field] = row if row is not None else pd.Series(np.nan, index=combined.columns)
    df = pd.DataFrame(out)
    df.index = pd.to_datetime(df.index)
    df = df.sort_index().apply(pd.to_numeric, errors="coerce")
    money = [c for c in df.columns if c != "shares"]
    df[money] = df[money] / CRORE
    df["interest"] = df["interest"].abs()
    df["working_capital"] = df["current_assets"] - df["current_liabilities"]
    df = df.dropna(how="all", subset=["sales", "total_assets"])
    df.index.name = "fy_end"
    return df


def fetch_live(name: str) -> pd.DataFrame:
    import yfinance as yf  # imported here so the rest of the tool works without it

    t = yf.Ticker(to_ticker(name))
    df = frames_to_fields(t.income_stmt, t.balance_sheet, t.cashflow)
    if df.empty:
        raise ValueError(f"Yahoo returned no annual data for {to_ticker(name)}")
    return df


def search_companies(query: str, limit: int = 8) -> list[dict]:
    """Company name (or symbol) -> Indian listed equities, NSE first.
    Uses Yahoo Finance search; returns [{'symbol': 'M&M.NS', 'name': ..., 'exchange': 'NSE'}]."""
    import yfinance as yf

    query = query.strip()
    if not query:
        return []
    quotes = yf.Search(query, max_results=20).quotes or []
    out, seen = [], set()
    for q in quotes:
        sym = q.get("symbol", "")
        if q.get("quoteType") != "EQUITY" or not sym.endswith((".NS", ".BO")):
            continue
        base = sym.rsplit(".", 1)[0]
        if base in seen:  # same company on NSE and BSE: keep the first (NSE preferred below)
            continue
        seen.add(base)
        out.append({"symbol": sym, "name": q.get("longname") or q.get("shortname") or base,
                    "exchange": "NSE" if sym.endswith(".NS") else "BSE"})
    out.sort(key=lambda m: m["exchange"] != "NSE")  # stable: keeps Yahoo's relevance order within NSE
    # a bare symbol typed by the user is still accepted even if search returns nothing
    if not out and " " not in query:
        out = [{"symbol": to_ticker(query), "name": query.upper(), "exchange": "NSE"}]
    return out[:limit]


NSE_LIST_URL = "https://nsearchives.nseindia.com/content/equities/EQUITY_L.csv"


def load_company_list(cache_path) -> "pd.DataFrame | None":
    """NSE's official list of listed equities (symbol + company name), downloaded
    once and cached to disk. Returns None if it can't be downloaded or read."""
    import io
    import urllib.request
    from pathlib import Path

    cache_path = Path(cache_path)
    try:
        if not cache_path.exists():
            req = urllib.request.Request(NSE_LIST_URL, headers={
                "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64)", "Accept": "text/csv,*/*"})
            raw = urllib.request.urlopen(req, timeout=20).read().decode("utf-8", "replace")
            cache_path.parent.mkdir(parents=True, exist_ok=True)
            cache_path.write_text(raw, encoding="utf-8")
        df = pd.read_csv(cache_path)
        df.columns = [c.strip().upper() for c in df.columns]
        out = df.rename(columns={"SYMBOL": "symbol", "NAME OF COMPANY": "name"})[["symbol", "name"]]
        if "SERIES" in df.columns:  # keep normal equity series only
            out = out[df["SERIES"].astype(str).str.strip().isin(["EQ", "BE", "BZ", "SM", "ST"])]
        out = out.dropna().drop_duplicates("symbol")
        return out.sort_values("name").reset_index(drop=True) if len(out) > 100 else None
    except Exception:
        return None
