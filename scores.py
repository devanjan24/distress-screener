"""Credit-distress scores computed from Screener.in line items.

Every approximation forced by Screener's condensed statements is listed here,
because each one is a likely interview question.

  Current assets (CA)      ~ Other Assets  (Screener rolls receivables, inventory,
                             cash and loans/advances into it; includes some
                             non-current advances -> CA slightly overstated)
  Current liabilities (CL) ~ Other Liabilities (includes some long-term provisions)
  Total liabilities (TL)   = Borrowings + Other Liabilities
  Retained earnings (RE)   ~ Reserves (Indian reserves also hold securities
                             premium -> RE overstated for equity-funded companies)
  PP&E                     = Net Block
  COGS                     = Raw material + Power & fuel + Other mfg - Change in inventory
  SG&A                     = Selling & admin + Employee cost
  EBIT                     = PBT + Interest (reported, so includes other income and
                             exceptional items -- Altman's definition)
  Operating EBITDA         = EBIT + Depreciation - Other income
  Total assets             = year-end (not average) to avoid needing a third year
"""
from __future__ import annotations

import numpy as np
import pandas as pd

Z_DISTRESS, Z_SAFE = 1.1, 2.6          # Altman Z'' (no constant) zones
M_THRESHOLD = -1.78                   # Beneish 8-variable cut-off


def _safe_div(a, b):
    try:
        if b is None or pd.isna(b) or b == 0 or pd.isna(a):
            return np.nan
        return a / b
    except TypeError:
        return np.nan


def derive(df: pd.DataFrame) -> pd.DataFrame:
    """Add derived line items. Missing inputs propagate as NaN.
    A derived field already supplied by the data source (e.g. live mode gives
    'current_assets' directly) is kept, never overwritten by an approximation."""
    d = df.copy()
    g = lambda c: d[c] if c in d else pd.Series(np.nan, index=d.index)

    def put(col, value):
        if col not in d or d[col].isna().all():
            d[col] = value

    put("equity", g("equity_capital") + g("reserves"))
    put("total_liabilities", g("borrowings") + g("other_liabilities"))
    put("current_assets", g("other_assets"))
    put("current_liabilities", g("other_liabilities"))
    put("working_capital", d["current_assets"] - d["current_liabilities"])
    cogs = (g("raw_material").fillna(0) + g("power_fuel").fillna(0)
            + g("other_mfr").fillna(0) - g("chg_inventory").fillna(0))
    put("gross_profit", g("sales") - cogs)
    put("sga_total", g("sga").fillna(0) + g("employee").fillna(0))
    put("ebit", g("pbt") + g("interest"))
    put("ebitda_op", d["ebit"] + g("depreciation") - g("other_income").fillna(0))
    for c in ("receivables", "net_block", "shares", "cfo", "borrowings", "reserves",
              "interest", "depreciation", "net_profit", "sales", "total_assets"):
        if c not in d:
            d[c] = np.nan
    return d


def altman_z2(r) -> float:
    ta, tl = r["total_assets"], r["total_liabilities"]
    x1 = _safe_div(r["working_capital"], ta)
    x2 = _safe_div(r["reserves"], ta)
    x3 = _safe_div(r["ebit"], ta)
    x4 = _safe_div(r["equity"], tl)
    return 6.56 * x1 + 3.26 * x2 + 6.72 * x3 + 1.05 * x4


def _index(num_cur, num_prev, floor: float = 0.0):
    """Year-on-year ratio index used by Beneish. Only meaningful when both years'
    values are positive and the base isn't vanishingly small; otherwise (negative
    margins, near-zero base, approximation artefacts) it returns NaN instead of an
    exploding number. `floor` is the minimum base for share-of-assets ratios."""
    if pd.isna(num_cur) or pd.isna(num_prev) or num_cur <= floor or num_prev <= floor:
        return np.nan
    return num_cur / num_prev


def beneish_m(cur, prev, max_neutralised: int = 2) -> float:
    """8-variable Beneish M. An index that can't be computed meaningfully is set to
    1.0 (neutral: 'no change'); if more than `max_neutralised` of the 7 indices
    need that, the score is unreliable and NaN is returned. TATA is a level, not
    an index, and is required."""
    s, s0 = cur["sales"], prev["sales"]
    aq = lambda r: 1 - _safe_div(r["current_assets"] + r["net_block"], r["total_assets"])
    dep = lambda r: _safe_div(r["depreciation"], r["depreciation"] + r["net_block"])
    lev = lambda r: _safe_div(r["total_liabilities"], r["total_assets"])
    idx = {
        "dsri": _index(_safe_div(cur["receivables"], s), _safe_div(prev["receivables"], s0)),
        "gmi": _index(_safe_div(prev["gross_profit"], s0), _safe_div(cur["gross_profit"], s)),
        "aqi": _index(aq(cur), aq(prev), floor=0.02),  # <2% of assets = noise
        "sgi": _index(s, s0),
        "depi": _index(dep(prev), dep(cur), floor=0.005),
        "sgai": _index(_safe_div(cur["sga_total"], s), _safe_div(prev["sga_total"], s0)),
        "lvgi": _index(lev(cur), lev(prev)),
    }
    tata = _safe_div(cur["net_profit"] - cur["cfo"], cur["total_assets"])
    neutralised = sum(pd.isna(v) for v in idx.values())
    if neutralised > max_neutralised or pd.isna(tata):
        return np.nan
    i = {k: (1.0 if pd.isna(v) else v) for k, v in idx.items()}
    return (-4.84 + 0.92 * i["dsri"] + 0.528 * i["gmi"] + 0.404 * i["aqi"] + 0.892 * i["sgi"]
            + 0.115 * i["depi"] - 0.172 * i["sgai"] + 4.679 * tata - 0.327 * i["lvgi"])


def piotroski_f(cur, prev) -> tuple[int, int]:
    """Returns (score, number of signals that could be computed)."""
    roa = _safe_div(cur["net_profit"], cur["total_assets"])
    roa0 = _safe_div(prev["net_profit"], prev["total_assets"])
    cfo_ta = _safe_div(cur["cfo"], cur["total_assets"])
    lev = _safe_div(cur["borrowings"], cur["total_assets"])
    lev0 = _safe_div(prev["borrowings"], prev["total_assets"])
    cr = _safe_div(cur["current_assets"], cur["current_liabilities"])
    cr0 = _safe_div(prev["current_assets"], prev["current_liabilities"])
    gm = _safe_div(cur["gross_profit"], cur["sales"])
    gm0 = _safe_div(prev["gross_profit"], prev["sales"])
    at = _safe_div(cur["sales"], cur["total_assets"])
    at0 = _safe_div(prev["sales"], prev["total_assets"])
    tests = [
        (roa, lambda: roa > 0),
        (cur["cfo"], lambda: cur["cfo"] > 0),
        (roa - roa0, lambda: roa > roa0),
        (cfo_ta - roa, lambda: cfo_ta > roa),
        (lev - lev0, lambda: lev < lev0),
        (cr - cr0, lambda: cr > cr0),
        (cur.get("shares", np.nan) - prev.get("shares", np.nan),
         lambda: cur["shares"] <= prev["shares"]),
        (gm - gm0, lambda: gm > gm0),
        (at - at0, lambda: at > at0),
    ]
    score = n = 0
    for val, test in tests:
        if pd.notna(val):
            n += 1
            score += int(test())
    return score, n


def score_year(d: pd.DataFrame, fy_end: pd.Timestamp) -> dict:
    """All metrics for one fiscal year (needs the prior year for M and F)."""
    idx = list(d.index)
    i = idx.index(fy_end)
    cur = d.iloc[i]
    prev = d.iloc[i - 1] if i > 0 else None
    out = {
        "fy_end": fy_end.date(),
        "z2": altman_z2(cur),
        "icr": _safe_div(cur["ebit"], cur["interest"]),
        "debt_ebitda": _safe_div(cur["borrowings"], cur["ebitda_op"]),
        "ebitda_op": cur["ebitda_op"],
        "cfo_ebitda": _safe_div(cur["cfo"], cur["ebitda_op"]),
        "cfo": cur["cfo"],
    }
    if prev is not None:
        out["m_score"] = beneish_m(cur, prev)
        out["f_score"], out["f_signals"] = piotroski_f(cur, prev)
    else:
        out["m_score"], out["f_score"], out["f_signals"] = np.nan, np.nan, 0
    return out


# ---- Pre-registered decision rule (fixed BEFORE running the backtest) ----
def distress_signals(m: dict) -> dict:
    s = {
        "S1_z2_distress": pd.notna(m["z2"]) and m["z2"] < Z_DISTRESS,
        "S2_icr_lt_1.5": pd.notna(m["icr"]) and m["icr"] < 1.5,
        "S3_lev_gt_5_or_neg_ebitda": (pd.notna(m["ebitda_op"]) and m["ebitda_op"] <= 0)
                                     or (pd.notna(m["debt_ebitda"]) and m["debt_ebitda"] > 5),
        "S4_weak_cash_conversion": (pd.notna(m["cfo"]) and m["cfo"] < 0)
                                   or (pd.notna(m["cfo_ebitda"]) and m["cfo_ebitda"] < 0.5),
        "S5_f_le_3": pd.notna(m["f_score"]) and m.get("f_signals", 0) >= 7 and m["f_score"] <= 3,
    }
    s["n_signals"] = int(sum(s.values()))
    s["DISTRESS_FLAG"] = s["n_signals"] >= 2
    s["MANIPULATION_FLAG"] = pd.notna(m["m_score"]) and m["m_score"] > M_THRESHOLD
    return s
