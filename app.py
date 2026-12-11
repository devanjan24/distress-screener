"""Distress & Red-Flag Screener — Streamlit dashboard.   Run:  streamlit run app.py"""
from __future__ import annotations

import html
import math
import tempfile
import urllib.parse
from pathlib import Path

import altair as alt
import pandas as pd
import streamlit as st

from scores import Z_DISTRESS, Z_SAFE, M_THRESHOLD, derive, distress_signals, score_year
from screener_parser import parse_screener

ROOT = Path(__file__).parent


def sample_path(code: str) -> Path:
    """Example workbooks live in sample/ locally but at the repo root when deployed."""
    for p in (ROOT / "sample" / f"{code}.xlsx", ROOT / f"{code}.xlsx"):
        if p.exists():
            return p
    return ROOT / "sample" / f"{code}.xlsx"

SAMPLES = {"Jet Airways (defaulted Dec 2018)": "JETAIRWAYS",
           "IndiGo (backtest peer; leases on balance sheet since FY2020)": "INDIGO"}

INK, PAPER, RULE, MUTED = "#14213D", "#F4F6FB", "#DDE3EC", "#5B6779"
ACCENT = "#2E5BFF"
STATUS = {  # reserved for verdicts only, always with icon + word
    "flag": ("#B42318", "#FDECEA", "✕", "Distress flag"),
    "watch": ("#B54708", "#FEF3E2", "!", "Watch"),
    "clear": ("#067647", "#E8F5EE", "✓", "Clear"),
}

SIGNALS = [  # key, plain-English name, metric, how to show the value, threshold text
    ("S1_z2_distress", "Bankruptcy-risk score in the distress zone", "z2", "{:.2f}", "Altman Z″ below 1.1"),
    ("S2_icr_lt_1.5", "Interest barely covered by earnings", "icr", "{:.2f}×", "EBIT / interest below 1.5×"),
    ("S3_lev_gt_5_or_neg_ebitda", "Debt too high for earnings", "debt_ebitda", "{:.1f}×",
     "Debt / EBITDA above 5×, or EBITDA negative"),
    ("S4_weak_cash_conversion", "Profits not turning into cash", "cfo_ebitda", "{:.2f}",
     "Operating cash flow negative, or below half of EBITDA"),
    ("S5_f_le_3", "Weak overall financial strength", "f_score", "{:.0f} / 9", "Piotroski F-score 3 or lower"),
]
TABLE_ROWS = {
    "z2": "Altman Z″", "icr": "Interest cover (×)", "debt_ebitda": "Debt / EBITDA (×)",
    "cfo_ebitda": "Cash flow / EBITDA", "f_score": "Piotroski F (0–9)", "m_score": "Beneish M",
    "n_signals": "Warning signs (of 5)",
}

st.set_page_config(page_title="Distress & Red-Flag Screener", page_icon="📉", layout="wide")

st.markdown(f"""
<style>
@import url('https://fonts.googleapis.com/css2?family=Public+Sans:wght@400;500;600;700&family=Source+Serif+4:opsz,wght@8..60,500;8..60,600;8..60,700&display=swap');
html, body, [class*="css"], .stMarkdown, .stText, button, input, label {{ font-family: 'Public Sans', system-ui, sans-serif; }}
h1, h2, h3, .serif {{ font-family: 'Source Serif 4', Georgia, serif !important; color: {INK}; letter-spacing: -0.01em; }}
.block-container {{ padding-top: 1.6rem; max-width: 1180px; }}
.card {{ background: #FFFFFF; border: 1px solid {RULE}; border-radius: 14px; box-shadow: 0 1px 2px rgba(20,33,61,.04), 0 6px 20px rgba(20,33,61,.05); }}

/* ---------- sidebar */
section[data-testid="stSidebar"] {{ border-right: 1px solid {RULE}; }}
section[data-testid="stSidebar"] label, section[data-testid="stSidebar"] p {{ color: {INK}; }}
.brand {{ display: flex; align-items: center; gap: .7rem; padding: .2rem 0 1rem; margin-bottom: .6rem; border-bottom: 1px solid {RULE}; }}
.brand .logo {{ width: 2.3rem; height: 2.3rem; border-radius: 10px; display: grid; place-items: center; font-size: .9rem; font-weight: 700;
               background: linear-gradient(135deg, {INK}, {ACCENT}); color: #fff; }}
.brand b {{ display: block; font-family: 'Source Serif 4', Georgia, serif; font-size: 1.12rem; color: {INK}; line-height: 1.1; }}
.brand span {{ font-size: .78rem; color: {MUTED}; }}
.step {{ display: flex; align-items: center; gap: .55rem; margin: 1.1rem 0 .35rem; font-weight: 700; color: {INK};
        font-size: .95rem; letter-spacing: .01em; }}
.step i {{ font-style: normal; width: 1.5rem; height: 1.5rem; border-radius: 50%; background: {ACCENT}; color: #fff;
          display: inline-grid; place-items: center; font-size: .78rem; font-weight: 700; }}
.step em {{ font-style: normal; font-weight: 500; color: {MUTED}; font-size: .8rem; }}
.disclaimer {{ color: {MUTED}; font-size: .78rem; margin-top: 1.2rem; padding: .7rem .8rem; background: {PAPER};
              border-radius: 10px; line-height: 1.45; }}

/* ---------- hero */
.hero {{ position: relative; overflow: hidden; border-radius: 18px; padding: 1.8rem 2rem 1.6rem; margin-bottom: 1.2rem; color: #fff;
        background: radial-gradient(circle at 92% 10%, rgba(46,91,255,.55), transparent 45%),
                    linear-gradient(120deg, #0E1A33 0%, {INK} 55%, #1F3A7A 100%); }}
.hero h1 {{ color: #fff !important; font-size: 2.15rem; font-weight: 700; margin: 0; padding: 0; }}
.hero p {{ color: #C9D3E6; margin: .45rem 0 0; font-size: 1rem; max-width: 68ch; line-height: 1.5; }}
.hero .eyebrow {{ display: inline-block; font-size: .72rem; font-weight: 700; letter-spacing: .12em; text-transform: uppercase;
                 color: #9FB4FF; margin-bottom: .45rem; }}
.chips {{ display: flex; flex-wrap: wrap; gap: .5rem; margin-top: 1.1rem; }}
.chips span {{ background: rgba(255,255,255,.1); border: 1px solid rgba(255,255,255,.18); color: #E8EDF7; font-size: .82rem;
              padding: .3rem .75rem; border-radius: 999px; }}
.chips span b {{ color: #fff; }}

/* ---------- tabs */
.stTabs [data-baseweb="tab-list"] {{ gap: .4rem; border-bottom: 1px solid {RULE}; }}
.stTabs [data-baseweb="tab"] {{ padding: .55rem 1rem; border-radius: 10px 10px 0 0; font-weight: 600; color: {MUTED}; }}
.stTabs [aria-selected="true"] {{ color: {ACCENT}; background: #FFFFFF; }}

/* ---------- section headings */
.sec {{ display: flex; align-items: baseline; gap: .6rem; margin: 1.9rem 0 .6rem; }}
.sec b {{ font-size: 1.4rem; font-weight: 600; color: {INK}; }}
.sec span {{ color: {MUTED}; font-size: .88rem; }}

/* ---------- verdict */
.verdict {{ border-top: 5px solid var(--c); padding: 1.4rem 1.6rem 1.25rem; display: grid; grid-template-columns: 1fr auto; gap: 1.2rem; align-items: center; }}
.verdict .co {{ color: {MUTED}; font-size: .92rem; margin-bottom: .45rem; }}
.verdict .co b {{ color: {INK}; font-size: 1.05rem; }}
.verdict .line {{ font-family: 'Source Serif 4', Georgia, serif; font-size: 1.9rem; font-weight: 600; color: {INK}; line-height: 1.18; }}
.verdict .big {{ text-align: center; min-width: 8.5rem; padding: .9rem 1rem; border-radius: 14px; background: var(--bg); }}
.verdict .big b {{ display: block; font-family: 'Source Serif 4', Georgia, serif; font-size: 3rem; line-height: 1; color: var(--c); }}
.verdict .big span {{ font-size: .8rem; color: var(--c); font-weight: 600; }}
.badge {{ display: inline-flex; align-items: center; gap: .45rem; background: var(--bg); color: var(--c);
          font-weight: 700; font-size: .9rem; padding: .28rem .75rem; border-radius: 999px; margin-bottom: .6rem; }}
.badge i {{ font-style: normal; display: inline-grid; place-items: center; width: 1.25rem; height: 1.25rem;
            border-radius: 50%; background: var(--c); color: #fff; font-size: .75rem; }}
.meter {{ position: relative; display: grid; grid-template-columns: repeat(5, 1fr); gap: 5px; margin: 1.1rem 0 .35rem; max-width: 520px; }}
.meter span {{ height: 10px; background: #E6EAF1; border-radius: 999px; }}
.meter span.on {{ background: var(--c); }}
.meter .tick {{ position: absolute; left: calc(40% - 3px); top: -6px; width: 2px; height: 22px; background: {INK}; }}
.meter-legend {{ display: flex; justify-content: space-between; max-width: 520px; color: {MUTED}; font-size: .78rem; }}
.note {{ grid-column: 1 / -1; margin-top: .2rem; padding: .75rem .95rem; background: #FEF3E2; color: #7A2E0E; font-size: .92rem; border-radius: 10px; }}

/* ---------- signal cards */
.signs {{ display: grid; grid-template-columns: repeat(auto-fill, minmax(320px, 1fr)); gap: .75rem; }}
.sign {{ padding: 1rem 1.1rem; display: grid; grid-template-columns: auto 1fr auto; gap: .8rem; align-items: start; border-left: 4px solid #12B76A; }}
.sign.hit {{ border-left-color: #D92D20; background: #FFFBFA; }}
.sign .ic {{ width: 1.8rem; height: 1.8rem; border-radius: 50%; display: grid; place-items: center; font-weight: 700; font-size: .85rem;
            background: #E8F5EE; color: #067647; }}
.sign.hit .ic {{ background: #FDECEA; color: #B42318; }}
.sign .nm {{ font-weight: 600; color: {INK}; line-height: 1.3; }}
.sign .th {{ color: {MUTED}; font-size: .82rem; margin-top: .25rem; }}
.sign .val {{ text-align: right; font-variant-numeric: tabular-nums; font-size: 1.15rem; font-weight: 700; white-space: nowrap; color: {INK}; }}
.sign.hit .val {{ color: #B42318; }}

/* ---------- red flags */
.flag {{ padding: 1rem 1.2rem; margin-bottom: .75rem; border-left: 4px solid var(--c, {RULE}); }}
.flag .hd {{ display: flex; justify-content: space-between; align-items: center; gap: 1rem; font-weight: 600; color: {INK}; }}
.flag .pill {{ display: inline-block; font-size: .72rem; font-weight: 700; text-transform: uppercase; letter-spacing: .06em;
              padding: .18rem .55rem; border-radius: 999px; margin-right: .5rem; background: var(--bg); color: var(--c); }}
.flag .pg {{ color: {MUTED}; font-weight: 600; font-size: .82rem; white-space: nowrap; background: {PAPER}; padding: .2rem .6rem; border-radius: 999px; }}
.flag blockquote {{ margin: .7rem 0 .4rem; padding: .2rem 0 .2rem .9rem; border-left: 3px solid {RULE};
                    font-family: 'Source Serif 4', Georgia, serif; font-size: 1.02rem; color: #2A3550; }}
.flag .why {{ color: {MUTED}; font-size: .88rem; }}

/* ---------- empty state / onboarding */
.welcome {{ padding: 1.6rem 1.8rem; }}
.welcome h3 {{ margin: 0 0 .3rem !important; }}
.welcome > p {{ color: {MUTED}; margin: 0 0 1.2rem; }}
.how {{ display: grid; grid-template-columns: repeat(3, 1fr); gap: .9rem; }}
.how div {{ background: {PAPER}; border-radius: 12px; padding: 1rem 1.1rem; }}
.how i {{ font-style: normal; display: inline-grid; place-items: center; width: 1.7rem; height: 1.7rem; border-radius: 8px;
         background: {INK}; color: #fff; font-weight: 700; font-size: .85rem; margin-bottom: .5rem; }}
.how b {{ display: block; color: {INK}; margin-bottom: .2rem; }}
.how span {{ color: {MUTED}; font-size: .88rem; line-height: 1.45; }}
.empty {{ border: 1.5px dashed #C5CEDC; border-radius: 14px; padding: 1.3rem 1.5rem; background: #FFFFFF; color: {MUTED}; }}

/* ---------- backtest KPIs */
.kpis {{ display: grid; grid-template-columns: repeat(3, 1fr); gap: .9rem; margin: .8rem 0 1.2rem; }}
.kpis div {{ padding: 1.1rem 1.3rem; border-top: 4px solid var(--c, {ACCENT}); }}
.kpis b {{ display: block; font-family: 'Source Serif 4', Georgia, serif; font-size: 2.3rem; color: var(--c, {INK}); font-weight: 700; line-height: 1.1; }}
.kpis span {{ color: {MUTED}; font-size: .88rem; }}
[data-testid="stDataFrame"] {{ border-radius: 12px; overflow: hidden; border: 1px solid {RULE}; }}
@media (max-width: 720px) {{ .verdict {{ grid-template-columns: 1fr; }} .verdict .line {{ font-size: 1.5rem; }}
  .kpis, .how {{ grid-template-columns: 1fr; }} .hero h1 {{ font-size: 1.6rem; }} }}
</style>
""", unsafe_allow_html=True)


# ---------------------------------------------------------------- data helpers
@st.cache_data(show_spinner="Fetching financials from Yahoo Finance…")
def load_live(symbol: str) -> pd.DataFrame:
    from live_data import fetch_live
    return fetch_live(symbol)


@st.cache_data(show_spinner="Loading NSE's list of listed companies…")
def company_list():
    from live_data import load_company_list
    return load_company_list(ROOT / "data" / "nse_companies.csv")


@st.cache_data(show_spinner="Reading the annual report (large reports take up to a minute)…")
def read_report(path: str) -> dict:
    from redflags import analyse_report
    return analyse_report(path)


@st.cache_data(show_spinner="Finding the company…", ttl=3600)
def find_company(query: str) -> list[dict]:
    from live_data import search_companies
    return search_companies(query)


def scorecard(df: pd.DataFrame) -> pd.DataFrame:
    d = derive(df)
    rows = []
    for fy in (d.index[1:] if len(d) > 1 else d.index):
        m = score_year(d, fy)
        rows.append({**m, **distress_signals(m)})
    return pd.DataFrame(rows).set_index("fy_end")


def fmt(v, pattern="{:.2f}"):
    try:
        return "n/a" if v is None or (isinstance(v, float) and math.isnan(v)) else pattern.format(v)
    except (TypeError, ValueError):
        return "n/a"


def ratio_text(row, metric, pat):
    """Debt/EBITDA and CFO/EBITDA are meaningless when EBITDA is zero or negative."""
    e = row.get("ebitda_op")
    if metric in ("debt_ebitda", "cfo_ebitda") and e is not None and not pd.isna(e) and e <= 0:
        return "neg. EBITDA"
    v = row.get(metric)
    if metric == "debt_ebitda" and v is not None and not pd.isna(v) and v > 100:
        return ">100×"
    return fmt(v, pat)


def status_of(n: int) -> str:
    return "flag" if n >= 2 else ("watch" if n == 1 else "clear")


# ---------------------------------------------------------------- render blocks
def render_verdict(name: str, fy, row: pd.Series):
    n = int(row["n_signals"])
    key = status_of(n)
    c, bg, icon, word = STATUS[key]
    headline = {"flag": f"{n} of 5 warning signs — screen this company closely",
                "watch": "1 of 5 warning signs — below the 2-sign threshold",
                "clear": "No warning signs in the latest year"}[key]
    segs = "".join(f'<span class="{"on" if i < n else ""}"></span>' for i in range(5))
    manip = ""
    if row.get("MANIPULATION_FLAG"):
        manip = (f'<div class="note">Earnings-quality check: Beneish M-score is {row["m_score"]:.2f}, above the '
                 f'{M_THRESHOLD} cut-off. Read the auditor\'s report and receivables notes before relying on the numbers.</div>')
    st.markdown(f"""
<div class="card verdict" style="--c:{c};--bg:{bg}">
 <div>
  <div class="co"><b>{html.escape(name)}</b> &nbsp;·&nbsp; financial year ending {pd.Timestamp(fy):%d %b %Y}</div>
  <div class="badge"><i aria-hidden="true">{icon}</i>{word}</div>
  <div class="line">{headline}</div>
  <div class="meter" role="img" aria-label="{n} of 5 warning signs; flag threshold is 2">{segs}<div class="tick"></div></div>
  <div class="meter-legend"><span>0</span><span>Flag at 2 or more</span><span>5</span></div>
 </div>
 <div class="big"><b>{n}/5</b><span>warning signs</span></div>
 {manip}
</div>""", unsafe_allow_html=True)


def render_signs(row: pd.Series):
    trs = []
    for key, name, metric, pat, thr in SIGNALS:
        hit = bool(row[key])
        trs.append(f"""<div class="card sign {'hit' if hit else ''}">
  <div class="ic" aria-label="{'triggered' if hit else 'not triggered'}">{'✕' if hit else '✓'}</div>
  <div><div class="nm">{name}</div><div class="th">Triggers when: {thr}</div></div>
  <div class="val">{ratio_text(row, metric, pat)}</div></div>""")
    st.markdown(f'<div class="signs">{"".join(trs)}</div>', unsafe_allow_html=True)


def render_trend(sc: pd.DataFrame):
    data = sc[["z2"]].reset_index().rename(columns={"fy_end": "Year", "z2": "Altman Z″"})
    data["Year"] = pd.to_datetime(data["Year"])
    data = data.dropna()
    if data.empty:
        return
    lo = min(data["Altman Z″"].min(), 0) - 0.5
    hi = max(data["Altman Z″"].max(), Z_SAFE) + 0.5
    base = alt.Chart(data).encode(
        x=alt.X("Year:T", title=None, axis=alt.Axis(format="%Y", grid=False, tickCount="year",
                                                    labelColor=MUTED, domainColor=RULE, tickColor=RULE)),
        y=alt.Y("Altman Z″:Q", title=None, scale=alt.Scale(domain=[lo, hi]),
                axis=alt.Axis(gridColor="#E6E9EE", labelColor=MUTED, domain=False, tickCount=5)))
    last = data["Year"].max()
    zones = alt.Chart(pd.DataFrame({"y": [Z_DISTRESS, Z_SAFE], "Year": [last, last],
                                    "label": ["distress below 1.1", "safe above 2.6"]}))
    rules = zones.mark_rule(color="#9AA4B2", strokeDash=[4, 4], strokeWidth=1).encode(y="y:Q")
    labels = zones.mark_text(align="left", dx=10, dy=0, baseline="middle", color=MUTED, fontSize=11).encode(
        y="y:Q", x="Year:T", text="label:N")
    line = base.mark_line(color=ACCENT, strokeWidth=2.5)
    pts = base.mark_point(filled=True, size=80, color=ACCENT, stroke="#FFFFFF", strokeWidth=2).encode(
        tooltip=[alt.Tooltip("Year:T", format="FY %Y"), alt.Tooltip("Altman Z″:Q", format=".2f")])
    band = alt.Chart(pd.DataFrame({"y0": [lo], "y1": [Z_DISTRESS]})).mark_rect(color="#FDECEA", opacity=.6).encode(
        y="y0:Q", y2="y1:Q")
    chart = (band + rules + labels + line + pts).properties(height=260, padding={"right": 110}).configure_view(
        strokeWidth=0).configure(background="#FFFFFF")
    st.altair_chart(chart, width="stretch")


def render_table(sc: pd.DataFrame):
    pats = {"z2": "{:.2f}", "icr": "{:.2f}", "debt_ebitda": "{:.1f}", "cfo_ebitda": "{:.2f}",
            "f_score": "{:.0f}", "m_score": "{:.2f}", "n_signals": "{:.0f}"}
    t = pd.DataFrame({TABLE_ROWS[m]: [ratio_text(r, m, pats[m]) for _, r in sc.iterrows()] for m in TABLE_ROWS},
                     index=[f"FY {pd.Timestamp(c):%Y}" for c in sc.index]).T
    st.dataframe(t, width="stretch")


def render_flags(rep: dict):
    st.caption(f"Source: {rep.get('source', 'annual report')} · read {rep['pages']} pages · mode: {('AI (' + {'gemini': 'Gemini', 'claude': 'Claude'}.get(rep.get('provider'), 'LLM') + ')') if rep['mode'] == 'llm' else 'rule-based'} · "
               f"{rep['dropped_unverified']} item(s) dropped because the quote could not be found on the cited page")
    if not rep["flags"]:
        st.markdown('<div class="card flag" style="--c:#12B76A">✓ &nbsp;No red flags found in the pages most likely to contain them.</div>',
                    unsafe_allow_html=True)
        return
    order = {"high": 0, "medium": 1, "review": 2, "low": 3}
    for f in sorted(rep["flags"], key=lambda f: order.get(f["severity"], 9)):
        c, bg = ("#B42318", "#FDECEA") if f["severity"] == "high" else ("#B54708", "#FEF3E2")
        word = "High" if f["severity"] == "high" else "Review"
        st.markdown(f"""<div class="card flag" style="--c:{c};--bg:{bg}"><div class="hd"><span><span class="pill">{word}</span>{html.escape(f['label'])}</span>
<span class="pg">Page {f['page']}</span></div><blockquote>{html.escape(f['quote'])}</blockquote>
<div class="why">{html.escape(f['why'])}</div></div>""", unsafe_allow_html=True)


# ---------------------------------------------------------------- sidebar (inputs)
with st.sidebar:
    st.markdown('<div class="brand"><div class="logo">DS</div><div><b>Distress Screener</b>'
                '<span>Indian listed companies</span></div></div>'
                '<div class="step"><i>1</i>Pick the financials</div>', unsafe_allow_html=True)
    source = st.radio("Where should the financials come from?",
                      ["Company name (fetched live)", "Screener.in Excel export", "Example company"],
                      help="Live mode uses Yahoo Finance (about 4 years). Screener exports give about 10 years "
                           "and include delisted companies.")
    if source.startswith("Company"):
        listed = company_list()
        if listed is not None:  # one dropdown: type part of the name, pick the exact company
            labels = (listed["name"] + " (" + listed["symbol"] + ")").tolist()
            pick = st.selectbox("Company", labels, index=None, placeholder="Type a name, e.g. Mahindra",
                                help=f"{len(labels):,} companies listed on NSE. Start typing to filter.")
            symbol = listed["symbol"].iloc[labels.index(pick)] if pick else ""
            picked_name = listed["name"].iloc[labels.index(pick)] if pick else ""
        else:  # list unavailable: search box + matches in a dropdown
            query = st.text_input("Search for a company", placeholder="e.g. Mahindra, then press Enter").strip()
            found = find_company(query) if query else []
            pick = st.selectbox("Select the company", [f'{m["name"]} ({m["symbol"]})' for m in found],
                                index=0 if found else None,
                                placeholder="Matches appear here" if not query else "No match: try a shorter name")
            chosen = found[[f'{m["name"]} ({m["symbol"]})' for m in found].index(pick)] if pick else None
            symbol = chosen["symbol"] if chosen else ""
            picked_name = chosen["name"] if chosen else ""
    elif source.startswith("Screener"):
        upload = st.file_uploader("Screener.in export (.xlsx)", type=["xlsx"])
    else:
        example = st.selectbox("Example", list(SAMPLES))
    st.markdown('<div class="step"><i>2</i>Annual report <em>(optional)</em></div>', unsafe_allow_html=True)
    pdf = None
    ar_mode = st.radio("Red flags from the auditor's report and notes", ["Upload a PDF", "Skip"],
                       help="Each red flag is quoted and cited to a page of the report.")
    if ar_mode == "Upload a PDF":
        if source.startswith("Company") and symbol:
            st.link_button(f"Open {symbol}'s filings on NSE", width="stretch",
                           url=f"https://www.nseindia.com/get-quotes/equity?symbol={urllib.parse.quote(symbol)}")
            st.caption("NSE doesn't allow automated downloads. Open the company page, go to "
                       "Corporate Filings, then Annual Reports, download the latest one, and drop it here.")
        pdf = st.file_uploader("Annual report PDF", type=["pdf"])
    st.markdown('<div class="step"><i>3</i>Run it</div>', unsafe_allow_html=True)
    run = st.button("Run screen", type="primary", width="stretch", icon=":material/play_arrow:")
    st.markdown('<div class="disclaimer">A screening aid for analysts, not a credit decision. '
                'Not suitable for banks or NBFCs.</div>', unsafe_allow_html=True)

# shareable demo link: ?example=JETAIRWAYS opens straight on a result
_ex = st.query_params.get("example")
if _ex and "result" not in st.session_state and sample_path(_ex).exists():
    _label = next((k for k, v in SAMPLES.items() if v == _ex), _ex)
    st.session_state["result"] = (_label.split(" (")[0], parse_screener(sample_path(_ex)))

if run:
    try:
        if source.startswith("Company"):
            if not symbol:
                raise ValueError("Select a company from the dropdown first.")
            st.session_state["result"] = (picked_name, load_live(symbol))
        elif source.startswith("Screener"):
            if upload is None:
                raise ValueError("Upload a Screener.in Excel export first.")
            with tempfile.NamedTemporaryFile(suffix=".xlsx", delete=False) as f:
                f.write(upload.getvalue())
            st.session_state["result"] = (Path(upload.name).stem, parse_screener(f.name))
        else:
            st.session_state["result"] = (example.split(" (")[0],
                                          parse_screener(sample_path(SAMPLES[example])))
        st.session_state["error"] = None
    except ValueError as e:  # missing input: say exactly what to do
        st.session_state["error"] = str(e)
    except Exception as e:  # data source failed: say what happened and the way round it
        st.session_state["error"] = (f"Couldn't load the financials ({e}). Live data can be missing for "
                                     "suspended or delisted companies; try a Screener.in export instead.")
    st.session_state["flags"] = None
    try:
        if pdf is not None:
            with tempfile.NamedTemporaryFile(suffix=".pdf", delete=False) as f:
                f.write(pdf.getvalue())
            st.session_state["flags"] = {**read_report(f.name), "source": f"uploaded file {pdf.name}"}
    except Exception as e:
        st.session_state["error"] = (f"Couldn't read the annual report ({e}). Check that the file is the "
                                     "full annual report PDF, not a scanned image or a zip.")

# ---------------------------------------------------------------- main (outputs)
def section(title: str, sub: str = ""):
    st.markdown(f'<div class="sec"><b class="serif">{title}</b><span>{sub}</span></div>', unsafe_allow_html=True)


_summ = ROOT / "backtest_summary.csv"
_hit = pd.read_csv(_summ).set_index("horizon").loc["T-1", "defaulters_flagged"] if _summ.exists() else None
_chips = ("<span>5 warning signs from the financials</span><span>Red flags cited to a page</span>"
          + (f"<span>Backtest: <b>{_hit}</b> defaulters flagged a year early</span>" if _hit else ""))
st.markdown(f"""<div class="hero"><div class="eyebrow">Credit screening · India</div>
<h1>Distress &amp; Red-Flag Screener</h1>
<p>A first-pass credit check on Indian listed companies: five warning signs from the financials, plus red flags
from the annual report, each quoted and cited to a page.</p><div class="chips">{_chips}</div></div>""",
            unsafe_allow_html=True)

tab_screen, tab_backtest, tab_method = st.tabs([":material/search: Screen", ":material/fact_check: Does it work?",
                                                ":material/menu_book: Method"])

with tab_screen:
    if st.session_state.get("error"):
        st.error(st.session_state["error"], icon=":material/error:")
    result = st.session_state.get("result")
    if not result:
        st.markdown("""<div class="card welcome"><h3>Screen a company in three steps</h3>
<p>Use the sidebar on the left, or try a famous default in one click below.</p>
<div class="how">
<div><i>1</i><b>Pick the financials</b><span>Type any NSE company, upload a Screener.in export, or use an example.</span></div>
<div><i>2</i><b>Add the annual report</b><span>Optional. Red flags from the auditor's report, each quoted with its page.</span></div>
<div><i>3</i><b>Run screen</b><span>See how many of the 5 warning signs fire, the Z-score trend and every ratio by year.</span></div>
</div></div>""", unsafe_allow_html=True)
        st.write("")
        c1, c2, _ = st.columns([1, 1, 1.4])
        for col, (label, code) in zip((c1, c2), SAMPLES.items()):
            short = label.split(" (")[0]
            if col.button(f"Try {short}", key=f"try_{code}", width="stretch",
                          icon=":material/trending_down:" if code == "JETAIRWAYS" else ":material/trending_up:",
                          type="primary" if code == "JETAIRWAYS" else "secondary"):
                st.session_state["result"] = (short, parse_screener(sample_path(code)))
                st.session_state["error"], st.session_state["flags"] = None, None
                st.rerun()
    else:
        name, df = result
        sc = scorecard(df)
        latest = sc.iloc[-1]
        render_verdict(name, sc.index[-1], latest)
        section("Warning signs", "latest year · green is fine, red has fired")
        render_signs(latest)
        section("Bankruptcy-risk score over time", "Altman Z″ for emerging markets · lower is riskier · hover for values")
        render_trend(sc)
        section("Every score, by year")
        render_table(sc)
        section("Red flags from the annual report", "auditor's report and notes")
        if st.session_state.get("flags"):
            render_flags(st.session_state["flags"])
        else:
            st.markdown("""<div class="empty"><b>No annual report added yet.</b> In the sidebar, choose <b>Upload a PDF</b>
under Annual report, add the company's annual report, then press <b>Run screen</b>.
The tool checks the auditor's report and notes for a qualified opinion, going-concern doubt, loan defaults,
restructuring, auditor resignation, pledged shares, contingent liabilities and related-party loans.</div>""",
                        unsafe_allow_html=True)

with tab_backtest:
    summ, res = ROOT / "backtest_summary.csv", ROOT / "backtest_results.csv"
    if summ.exists():
        s = pd.read_csv(summ).set_index("horizon")
        st.markdown(f"""<div class="kpis">
<div class="card" style="--c:#067647"><b>{s.loc['T-1', 'defaulters_flagged']}</b><span>defaulters flagged from the last annual report before default</span></div>
<div class="card" style="--c:#067647"><b>{s.loc['T-2', 'defaulters_flagged']}</b><span>flagged one report earlier</span></div>
<div class="card" style="--c:#B54708"><b>{s.loc['T-1', 'controls_false_alarm']}</b><span>healthy peers wrongly flagged (last report)</span></div>
</div>""", unsafe_allow_html=True)
        st.markdown("The rule (flag at 2 or more of 5 signs) was fixed **before** running this test. Each defaulter "
                    "is scored only on annual reports that were public at least 6 months before its default; each "
                    "peer is scored on the same years.")
        r = pd.read_csv(res)
        r = r[["company", "group", "horizon", "fy_end", "n_signals", "DISTRESS_FLAG", "z2", "icr",
               "debt_ebitda", "cfo_ebitda", "f_score", "m_score"]].rename(columns={
            "company": "Company", "group": "Group", "horizon": "Report", "fy_end": "Year end",
            "n_signals": "Signs", "DISTRESS_FLAG": "Flagged", "z2": "Z″", "icr": "Int. cover",
            "debt_ebitda": "Debt/EBITDA", "cfo_ebitda": "CFO/EBITDA", "f_score": "F", "m_score": "M"})
        r["Group"] = r["Group"].map({"defaulter": "Defaulted", "control": "Healthy peer"})
        st.dataframe(r.round(2), hide_index=True, width="stretch")
    else:
        st.info("Run `python backtest.py` to generate the results.")

with tab_method:
    st.markdown((ROOT / "README.md").read_text(encoding="utf-8") if (ROOT / "README.md").exists()
                else "See README.md")
