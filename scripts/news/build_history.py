"""Historical 8-K events for the US stock universe (config/symbols.yaml `stock`), 2016 onwards.

1. ticker -> CIK; each company's EDGAR submissions (recent + older pages) -> every 8-K with its item
   numbers and SEC acceptance time (to the second): data/news/history/filings.parquet
2. for filings with items 1.01 / 5.02 (need text to classify) the main document is downloaded
   (cached gzip under data/news/cache/docs, so re-runs are free), then everything is classified:
   data/news/history/events.parquet

Survivorship bias: the universe is TODAY's S&P 500 + extras; companies that were acquired or went
bankrupt before 2026 are missing, which understates merger_target and bankruptcy counts.

Run (inside the image):
  docker compose run --rm --no-deps -v $PWD/scripts:/app/scripts:ro dashboard python -m scripts.news.build_history
"""
from __future__ import annotations

import gzip
import logging
import sys
from concurrent.futures import ThreadPoolExecutor

import pandas as pd
import yaml

from src.news import classify, edgar

START = "2016-01-01"
OUT = edgar.ROOT / "data" / "news" / "history"
DOCS = edgar.CACHE / "docs"
TEXT_ITEMS = {"1.01", "5.02"}
log = logging.getLogger("build_history")


def universe() -> list[str]:
    cfg = yaml.safe_load((edgar.ROOT / "config" / "symbols.yaml").read_text())
    return [s for s in cfg["stock"] if "." not in s or s.count(".") == 1 and len(s.split(".")[1]) == 1]


def company_filings(ticker: str, cik: int) -> list[dict]:
    base = "https://data.sec.gov/submissions/"
    j = edgar.get(f"{base}CIK{cik:010d}.json").json()
    blocks = [j["filings"]["recent"]]
    for f in j["filings"].get("files", []):
        if f.get("filingTo", "9999") >= START:
            blocks.append(edgar.get(base + f["name"]).json())
    rows = []
    for b in blocks:
        for i, form in enumerate(b["form"]):
            if form != "8-K" or b["filingDate"][i] < START:
                continue
            rows.append({"ticker": ticker, "cik": cik, "accession": b["accessionNumber"][i],
                         "accepted": b["acceptanceDateTime"][i], "filed": b["filingDate"][i],
                         "items": b["items"][i], "primary": b["primaryDocument"][i]})
    return rows


def doc_text(r) -> str:
    f = DOCS / f"{r.accession}.txt.gz"
    if f.exists():
        return gzip.decompress(f.read_bytes()).decode()
    try:
        t = edgar.filing_text(int(r.cik), r.accession, r.primary)
    except Exception as ex:  # noqa: BLE001
        log.warning("doc %s %s: %s", r.ticker, r.accession, ex)
        return ""
    f.write_bytes(gzip.compress(t.encode()))
    return t


def main() -> None:
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(message)s", stream=sys.stdout)
    OUT.mkdir(parents=True, exist_ok=True)
    DOCS.mkdir(parents=True, exist_ok=True)
    fpath = OUT / "filings.parquet"
    if fpath.exists() and "--refetch" not in sys.argv:
        filings = pd.read_parquet(fpath)
    else:
        tmap = edgar.ticker_map(refresh=True)
        tickers = universe()
        rows, missing = [], []
        for k, t in enumerate(tickers):
            cik = tmap.get(t.replace(".", "-")) or tmap.get(t.replace(".", ""))
            if not cik:
                missing.append(t)
                continue
            try:
                rows += company_filings(t, cik)
            except Exception as ex:  # noqa: BLE001
                log.warning("%s: %s", t, ex)
            if k % 50 == 0:
                log.info("submissions %d/%d, %d 8-Ks", k, len(tickers), len(rows))
        log.info("no CIK (non-US listings etc.): %d e.g. %s", len(missing), missing[:15])
        filings = pd.DataFrame(rows).drop_duplicates("accession")
        filings.to_parquet(fpath, index=False)
    log.info("%d 8-K filings, %d companies", len(filings), filings.ticker.nunique())

    need = filings[filings["items"].fillna("").map(lambda s: bool(TEXT_ITEMS & set(s.split(","))))]
    log.info("downloading/caching text for %d filings (items 1.01/5.02)", len(need))
    texts: dict[str, str] = {}
    with ThreadPoolExecutor(10) as pool:  # edgar.get still caps the start rate at 8 req/s
        for k, (acc, t) in enumerate(zip(need.accession, pool.map(doc_text, need.itertuples()))):
            texts[acc] = t
            if k % 500 == 0:
                log.info("text %d/%d", k, len(need))

    ev = []
    for r in filings.itertuples():
        items = (r.items or "").split(",")
        for e in classify.classify_8k(items, texts.get(r.accession, "")):
            ev.append({"ticker": r.ticker, "accession": r.accession, "accepted": r.accepted,
                       "items": r.items, **e})
    events = pd.DataFrame(ev)
    events["accepted"] = pd.to_datetime(events["accepted"], utc=True)
    events.to_parquet(OUT / "events.parquet", index=False)
    log.info("events by type:\n%s", events["type"].value_counts().to_string())


if __name__ == "__main__":
    main()
