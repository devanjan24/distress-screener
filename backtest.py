"""Backtest: does the pre-registered rule flag defaulters early, without flagging peers?

No look-ahead: a fiscal year counts as 'known' only if its year-end is at least
6 months before the default date (Indian annual reports/AGMs land within ~6 months).
  T-1 = latest such year;  T-2 = the year before it.
Controls are scored on the same fiscal years as their paired defaulter.

Usage: python backtest.py            (expects data/screener/<SLUG>.xlsx)
"""
from __future__ import annotations

from pathlib import Path

import pandas as pd

from scores import derive, distress_signals, score_year
from screener_parser import parse_screener

ROOT = Path(__file__).parent
DATA = ROOT / "data" / "screener"
PUBLICATION_LAG = pd.DateOffset(months=6)


def pick_years(index: pd.DatetimeIndex, default_date: pd.Timestamp):
    known = [d for d in index if d + PUBLICATION_LAG <= default_date]
    if not known:
        return None, None
    t1 = known[-1]
    t2 = known[-2] if len(known) >= 2 else None
    return t1, t2


def nearest_year(index, target):
    """For a control: its fiscal year-end closest to the defaulter's (within 6 months)."""
    if target is None or len(index) == 0:
        return None
    best = min(index, key=lambda d: abs((d - target).days))
    return best if abs((best - target).days) <= 183 else None


def run(companies_csv=ROOT / "companies.csv", data_dir=DATA) -> pd.DataFrame:
    cos = pd.read_csv(companies_csv, parse_dates=["default_date"])
    frames, horizons = {}, {}
    missing = []
    for _, c in cos.iterrows():
        f = Path(data_dir) / f"{c.screener_slug}.xlsx"
        if not f.exists():
            missing.append(c.company)
            continue
        frames[c.company] = derive(parse_screener(f))

    for pid, grp in cos.groupby("pair_id"):
        dft = grp[grp.group == "defaulter"].iloc[0]
        if dft.company not in frames:
            continue
        t1, t2 = pick_years(frames[dft.company].index, dft.default_date)
        horizons[pid] = (t1, t2)

    rows = []
    for _, c in cos.iterrows():
        if c.company not in frames or c.pair_id not in horizons:
            continue
        d = frames[c.company]
        for label, target in zip(("T-1", "T-2"), horizons[c.pair_id]):
            fy = target if c.group == "defaulter" else nearest_year(d.index, target)
            if fy is None or fy not in d.index:
                continue
            m = score_year(d, fy)
            rows.append({"company": c.company, "group": c.group, "pair_id": c.pair_id,
                         "horizon": label, **m, **distress_signals(m)})
    if missing:
        print("Missing data files for:", ", ".join(missing))
    return pd.DataFrame(rows)


def summarise(res: pd.DataFrame) -> pd.DataFrame:
    out = []
    for h in ("T-1", "T-2"):
        r = res[res.horizon == h]
        dft, ctl = r[r.group == "defaulter"], r[r.group == "control"]
        out.append({
            "horizon": h,
            "defaulters_flagged": f"{int(dft.DISTRESS_FLAG.sum())}/{len(dft)}",
            "controls_false_alarm": f"{int(ctl.DISTRESS_FLAG.sum())}/{len(ctl)}",
            "defaulters_z2_distress_only": f"{int(dft.S1_z2_distress.sum())}/{len(dft)}",
            "manipulation_flag_defaulters": f"{int(dft.MANIPULATION_FLAG.sum())}/{len(dft)}",
            "manipulation_flag_controls": f"{int(ctl.MANIPULATION_FLAG.sum())}/{len(ctl)}",
        })
    return pd.DataFrame(out)


if __name__ == "__main__":
    res = run()
    if res.empty:
        raise SystemExit("No results - add Screener exports to data/screener/")
    pd.set_option("display.width", 200)
    cols = ["company", "group", "horizon", "fy_end", "z2", "icr", "debt_ebitda",
            "cfo_ebitda", "f_score", "m_score", "n_signals", "DISTRESS_FLAG", "MANIPULATION_FLAG"]
    print(res[cols].round(2).to_string(index=False))
    print()
    print(summarise(res).to_string(index=False))
    res.to_csv(ROOT / "backtest_results.csv", index=False)
    summarise(res).to_csv(ROOT / "backtest_summary.csv", index=False)
