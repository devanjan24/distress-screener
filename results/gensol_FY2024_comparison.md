# Gensol Engineering FY2024 annual report: rule mode vs AI mode (Gemini)

Run on 11 Dec 2026, `python redflags.py "Gensol Annual report 2024.pdf" rules|gemini`, 292 pages.
Both modes read the same retrieved pages. Both pass through the same quote check.

| | Rule mode | AI mode (gemini-3.8-flash) |
|---|---|---|
| Flags shown | 3 | 1 |
| Real issues among them | 0 | 1 |
| Dropped by quote check | 0 | 0 |
| Run time | ~5 s | ~3 min |

**Rule mode** matched phrases, but all three hits were standard wording:
- p184 going concern: the auditor's standard paragraph on responsibilities ("conditions that may cast significant doubt...").
- p202 contingent liabilities: an accounting-policy note.
- p169 related party: a fair-value table.

**AI mode** dismissed all three and raised one flag, which the quote check confirmed on page 219:
> "Loans to related parties (refer note no. 48) 108.68 25.95 0.23"

This means unsecured current loans to related parties (consolidated, Rs crore) went from 0.23 (1 Apr 2022)
to 25.95 (Mar 2023) to 108.68 (Mar 2024), more than 4x in a year.

**Why this matters:** in its April 2025 interim order, SEBI alleged that Gensol's promoters diverted loan funds to related entities.
The FY2024 report already showed money moving toward related parties. The ratio screen flagged distress on FY2024 too.

**Limits:** one company, one run. LLM output can vary between runs (temperature 0 reduces this). It is a screening aid:
a human reads note 48 next.
