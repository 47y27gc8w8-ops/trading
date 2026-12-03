"""SQLite store for live news: data/news/news.db (WAL, shared by watcher, trader, dashboard, mailer).

items   one row per source document (8-K, press release, headline); unique on (source, ext_id)
events  classified events derived from an item, one per (item, symbol, type)
  seen_at    when OUR process saw it (UTC epoch seconds)
  published  the source's own timestamp (SEC acceptance, RSS pubDate, Alpaca created_at)
  tradable   1 if the source is backtested (EDGAR) and the symbol is in the universe
  alerted    set by the mailer once mailed; traded set by the trader
"""
from __future__ import annotations

import json
import os
import sqlite3
import threading
from pathlib import Path

ROOT = Path(os.environ.get("APP_ROOT", Path(__file__).resolve().parents[2]))
DB = ROOT / "data" / "news" / "news.db"

SCHEMA = """
CREATE TABLE IF NOT EXISTS items(
  id INTEGER PRIMARY KEY, source TEXT, ext_id TEXT, seen_at REAL, published REAL,
  symbols TEXT, title TEXT, url TEXT, items TEXT, extra TEXT, UNIQUE(source, ext_id));
CREATE TABLE IF NOT EXISTS events(
  id INTEGER PRIMARY KEY, item_id INTEGER, symbol TEXT, type TEXT, rule TEXT, abrupt INTEGER,
  rumor INTEGER, source TEXT, seen_at REAL, published REAL, title TEXT, url TEXT,
  tradable INTEGER DEFAULT 0, alerted REAL, traded REAL, UNIQUE(item_id, symbol, type));
CREATE INDEX IF NOT EXISTS ev_seen ON events(seen_at);
CREATE INDEX IF NOT EXISTS it_seen ON items(seen_at);
CREATE TABLE IF NOT EXISTS heartbeat(source TEXT PRIMARY KEY, at REAL, info TEXT);
"""

_lock = threading.Lock()


def connect() -> sqlite3.Connection:
    DB.parent.mkdir(parents=True, exist_ok=True)
    con = sqlite3.connect(DB, timeout=30, check_same_thread=False, isolation_level=None)
    con.row_factory = sqlite3.Row
    con.execute("PRAGMA journal_mode=WAL")
    con.executescript(SCHEMA)
    return con


def add_item(con, source, ext_id, seen_at, published, symbols, title, url, items="", extra=None) -> int | None:
    """Insert; returns the new id, or None if (source, ext_id) was already stored."""
    with _lock:
        cur = con.execute(
            "INSERT OR IGNORE INTO items(source,ext_id,seen_at,published,symbols,title,url,items,extra)"
            " VALUES(?,?,?,?,?,?,?,?,?)",
            (source, ext_id, seen_at, published, ",".join(symbols), title, url, items, json.dumps(extra or {})))
        return cur.lastrowid if cur.rowcount else None


def known(con, source, ext_id) -> bool:
    # The watcher's EDGAR/PRN/Alpaca threads share one connection: reads need the
    # lock too, or concurrent use raises "bad parameter or other API misuse".
    with _lock:
        return con.execute("SELECT 1 FROM items WHERE source=? AND ext_id=?", (source, ext_id)).fetchone() is not None


def add_event(con, item_id, symbol, ev: dict, source, seen_at, published, title, url, tradable) -> None:
    with _lock:
        con.execute(
            "INSERT OR IGNORE INTO events(item_id,symbol,type,rule,abrupt,rumor,source,seen_at,published,title,url,tradable)"
            " VALUES(?,?,?,?,?,?,?,?,?,?,?,?)",
            (item_id, symbol, ev["type"], ev.get("rule"), int(bool(ev.get("abrupt"))), int(bool(ev.get("rumor"))),
             source, seen_at, published, title, url, int(tradable)))


def beat(con, source, info="") -> None:
    import time
    with _lock:
        con.execute("INSERT OR REPLACE INTO heartbeat VALUES(?,?,?)", (source, time.time(), info))
