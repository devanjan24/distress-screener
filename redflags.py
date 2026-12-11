"""Annual-report red-flag reader.

Pipeline (retrieve -> extract -> verify):
  1. Extract text page by page (pypdf), keeping page numbers.
  2. Retrieve: score every page against each flag category's trigger phrases and
     keep the top pages per category (keyword retrieval -- a 300-page report is
     too long and too repetitive to send whole to a model).
  3. Extract: with an API key set, an LLM reads only those pages and returns
     JSON {found, severity, quote, page, why}. Default provider is Google Gemini
     Flash (free tier, key in GEMINI_API_KEY); Claude is kept as an option
     (ANTHROPIC_API_KEY). Without any key, a rule-based extractor returns the
     matching sentence.
  4. Verify (the control): the quote must appear word-for-word on the cited page
     after whitespace normalisation. Unverifiable output is dropped, so every flag
     shown can be checked by a human in seconds.
"""
from __future__ import annotations

import json
import os
import re
from dataclasses import asdict, dataclass

from pypdf import PdfReader

CATEGORIES = {
    "audit_opinion": {
        "label": "Modified audit opinion",
        "severity": "high",
        "patterns": [r"qualified opinion", r"adverse opinion", r"disclaimer of opinion",
                     r"basis for qualified", r"emphasis of matter"],
    },
    "going_concern": {
        "label": "Going-concern doubt",
        "severity": "high",
        "patterns": [r"material uncertainty related to going concern",
                     r"significant doubt.{0,40}going concern",
                     r"ability to continue as a going concern"],
    },
    "debt_default": {
        "label": "Default / delay on debt (CARO)",
        "severity": "high",
        "patterns": [r"defaulted in (the )?repayment", r"default in (the )?repayment",
                     r"delay(s|ed)? in (the )?repayment", r"overdue.{0,40}(principal|interest)"],
    },
    "restructuring": {
        "label": "Debt restructuring / insolvency",
        "severity": "high",
        "patterns": [r"one[- ]time restructuring", r"restructuring of (its )?(debt|loans)",
                     r"insolvency and bankruptcy code", r"\bNCLT\b", r"strategic debt restructuring"],
    },
    "auditor_change": {
        "label": "Auditor resignation",
        "severity": "high",
        "patterns": [r"resign(ed|ation).{0,60}(statutory )?auditor", r"auditor.{0,60}resign"],
    },
    "pledge": {
        "label": "Promoter share pledge",
        "severity": "review",
        "patterns": [r"shares? pledged", r"pledge(d)? .{0,40}promoter", r"encumbered"],
    },
    "contingent": {
        "label": "Contingent liabilities (check size vs net worth)",
        "severity": "review",
        "patterns": [r"contingent liabilit(y|ies)"],
    },
    "related_party": {
        "label": "Related-party transactions (check loans/guarantees to promoter entities)",
        "severity": "review",
        "patterns": [r"loans? (given )?to related part", r"guarantees? (given )?(on behalf of|to) related"],
    },
}
NEGATIONS = re.compile(
    r"\b(no|not|nil|none|neither|unmodified|has not|have not|did not)\b[^.]{0,60}"
    r"(qualif|default|delay|resign|pledge|uncertaint)", re.I)
TOP_PAGES = 3


@dataclass
class Flag:
    category: str
    label: str
    severity: str
    page: int
    quote: str
    why: str
    method: str


def _norm(s: str) -> str:
    """Letters and digits only, lowercased: PDF extraction splits words across lines
    ('ban\\nks') and mangles hyphens/quotes, so compare on content characters."""
    return re.sub(r"[^a-z0-9]", "", s.lower())


def read_pages(pdf_path) -> list[str]:
    return [(p.extract_text() or "") for p in PdfReader(pdf_path).pages]


def retrieve(pages: list[str]) -> dict[str, list[int]]:
    hits = {}
    for key, cat in CATEGORIES.items():
        scored = []
        for i, text in enumerate(pages):
            n = sum(len(re.findall(p, text, re.I)) for p in cat["patterns"])
            if n:
                scored.append((n, i))
        hits[key] = [i for _, i in sorted(scored, reverse=True)[:TOP_PAGES]]
    return hits


def _sentences(text: str) -> list[str]:
    return [s.strip() for s in re.split(r"(?<=[.;])\s+", re.sub(r"\s+", " ", text)) if s.strip()]


def extract_rules(pages, hits) -> list[Flag]:
    flags = []
    for key, idxs in hits.items():
        cat = CATEGORIES[key]
        for i in idxs:
            for sent in _sentences(pages[i]):
                if any(re.search(p, sent, re.I) for p in cat["patterns"]) and not NEGATIONS.search(sent):
                    flags.append(Flag(key, cat["label"], cat["severity"], i + 1, sent[:400],
                                      "Trigger phrase found (rule-based; read in context)", "rules"))
                    break
            else:
                continue
            break  # one flag per category in rule mode
    return flags


PROMPT = """You are a credit analyst reviewing excerpts from an Indian company's annual report.
Category: {label}
Decide whether these pages show a genuine red flag for this category. Boilerplate that
says there is NO such issue is not a red flag. For contingent liabilities or related
parties, flag only if amounts look large relative to the business or involve
promoter-linked entities.
Return ONLY JSON: {{"found": true/false, "severity": "high"|"medium"|"low",
"page": <page number>, "quote": "<exact sentence copied verbatim from that page, max 40 words>",
"why": "<one sentence>"}}

{pages}"""


PROVIDERS = {  # provider -> (key name, default model)
    "gemini": ("GEMINI_API_KEY", "gemini-3.8-flash"),
    "claude": ("ANTHROPIC_API_KEY", "claude-haiku-5-5"),
}


def get_key(name: str) -> str | None:
    """API key from the environment, else from Streamlit secrets (.streamlit/secrets.toml
    locally, the Secrets box on Streamlit Cloud). Never hardcoded, never committed."""
    if os.getenv(name):
        return os.getenv(name)
    try:
        import streamlit as st
        return st.secrets.get(name)
    except Exception:  # no streamlit, or no secrets file
        return None


def pick_provider() -> str | None:
    """REDFLAG_PROVIDER if set, else the first provider (Gemini first) that has a key."""
    forced = os.getenv("REDFLAG_PROVIDER", "").lower()
    if forced in PROVIDERS:
        return forced
    return next((p for p, (key, _) in PROVIDERS.items() if get_key(key)), None)


def _ask(provider: str, model: str, prompt: str) -> str:
    """Send one prompt, return the model's text reply."""
    key = get_key(PROVIDERS[provider][0])
    if provider == "gemini":
        from google import genai
        from google.genai import types
        client = genai.Client(api_key=key)
        resp = client.models.generate_content(
            model=model, contents=prompt,
            config=types.GenerateContentConfig(temperature=0, response_mime_type="application/json"))
        return resp.text or ""
    import anthropic
    msg = anthropic.Anthropic(api_key=key).messages.create(
        model=model, max_tokens=400, messages=[{"role": "user", "content": prompt}])
    return msg.content[0].text


def extract_llm(pages, hits, provider=None, model=None) -> list[Flag]:
    provider = provider or pick_provider() or "gemini"
    model = model or os.getenv("REDFLAG_MODEL") or PROVIDERS[provider][1]
    flags = []
    for key, idxs in hits.items():
        if not idxs:
            continue
        cat = CATEGORIES[key]
        excerpt = "\n\n".join(f"[PAGE {i + 1}]\n{pages[i][:6000]}" for i in idxs)
        raw = _ask(provider, model, PROMPT.format(label=cat["label"], pages=excerpt))
        try:
            out = json.loads(raw[raw.find("{"): raw.rfind("}") + 1])
        except (ValueError, json.JSONDecodeError):
            continue
        if out.get("found"):
            flags.append(Flag(key, cat["label"], out.get("severity", "medium"),
                              int(out.get("page", 0) or 0), out.get("quote", ""), out.get("why", ""),
                              f"llm:{provider}"))
    return flags


def verify(flags: list[Flag], pages: list[str]) -> tuple[list[Flag], list[Flag]]:
    """Keep only flags whose quote appears verbatim on the cited page."""
    ok, dropped = [], []
    for f in flags:
        page_ok = 1 <= f.page <= len(pages)
        if page_ok and f.quote and _norm(f.quote) in _norm(pages[f.page - 1]):
            ok.append(f)
        else:
            dropped.append(f)
    return ok, dropped


def analyse_report(pdf_path, use_llm: bool | None = None, provider: str | None = None) -> dict:
    pages = read_pages(pdf_path)
    hits = retrieve(pages)
    provider = provider or pick_provider()
    if use_llm is None:
        use_llm = provider is not None
    raw = extract_llm(pages, hits, provider) if use_llm else extract_rules(pages, hits)
    ok, dropped = verify(raw, pages)
    return {"pages": len(pages), "mode": "llm" if use_llm else "rules",
            "provider": (provider or "gemini") if use_llm else None,
            "flags": [asdict(f) for f in ok], "dropped_unverified": len(dropped)}


if __name__ == "__main__":
    import sys
    mode = sys.argv[2] if len(sys.argv) > 2 else "auto"  # auto | rules | gemini | claude
    if mode == "rules":
        rep = analyse_report(sys.argv[1], use_llm=False)
    elif mode in PROVIDERS:
        rep = analyse_report(sys.argv[1], use_llm=True, provider=mode)
    else:
        rep = analyse_report(sys.argv[1])
    print(json.dumps(rep, indent=2))
