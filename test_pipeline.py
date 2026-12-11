"""Synthetic end-to-end test: builds two fake Screener-style workbooks
(one healthy, one deteriorating), runs the backtest, and checks Z'' by hand."""
import sys
import tempfile
from pathlib import Path

import pandas as pd
from openpyxl import Workbook

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from backtest import run, summarise  # noqa: E402
from scores import derive, altman_z2  # noqa: E402
from screener_parser import parse_screener  # noqa: E402

DATES = [pd.Timestamp(f"{y}-03-31") for y in range(2013, 2019)]


def write_sheet(path, pl, bs, cf):
    wb = Workbook()
    ws = wb.active
    ws.title = "Data Sheet"
    ws.append(["COMPANY NAME", "TEST"])
    ws.append(["META"])
    ws.append(["Number of shares", 100])
    ws.append([])
    for title, block in (("PROFIT & LOSS", pl), ("Quarters", None),
                         ("BALANCE SHEET", bs), ("CASH FLOW:", cf)):
        ws.append([title])
        if block is None:
            ws.append(["Report Date", "2018-06-30"])
            ws.append(["Sales", 999999])  # must be ignored
            continue
        ws.append(["Report Date"] + [d.to_pydatetime() for d in DATES])
        for k, v in block.items():
            ws.append([k] + list(v))
    ws.append(["PRICE:"] + [100] * len(DATES))
    wb.save(path)


def company(trend):
    """trend=+1 healthy and growing, -1 deteriorating."""
    n = len(DATES)
    t = range(n)
    sales = [1000 * (1 + 0.1 * trend * i) for i in t]
    pl = {
        "Sales": sales,
        "Raw Material Cost": [s * (0.5 - 0.03 * trend * i) for i, s in zip(t, sales)],
        "Change in Inventory": [5] * n,
        "Power and Fuel": [s * 0.05 for s in sales],
        "Other Mfr. Exp": [s * 0.05 for s in sales],
        "Employee Cost": [s * 0.1 for s in sales],
        "Selling and admin": [s * 0.05 for s in sales],
        "Other Expenses": [s * 0.02 for s in sales],
        "Other Income": [10] * n,
        "Depreciation": [40] * n,
        "Interest": [30 if trend > 0 else 60 + 40 * i for i in t],
    }
    ebit_like = [s - s * (0.5 - 0.03 * trend * i) - s * 0.27 - 5 + 10 - 40
                 for i, s in zip(t, sales)]
    pbt = [e - it for e, it in zip(ebit_like, pl["Interest"])]
    pl["Profit before tax"] = pbt
    pl["Tax"] = [max(p, 0) * 0.25 for p in pbt]
    pl["Net profit"] = [p - x for p, x in zip(pbt, pl["Tax"])]
    borrow = [300 if trend > 0 else 800 + 300 * i for i in t]
    other_liab = [300 + 20 * i for i in t]
    equity_cap = [50] * n
    reserves = [700 + 80 * i if trend > 0 else 400 - 120 * i for i in t]
    total = [e + r + b + o for e, r, b, o in zip(equity_cap, reserves, borrow, other_liab)]
    net_block = [tt * 0.45 for tt in total]
    bs = {
        "Equity Share Capital": equity_cap, "Reserves": reserves,
        "Borrowings": borrow, "Other Liabilities": other_liab, "Total": total,
        "Net Block": net_block, "Capital Work in Progress": [0] * n,
        "Investments": [tt * 0.05 for tt in total],
        "Other Assets": [tt * 0.5 for tt in total], "Total ": total,
        "Receivables": [s * (0.15 if trend > 0 else 0.15 + 0.05 * i) for i, s in zip(t, sales)],
        "Inventory": [s * 0.1 for s in sales], "Cash & Bank": [50] * n,
        "No. of Equity Shares": [5e7] * n if trend > 0 else [5e7 * (1 + 0.1 * i) for i in t],
    }
    cf = {
        "Cash from Operating Activity": [p * 1.2 if trend > 0 else p * 0.2 - 50
                                         for p in pl["Net profit"]],
        "Cash from Investing Activity": [-50] * n,
        "Cash from Financing Activity": [-20] * n,
    }
    return pl, bs, cf


def main():
    tmp = Path(tempfile.mkdtemp())
    data = tmp / "screener"
    data.mkdir()
    write_sheet(data / "GOOD.xlsx", *company(+1))
    write_sheet(data / "BAD.xlsx", *company(-1))
    csv = tmp / "companies.csv"
    csv.write_text("company,screener_slug,group,pair_id,sector,default_date\n"
                   "BadCo,BAD,defaulter,1,X,2019-01-15\nGoodCo,GOOD,control,1,X,\n")

    # parser ignores the Quarters block and keeps first 'Total'
    df = parse_screener(data / "GOOD.xlsx")
    assert df.loc["2018-03-31", "sales"] == 1500, df.loc["2018-03-31", "sales"]

    # hand-check Z'' for GoodCo FY2018
    r = derive(df).loc[pd.Timestamp("2018-03-31")]
    ta = 50 + 1100 + 300 + 400
    wc = ta * 0.5 - 400
    ebit = r["pbt"] + r["interest"]
    expected = 6.56 * wc / ta + 3.26 * 1100 / ta + 6.72 * ebit / ta + 1.05 * 1150 / 700
    assert abs(altman_z2(r) - expected) < 1e-9

    res = run(csv, data)
    print(res[["company", "horizon", "fy_end", "z2", "icr", "debt_ebitda", "cfo_ebitda",
               "f_score", "m_score", "n_signals", "DISTRESS_FLAG"]].round(2).to_string(index=False))
    print(summarise(res).to_string(index=False))
    # default 2019-01-15 -> FY2018 report (Mar-18 + 6m = Sep-18) is known -> T-1 = FY2018
    assert str(res[(res.company == "BadCo") & (res.horizon == "T-1")].fy_end.iloc[0]) == "2018-03-31"
    assert res[(res.company == "BadCo") & (res.horizon == "T-1")].DISTRESS_FLAG.iloc[0]
    assert not res[res.company == "GoodCo"].DISTRESS_FLAG.any()
    print("\nALL TESTS PASSED")


if __name__ == "__main__":
    main()
