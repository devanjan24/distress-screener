# Distress & Red-Flag Screener — Indian listed companies

A first-pass credit screen that automates what an analyst does before deep work:
compute standard distress scores from the financials, and read the annual report
for red flags — each one cited to a page and verified word-for-word.
**It is a screening aid, not a credit decision.**

## What it does
| Step | Input | Output |
|---|---|---|
| 1. Financials | NSE symbol (live, Yahoo Finance) **or** Screener.in Excel export | Year-by-year tidy table (Rs crore) |
| 2. Scores | Financials | Altman Z″, Beneish M, Piotroski F, interest cover, Debt/EBITDA, CFO/EBITDA |
| 3. Rule | Scores | **Distress flag if ≥2 of 5 signals** (fixed before backtesting) + separate manipulation flag |
| 4. Red flags | Annual report PDF | Modified audit opinion, going concern, debt default/delay, restructuring/IBC, auditor resignation, pledges, contingent liabilities, related-party loans — with page + verbatim quote |

### The five signals
1. Z″ < 1.1 (Altman emerging-market distress zone)
2. Interest coverage (EBIT / interest) < 1.5
3. Debt / operating EBITDA > 5, or EBITDA ≤ 0
4. CFO negative or CFO / EBITDA < 0.5
5. Piotroski F ≤ 3 (only when ≥7 of 9 signals computable)

## Validation (backtest)
8 non-financial Indian defaulters (Jet Airways, Coffee Day, Future Retail, Cox & Kings,
ITNL, Reliance Communications, Videocon, Sintex), each paired with a same-sector peer
(IndiGo, Jubilant FoodWorks, DMart, Thomas Cook India, IRB, Bharti Airtel, Whirlpool, Vardhman).

- **No look-ahead:** a fiscal year is used only if its year-end is ≥6 months before the
  default date (annual reports are public by then). Scored at T-1 (last such report) and T-2.
- **Peers** are scored on the same fiscal years as their paired defaulter.
- **Rule fixed before results** — no tuning thresholds to fit the sample.

### Results (Screener.in data, Dec 2026)
| | Last report before default (T-1) | One report earlier (T-2) |
|---|---|---|
| Defaulters flagged | **5 / 7** | **6 / 7** |
| Peer false alarms | 1 / 6 | 0 / 5 |

- **7 / 7 defaulters flagged in at least one of the two reports before default**; 1 false alarm in 11 peer-years.
- Misses at T-1: **Coffee Day** (stress sat at promoter level, and funds were later found to have been diverted, so consolidated numbers looked stable)
  and **Cox & Kings** (later found to have inflated receivables) -- accounting fraud defeats ratio screens,
  which is why the annual-report red-flag layer exists.
- False alarm: **Thomas Cook India FY2018** -- one-off Rs 6,004 cr restructuring gain plus negative operating
  cash flow in the same year. Kept, not tuned away.
- **Beneish did not separate** defaulters from peers at T-1 (0/7 vs 2/6; DMart's FY2021 flag reflects COVID
  sales distortion). Reported as a finding, not hidden.
- **Recent case: Gensol Engineering** (live mode, Yahoo data): distress flag on FY2024, the last report before
  its March 2025 default; Beneish above threshold in FY2023 and FY2024.

**Data-coverage limits:** Screener exports the latest 10 years, so **Reliance Communications** (default 2017,
still listed) could not be tested, Videocon's peer (Whirlpool) has no matching years, and several peers lack the
prior year needed for F/M at T-2. 7 defaulter pairs remain; a paid data source would close these gaps.

## Controls on the AI step
retrieve → extract → **verify**. Keyword retrieval narrows a 300-page report to the few
relevant pages per category; an LLM (Google Gemini Flash by default, Claude optional;
otherwise a rule-based extractor with negation handling) proposes a flag with a quote; the quote must
appear on the cited page (compared on letters/digits to survive PDF line breaks) or the
flag is dropped. Every displayed flag is human-checkable in seconds.

## Known limitations (stated up front)
- **Small sample** (7 defaulter/peer pairs): a sanity check of a published method, not a statistical model.
  That is also why it uses fixed rules, not machine learning.
- **Peer selection bias:** peers are well-known survivors, which flatters separation.
  IRB (highly levered, no default) is included deliberately as a hard case.
- **Not for banks/NBFCs:** these scores assume an industrial balance sheet; lenders need
  GNPA, CRAR, ALM gaps.
- **Screener's condensed statements** force approximations (current assets ≈ Other Assets,
  retained earnings ≈ Reserves incl. securities premium) — listed in `scores.py`.
- **Yahoo Finance** (live mode) is free but unofficial; missing fields show n/a, never guessed.
  In production, swap `live_data.py` for Capitaline / Prowess / Bloomberg.
- Rule-based red-flag mode catches phrases, not meaning — LLM mode handles context.

## Run it
```
pip install -r requirements.txt
python tests/test_pipeline.py && python tests/test_day2.py   # self-checks
python backtest.py                                          # needs data/screener/<SLUG>.xlsx
streamlit run app.py                                        # dashboard
python redflags.py report.pdf rules                          # red flags from the command line (rules|gemini|claude)
```

### Optional AI mode (free)
Get a free Gemini API key at [Google AI Studio](https://aistudio.google.com/apikey) and give it to the app in **one** of two ways
(the key is never written in the code):
- environment variable: `export GEMINI_API_KEY=...` (Windows: `set GEMINI_API_KEY=...`)
- Streamlit secrets: a file `.streamlit/secrets.toml` containing `GEMINI_API_KEY = "..."` (on Streamlit Cloud, paste the same
  line into the app's Secrets box). `.gitignore` keeps this file out of Git.

Default model `gemini-3.8-flash`; change it with `REDFLAG_MODEL` (e.g. `gemini-3.5-flash-lite` if the free quota runs out).
Claude still works: set `ANTHROPIC_API_KEY` instead (default `claude-haiku-5-5`). If both keys are set, Gemini is used unless
`REDFLAG_PROVIDER=claude`. With no key the app runs in rule-based mode. The quote check applies whichever model is used.

## Files
`screener_parser.py` (Excel → table) · `live_data.py` (Yahoo → table) · `scores.py` (metrics + rule) ·
`backtest.py` (validation) · `redflags.py` (annual-report reader) · `app.py` (dashboard) · `tests/`
