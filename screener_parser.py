"""Parse a Screener.in 'Export to Excel' workbook (the 'Data Sheet' tab) into a tidy
DataFrame indexed by fiscal-year-end date, one column per line item (Rs crore).

The parser is label-driven, not position-driven, so small layout changes in
Screener's export don't break it. Anything it can't find becomes NaN.
"""
from __future__ import annotations

import sys
from pathlib import Path

import pandas as pd
from openpyxl import load_workbook

# Screener label -> our field name. Matching is case-insensitive on the stripped label.
PL_MAP = {
    "sales": "sales",
    "raw material cost": "raw_material",
    "change in inventory": "chg_inventory",
    "power and fuel": "power_fuel",
    "other mfr. exp": "other_mfr",
    "employee cost": "employee",
    "selling and admin": "sga",
    "other expenses": "other_exp",
    "other income": "other_income",
    "depreciation": "depreciation",
    "interest": "interest",
    "profit before tax": "pbt",
    "tax": "tax",
    "net profit": "net_profit",
}
BS_MAP = {
    "equity share capital": "equity_capital",
    "reserves": "reserves",
    "borrowings": "borrowings",
    "other liabilities": "other_liabilities",
    "total": "total_assets",  # first 'Total' in the section (liabilities = assets)
    "net block": "net_block",
    "capital work in progress": "cwip",
    "investments": "investments",
    "other assets": "other_assets",
    "receivables": "receivables",
    "inventory": "inventory",
    "cash & bank": "cash",
    "no. of equity shares": "shares",
}
CF_MAP = {
    "cash from operating activity": "cfo",
    "cash from investing activity": "cfi",
    "cash from financing activity": "cff",
}
SECTIONS = {
    "profit & loss": PL_MAP,
    "balance sheet": BS_MAP,
    "cash flow:": CF_MAP,
    "cash flow": CF_MAP,
}
STOP_SECTIONS = {"quarters", "price:", "derived:", "meta"}
PL_ZERO_OK = ["raw_material", "chg_inventory", "power_fuel", "other_mfr", "employee", "sga",
              "other_exp", "other_income", "depreciation", "interest", "tax"]
BS_ZERO_OK = ["borrowings", "cwip", "investments", "receivables", "inventory", "cash"]


def _norm(x) -> str:
    return str(x).strip().lower() if x is not None else ""


def parse_screener(path: str | Path) -> pd.DataFrame:
    wb = load_workbook(path, data_only=True, read_only=True)
    ws = wb["Data Sheet"] if "Data Sheet" in wb.sheetnames else wb.worksheets[0]

    data: dict[str, dict] = {}
    current_map = None
    dates: list = []
    for row in ws.iter_rows(values_only=True):
        label = _norm(row[0])
        if not label:
            continue
        if label in SECTIONS:
            current_map, dates = SECTIONS[label], []
            continue
        if label in STOP_SECTIONS:
            current_map, dates = None, []
            continue
        if current_map is None:
            continue
        if label == "report date":
            dates = [pd.Timestamp(v) if v is not None else None for v in row[1:]]
            continue
        field = current_map.get(label)
        if field and dates and field not in data:  # keep first occurrence only
            data[field] = {d: v for d, v in zip(dates, row[1:]) if d is not None}

    df = pd.DataFrame(data)
    if df.empty:
        raise ValueError(f"No recognisable Screener data found in {path}")
    df.index = pd.to_datetime(df.index)
    df = df.sort_index().apply(pd.to_numeric, errors="coerce")

    # Screener leaves a cell BLANK when the value is zero (e.g. a debt-free
    # company's Borrowings / Interest). For items that can legitimately be zero,
    # blank = 0 -- but only in years where that statement has data, and never
    # for anchor items (sales, total assets, profit, CFO), which stay NaN.
    for anchor, items in (("sales", PL_ZERO_OK), ("total_assets", BS_ZERO_OK)):
        if anchor in df:
            has_stmt = df[anchor].notna()
            for c in items:
                if c not in df:
                    df[c] = float("nan")
                df.loc[has_stmt, c] = df.loc[has_stmt, c].fillna(0.0)
    df.index.name = "fy_end"
    return df


if __name__ == "__main__":
    print(parse_screener(sys.argv[1]).T.to_string())
