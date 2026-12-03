"""Live news watcher: catch market-moving news within seconds and store classified events.

Sources (each in its own thread, each with its own heartbeat in news.db):
  edgar   SEC "latest filings" Atom feed for 8-Ks, polled every EDGAR_POLL s (default 2). For a new 8-K
          of a universe company the main document is fetched and classified (src/news/classify.py).
          The ONLY tradable source: it is what the event study backtests.
  prn     PR Newswire RSS every 15 s; tickers from "(NYSE: XYZ)" tags; headline rules. Alerts only.
  alpaca  Alpaca news websocket (fiscal.ai headlines incl. rumours); headline rules. Alerts only.
(GlobeNewswire and Business Wire refuse automated access, so they are not used.)

  python -m src.news.watcher           (docker compose service `news-watcher`)
"""
from __future__ import annotations

import asyncio
import json
import logging
import os
import re
import sys
import threading
import time
import xml.etree.ElementTree as ET
from datetime import datetime
from email.utils import parsedate_to_datetime

import requests
import yaml

from src.news import classify, edgar, store

log = logging.getLogger("news.watcher")
EDGAR_POLL = float(os.environ.get("EDGAR_POLL", "2"))
ATOM = "{http://www.w3.org/2005/Atom}"
TICKER_TAG = re.compile(r"\((?:NYSE|NASDAQ|Nasdaq|NasdaqGS|NasdaqGM|NYSE American|NYSE Arca|Cboe)[^:)]{0,20}:\s*([A-Z]{1,5}(?:\.[A-Z])?)\)")


def universe() -> set[str]:
    cfg = yaml.safe_load((store.ROOT / "config" / "symbols.yaml").read_text())
    return set(cfg["stock"])


class Watcher:
    def __init__(self):
        self.con = store.connect()
        self.uni = universe()
        tmap = edgar.ticker_map()
        self.cik2t: dict[int, str] = {}
        for t in self.uni:
            c = tmap.get(t.replace(".", "-")) or tmap.get(t.replace(".", ""))
            if c:
                self.cik2t[c] = t
        log.info("universe %d stocks, %d with a CIK", len(self.uni), len(self.cik2t))

    # ------------------------------------------------------------------ EDGAR
    def edgar_loop(self):
        url = "https://www.sec.gov/cgi-bin/browse-edgar?action=getcurrent&type=8-K&company=&dateb=&owner=include&count=40&output=atom"
        while True:
            t_poll = time.time()
            try:
                root = ET.fromstring(edgar.get(url, timeout=10).content)
                n_new = 0
                for e in reversed(root.findall(f"{ATOM}entry")):
                    n_new += self.edgar_entry(e)
                store.beat(self.con, "edgar", f"new={n_new}")
            except Exception as ex:  # noqa: BLE001
                log.warning("edgar poll: %s", ex)
                store.beat(self.con, "edgar", f"error {ex}"[:200])
                time.sleep(10)
            time.sleep(max(0.0, EDGAR_POLL - (time.time() - t_poll)))

    def edgar_entry(self, e) -> int:
        title = e.findtext(f"{ATOM}title") or ""
        if not title.startswith("8-K ") and not title.startswith("8-K -"):
            return 0
        acc = (e.findtext(f"{ATOM}id") or "").split("accession-number=")[-1]
        if not acc or store.known(self.con, "edgar", acc):
            return 0
        seen = time.time()
        m = re.search(r"\((\d{10})\)", title)
        cik = int(m.group(1)) if m else 0
        link = e.find(f"{ATOM}link").get("href")
        published = datetime.fromisoformat(e.findtext(f"{ATOM}updated")).timestamp()
        summary = e.findtext(f"{ATOM}summary") or ""
        items = re.findall(r"Item (\d\.\d\d)", summary)
        sym = self.cik2t.get(cik)
        iid = store.add_item(self.con, "edgar", acc, seen, published, [sym] if sym else [], title, link, ",".join(items))
        if not iid or not sym:
            return 1
        text = ""
        if {"1.01", "5.02", "8.01"} & set(items):
            try:
                text = self.edgar_main_text(cik, acc, link)
            except Exception as ex:  # noqa: BLE001
                log.warning("edgar doc %s %s: %s", sym, acc, ex)
        evs = classify.classify_8k(items, text)
        for ev in evs:
            store.add_event(self.con, iid, sym, ev, "edgar", seen, published, title, link, tradable=True)
        log.info("EDGAR %s items=%s lag=%.0fs events=%s", sym, ",".join(items), seen - published,
                 [x["type"] for x in evs])
        return 1

    def edgar_main_text(self, cik: int, acc: str, index_url: str) -> str:
        page = edgar.get(index_url).text
        # first document row whose Type column is 8-K
        for href, typ in re.findall(r'href="(?:/ix\?doc=)?(/Archives/[^"]+\.htm)".{0,400}?<td[^>]*>\s*(8-K)\s*</td>', page, re.S):
            return edgar.html_to_text(edgar.get("https://www.sec.gov" + href.replace("/ix?doc=", "")).text)[:60_000]
        return ""

    # ------------------------------------------------------------ PR Newswire
    def prn_loop(self):
        url = "https://www.prnewswire.com/rss/news-releases-list.rss"
        s = requests.Session()
        s.headers["User-Agent"] = "trading-pipeline/1.0 (RSS reader)"
        while True:
            try:
                root = ET.fromstring(s.get(url, timeout=15).content)
                for it in root.iter("item"):
                    self.headline("prn", it.findtext("guid") or it.findtext("link"), it.findtext("title") or "",
                                  it.findtext("description") or "", it.findtext("link") or "",
                                  parsedate_to_datetime(it.findtext("pubDate")).timestamp() if it.findtext("pubDate") else None,
                                  None)
                store.beat(self.con, "prn")
            except Exception as ex:  # noqa: BLE001
                log.warning("prn poll: %s", ex)
                store.beat(self.con, "prn", f"error {ex}"[:200])
            time.sleep(15)

    def headline(self, source, ext_id, title, summary, url, published, symbols):
        if not ext_id or store.known(self.con, source, ext_id):
            return
        seen = time.time()
        if symbols is None:
            symbols = list(dict.fromkeys(TICKER_TAG.findall(f"{title} {summary}")))
        iid = store.add_item(self.con, source, ext_id, seen, published, symbols, title, url,
                             extra={"summary": re.sub(r"<[^>]+>", " ", summary)[:1000]})
        if not iid:
            return
        evs = classify.classify_headline(title, summary)
        for sym in [x for x in symbols if x in self.uni]:
            for ev in evs:
                store.add_event(self.con, iid, sym, ev, source, seen, published, title, url, tradable=False)
        if evs and any(x in self.uni for x in symbols):
            log.info("%s %s %s: %s", source.upper(), symbols, [x["type"] for x in evs], title[:120])

    # ----------------------------------------------------------------- Alpaca
    def alpaca_loop(self):
        key, sec = os.environ.get("ALPACA_KEY_ID"), os.environ.get("ALPACA_SECRET_KEY")
        if not key:
            log.warning("no ALPACA_KEY_ID: alpaca news stream disabled")
            return
        asyncio.run(self._alpaca(key, sec))

    async def _alpaca(self, key, sec):
        import websockets
        backoff = 5
        while True:
            try:
                async with websockets.connect("wss://stream.data.alpaca.markets/v1beta1/news", ping_interval=20) as ws:
                    await ws.send(json.dumps({"action": "auth", "key": key, "secret": sec}))
                    await ws.send(json.dumps({"action": "subscribe", "news": ["*"]}))
                    backoff = 5
                    while True:
                        try:
                            raw = await asyncio.wait_for(ws.recv(), timeout=60)
                        except asyncio.TimeoutError:
                            store.beat(self.con, "alpaca", "idle")
                            continue
                        for m in json.loads(raw):
                            if m.get("T") == "n":
                                pub = datetime.fromisoformat(m["created_at"].replace("Z", "+00:00")).timestamp()
                                self.headline("alpaca", str(m["id"]), m.get("headline", ""), m.get("summary", ""),
                                              m.get("url", ""), pub, m.get("symbols") or [])
                            elif m.get("T") == "error":
                                log.warning("alpaca: %s", m)
                            elif m.get("T") == "success":
                                log.info("alpaca: %s", m.get("msg"))
                        store.beat(self.con, "alpaca")
            except Exception as ex:  # noqa: BLE001
                log.warning("alpaca stream: %s (reconnect in %ds)", ex, backoff)
                store.beat(self.con, "alpaca", f"error {ex}"[:200])
                await asyncio.sleep(backoff)
                backoff = min(300, backoff * 2)


def main():
    fmt = "%(asctime)sZ %(levelname)s %(name)s: %(message)s"
    logging.basicConfig(level=logging.INFO, format=fmt, stream=sys.stdout)
    logging.Formatter.converter = time.gmtime
    logging.getLogger("urllib3").setLevel(logging.WARNING)
    w = Watcher()
    threads = [threading.Thread(target=f, name=n, daemon=True)
               for n, f in (("edgar", w.edgar_loop), ("prn", w.prn_loop), ("alpaca", w.alpaca_loop))]
    for t in threads:
        t.start()
    while True:   # a dead thread kills the process; docker restarts it
        time.sleep(30)
        dead = [t.name for t in threads if not t.is_alive() and not (t.name == "alpaca" and not os.environ.get("ALPACA_KEY_ID"))]
        if dead:
            log.error("thread(s) died: %s, exiting for restart", dead)
            sys.exit(1)


if __name__ == "__main__":
    main()
