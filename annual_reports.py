"""Fetch a company's annual reports from NSE's corporate-filings pages.

NSE's website requires a browser-like session: visit the home page first to
get cookies, then call the JSON endpoint the filings page itself uses. The
report files are PDFs (sometimes zipped). Downloads are cached on disk so a
report is fetched once. Any failure raises, and the app falls back to upload.
"""
from __future__ import annotations

import http.cookiejar
import io
import json
import urllib.parse
import urllib.request
import zipfile
from pathlib import Path

HOME = "https://www.nseindia.com"
LIST_API = HOME + "/api/annual-reports?index=equities&symbol={symbol}"
HEADERS = {
    "User-Agent": ("Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
                   "(KHTML, like Gecko) Chrome/124.0 Safari/537.36"),
    "Accept": "application/json, text/plain, */*",
    "Accept-Language": "en-US,en;q=0.9",
    "Referer": HOME + "/companies-listing/corporate-filings-annual-reports",
}


def _opener():
    op = urllib.request.build_opener(urllib.request.HTTPCookieProcessor(http.cookiejar.CookieJar()))
    op.addheaders = list(HEADERS.items())
    op.open(HOME, timeout=20).read()  # sets the session cookies NSE expects
    return op


def parse_listing(payload) -> list[dict]:
    """NSE JSON -> [{'label': 'FY 2023-24', 'year': 2024, 'url': ...}], newest first."""
    rows = payload.get("data", payload) if isinstance(payload, dict) else payload
    out = []
    for r in rows or []:
        url = r.get("fileName") or r.get("file") or ""
        if not url:
            continue
        frm, to = str(r.get("fromYr", "")).strip(), str(r.get("toYr", "")).strip()
        year = int(to) if to.isdigit() else 0
        out.append({"label": f"FY {frm}-{to[-2:]}" if frm and to else Path(url).name,
                    "year": year, "url": url})
    out.sort(key=lambda r: r["year"], reverse=True)
    return out


def list_reports(symbol: str) -> list[dict]:
    op = _opener()
    raw = op.open(LIST_API.format(symbol=urllib.parse.quote(symbol)), timeout=25).read()
    reports = parse_listing(json.loads(raw.decode("utf-8")))
    if not reports:
        raise ValueError(f"NSE lists no annual reports for {symbol}.")
    return reports


def pdf_from_bytes(data: bytes) -> bytes:
    """Return PDF bytes; if NSE served a zip, take the largest PDF inside."""
    if data[:4] == b"%PDF":
        return data
    if data[:2] == b"PK":
        with zipfile.ZipFile(io.BytesIO(data)) as z:
            pdfs = [i for i in z.infolist() if i.filename.lower().endswith(".pdf")]
            if not pdfs:
                raise ValueError("The downloaded zip contains no PDF.")
            return z.read(max(pdfs, key=lambda i: i.file_size))
    raise ValueError("NSE returned something that is not a PDF (it may be blocking automated downloads).")


def download_report(symbol: str, report: dict, cache_dir) -> Path:
    cache_dir = Path(cache_dir)
    path = cache_dir / f"{symbol.replace('&', 'and')}_{report['year'] or 'latest'}.pdf"
    if path.exists() and path.stat().st_size > 10_000:
        return path
    data = _opener().open(report["url"], timeout=90).read()
    cache_dir.mkdir(parents=True, exist_ok=True)
    path.write_bytes(pdf_from_bytes(data))
    return path
