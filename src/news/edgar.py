"""SEC EDGAR client.

SEC rules (https://www.sec.gov/os/accessing-edgar-data): every request must carry a User-Agent with a
contact, and at most 10 requests per second. We stay at <= 8/s across this process.
The contact comes from SEC_USER_AGENT (default: the project admin address the user approved).
"""
from __future__ import annotations

import html
import json
import os
import re
import threading
import time
from pathlib import Path

import requests

UA = os.environ.get("SEC_USER_AGENT", "trading-pipeline admin@luca-greutert.ch")
MAX_RPS = 8.0
ROOT = Path(os.environ.get("APP_ROOT", Path(__file__).resolve().parents[2]))
CACHE = ROOT / "data" / "news" / "cache"

ITEM_NAMES = {
    "1.01": "Material definitive agreement", "1.02": "Termination of material agreement",
    "1.03": "Bankruptcy or receivership", "1.05": "Cybersecurity incident",
    "2.01": "Completed acquisition/disposition", "2.02": "Results of operations",
    "2.03": "Direct financial obligation", "2.04": "Triggering event (debt acceleration)",
    "2.05": "Exit/restructuring costs", "2.06": "Material impairment",
    "3.01": "Delisting / listing-standard notice", "3.02": "Unregistered equity sale",
    "3.03": "Modification of holder rights", "4.01": "Auditor change",
    "4.02": "Non-reliance on prior financials (restatement)", "5.01": "Change in control",
    "5.02": "Officer/director departure or appointment", "5.03": "Bylaw/charter amendment",
    "5.07": "Shareholder vote results", "7.01": "Reg FD disclosure", "8.01": "Other events",
    "9.01": "Financial statements and exhibits",
}

_lock = threading.Lock()
_last = 0.0
_session = None


def session() -> requests.Session:
    global _session
    if _session is None:
        s = requests.Session()
        s.headers.update({"User-Agent": UA, "Accept-Encoding": "gzip, deflate"})
        _session = s
    return _session


def get(url: str, timeout: float = 15.0, attempts: int = 4) -> requests.Response:
    """Rate-limited GET with retry on 429/5xx/network errors."""
    global _last
    for k in range(attempts):
        with _lock:
            wait = _last + 1.0 / MAX_RPS - time.monotonic()
            if wait > 0:
                time.sleep(wait)
            _last = time.monotonic()
        try:
            r = session().get(url, timeout=timeout)
            if r.status_code == 200:
                return r
            if r.status_code == 404:
                r.raise_for_status()
            if r.status_code in (403, 429) or r.status_code >= 500:
                time.sleep(min(60, 5 * 2 ** k))
                continue
            r.raise_for_status()
        except requests.HTTPError:
            raise
        except requests.RequestException:
            if k == attempts - 1:
                raise
            time.sleep(min(30, 2 * 2 ** k))
    raise requests.HTTPError(f"EDGAR gave up on {url}")


def ticker_map(refresh: bool = False) -> dict[str, int]:
    """Ticker -> CIK (SEC company_tickers.json, cached for a day)."""
    CACHE.mkdir(parents=True, exist_ok=True)
    f = CACHE / "company_tickers.json"
    if refresh or not f.exists() or time.time() - f.stat().st_mtime > 86400:
        f.write_text(get("https://www.sec.gov/files/company_tickers.json").text)
    raw = json.loads(f.read_text())
    return {v["ticker"].upper(): int(v["cik_str"]) for v in raw.values()}


def cik_to_tickers(tmap: dict[str, int]) -> dict[int, list[str]]:
    out: dict[int, list[str]] = {}
    for t, c in tmap.items():
        out.setdefault(c, []).append(t)
    return out


_TAG = re.compile(r"<[^>]+>")
_WS = re.compile(r"\s+")


def html_to_text(s: str) -> str:
    s = re.sub(r"(?is)<(script|style).*?</\1>", " ", s)
    s = re.sub(r"(?is)<ix:header>.*?</ix:header>", " ", s)
    s = _TAG.sub(" ", s)
    return _WS.sub(" ", html.unescape(s)).strip()


def doc_url(cik: int, accession: str, primary: str) -> str:
    return f"https://www.sec.gov/Archives/edgar/data/{cik}/{accession.replace('-', '')}/{primary}"


def filing_text(cik: int, accession: str, primary: str, max_chars: int = 60_000) -> str:
    return html_to_text(get(doc_url(cik, accession, primary)).text)[:max_chars]


def press_release_text(cik: int, accession: str, max_chars: int = 30_000) -> str:
    """Text of the first EX-99.x exhibit (the press release), '' if none."""
    base = f"https://www.sec.gov/Archives/edgar/data/{cik}/{accession.replace('-', '')}/"
    try:
        idx = get(base + "index.json").json()
    except Exception:  # noqa: BLE001
        return ""
    for it in idx.get("directory", {}).get("item", []):
        n = it.get("name", "").lower()
        if re.search(r"ex-?99|ex99|dex99", n) and n.endswith((".htm", ".html", ".txt")):
            try:
                return html_to_text(get(base + it["name"]).text)[:max_chars]
            except Exception:  # noqa: BLE001
                return ""
    return ""
