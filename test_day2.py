"""Day-2 tests: live-mode mapping (mocked Yahoo frames), red-flag reader on a
synthetic annual report, the quote-verification control, and the dashboard."""
import sys
import tempfile
from pathlib import Path

import numpy as np
import pandas as pd
from reportlab.lib.pagesizes import A4
from reportlab.pdfgen import canvas

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from live_data import frames_to_fields  # noqa: E402
from redflags import Flag, analyse_report, read_pages, verify  # noqa: E402
from scores import derive, distress_signals, score_year  # noqa: E402


def mock_yahoo():
    cols = pd.to_datetime(["2025-03-31", "2024-03-31", "2023-03-31", "2022-03-31"])
    r = lambda *v: [x * 1e7 for x in v]  # crore -> rupees, Yahoo order is newest first
    inc = pd.DataFrame({
        "Total Revenue": r(1000, 900, 800, 700), "Gross Profit": r(400, 350, 300, 260),
        "Selling General And Administration": r(100, 95, 90, 85), "EBIT": r(200, 170, 140, 120),
        "Normalized EBITDA": r(240, 205, 172, 150), "Interest Expense": r(-20, -22, -25, -25),
        "Reconciled Depreciation": r(40, 35, 32, 30), "Net Income": r(130, 110, 85, 70),
        "Pretax Income": r(180, 148, 115, 95)}, index=cols).T
    bs = pd.DataFrame({
        "Total Assets": r(2000, 1850, 1700, 1600), "Current Assets": r(900, 820, 760, 700),
        "Current Liabilities": r(500, 480, 470, 450),
        "Total Liabilities Net Minority Interest": r(800, 780, 760, 750),
        "Stockholders Equity": r(1200, 1070, 940, 850), "Retained Earnings": r(1000, 870, 760, 680),
        "Total Debt": r(200, 220, 250, 260), "Net PPE": r(700, 680, 650, 640),
        "Accounts Receivable": r(150, 140, 130, 120), "Ordinary Shares Number": [1e8] * 4},
        index=cols).T
    cf = pd.DataFrame({"Operating Cash Flow": r(190, 160, 120, 110)}, index=cols).T
    return inc, bs, cf


def test_live_mapping():
    df = frames_to_fields(*mock_yahoo())
    assert list(df.index.year) == [2022, 2023, 2024, 2025]
    assert df.loc["2025-03-31", "sales"] == 1000 and df.loc["2025-03-31", "interest"] == 20
    d = derive(df)
    # derive must NOT overwrite supplied current assets with the Screener approximation
    assert d.loc["2025-03-31", "current_assets"] == 900
    m = score_year(d, pd.Timestamp("2025-03-31"))
    s = distress_signals(m)
    assert not s["DISTRESS_FLAG"] and m["f_score"] >= 7, (m, s)
    print("live mapping OK  z2=%.2f icr=%.1f F=%d M=%.2f" % (m["z2"], m["icr"], m["f_score"], m["m_score"]))


def make_pdf(path):
    pages = [
        "Chairman's message. We had a challenging year with revenue growth of 4%.",
        "Independent Auditor's Report. Basis for Qualified Opinion. We draw attention to Note 42 "
        "regarding loans of Rs 310 crore given to a promoter group entity, recoverability of which "
        "we are unable to verify. Material uncertainty related to going concern exists.",
        "Annexure to auditor's report (CARO). The Company has defaulted in repayment of dues to banks "
        "amounting to Rs 125 crore, overdue for 45 days.",
        "Corporate governance. The Company has not defaulted in repayment of deposits. "
        "There is no qualification in the secretarial audit report.",
        "Note 38: Contingent liabilities not provided for: income tax demands Rs 40 crore.",
    ]
    c = canvas.Canvas(str(path), pagesize=A4)
    for text in pages:
        t = c.beginText(40, 800)
        for i in range(0, len(text), 90):
            t.textLine(text[i:i + 90])
        c.drawText(t)
        c.showPage()
    c.save()


def test_redflags():
    tmp = Path(tempfile.mkdtemp()) / "ar.pdf"
    make_pdf(tmp)
    rep = analyse_report(tmp, use_llm=False)
    cats = {f["category"]: f for f in rep["flags"]}
    assert "audit_opinion" in cats and cats["audit_opinion"]["page"] == 2, rep
    assert "going_concern" in cats
    assert "debt_default" in cats and cats["debt_default"]["page"] == 3, cats.get("debt_default")
    # the negated governance sentence on page 4 must not be flagged as a default
    assert all(f["page"] != 4 for f in rep["flags"]), rep["flags"]
    assert "contingent" in cats and cats["contingent"]["severity"] == "review"
    print("red flags OK:", [(f["category"], f["page"]) for f in rep["flags"]])

    # verification control: a hallucinated quote / wrong page is dropped
    pages = read_pages(tmp)
    fake = [Flag("x", "x", "high", 3, "The company has defaulted in repayment of dues to banks", "", "llm"),
            Flag("y", "y", "high", 3, "Promoters pledged 90% of their shares", "", "llm"),
            Flag("z", "z", "high", 2, "The company has defaulted in repayment of dues to banks", "", "llm")]
    ok, dropped = verify(fake, pages)
    assert [f.category for f in ok] == ["x"] and len(dropped) == 2
    print("verification control OK: 1 kept, 2 dropped")


def test_llm_path():
    """AI mode end to end without a network call: the model is faked. One answer quotes
    page 3 correctly, one invents a quote. Only the real one may survive verification."""
    import redflags
    tmp = Path(tempfile.mkdtemp()) / "ar.pdf"
    make_pdf(tmp)

    def fake_ask(provider, model, prompt):
        assert provider == "gemini" and model.startswith("gemini"), (provider, model)
        if "Default / delay on debt" in prompt:
            return '{"found": true, "severity": "high", "page": 3, "why": "CARO default", ' \
                   '"quote": "The Company has defaulted in repayment of dues to banks amounting to Rs 125 crore"}'
        if "Contingent liabilities" in prompt:
            return '{"found": true, "severity": "high", "page": 5, "quote": "Contingent liabilities of Rs 4,000 crore exceed net worth", "why": "x"}'
        return '{"found": false}'

    real_ask, redflags._ask = redflags._ask, fake_ask
    try:
        rep = redflags.analyse_report(tmp, use_llm=True, provider="gemini")
    finally:
        redflags._ask = real_ask
    assert rep["mode"] == "llm" and rep["provider"] == "gemini", rep
    assert [(f["category"], f["page"]) for f in rep["flags"]] == [("debt_default", 3)], rep["flags"]
    assert rep["dropped_unverified"] == 1, rep
    print("AI path (faked Gemini) OK: 1 verified flag kept, 1 invented quote dropped")


def test_app():
    from streamlit.testing.v1 import AppTest
    at = AppTest.from_file(str(ROOT / "app.py"), default_timeout=60).run()
    assert not at.exception, at.exception
    print("dashboard loads OK")


if __name__ == "__main__":
    test_live_mapping()
    test_redflags()
    test_llm_path()
    test_app()
    print("\nALL DAY-2 TESTS PASSED")
