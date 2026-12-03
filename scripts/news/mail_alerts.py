#!/usr/bin/env python3
"""Mail new high-impact news events (data/news/news.db) for universe stocks. Host cron, every minute.

Standard library only (runs on the host like src/brokers/report.py, mail via msmtp, recipient =
the `from` line of ~/.msmtprc or NEWS_ALERT_TO). All events found in one run go into ONE mail;
each event is mailed once (events.alerted). Events older than 30 min are marked but not mailed
(e.g. after downtime), so a restart never floods the inbox.

  python3 scripts/news/mail_alerts.py [--dry-run]
"""
from __future__ import annotations

import argparse
import html
import os
import sqlite3
import subprocess
import sys
import time
from datetime import datetime, timezone
from email.message import EmailMessage
from email.utils import formatdate, make_msgid
from pathlib import Path
from zoneinfo import ZoneInfo

ROOT = Path(__file__).resolve().parents[2]
DB = ROOT / "data" / "news" / "news.db"
ZRH, NY = ZoneInfo("Europe/Zurich"), ZoneInfo("America/New_York")
ALERT_TYPES = {"ceo_departure", "ceo_return", "cfo_departure", "merger_target", "bankruptcy", "restatement",
               "delisting_notice", "change_in_control", "cyber_incident", "debt_acceleration", "fda_approval",
               "fda_rejection", "investigation", "guidance_cut", "guidance_raise"}
MAX_AGE_S = 1800


def recipient() -> str:
    if os.environ.get("NEWS_ALERT_TO"):
        return os.environ["NEWS_ALERT_TO"]
    for line in (Path.home() / ".msmtprc").read_text().splitlines():
        p = line.split()
        if len(p) >= 2 and p[0] == "from":
            return p[1]
    sys.exit("no recipient")


def fmt_t(ts: float | None) -> str:
    if not ts:
        return "?"
    d = datetime.fromtimestamp(ts, timezone.utc)
    return f"{d.astimezone(NY):%H:%M:%S} ET / {d.astimezone(ZRH):%H:%M} Zurich"


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--dry-run", action="store_true")
    a = ap.parse_args()
    if not DB.exists():
        return
    con = sqlite3.connect(DB, timeout=30)
    con.row_factory = sqlite3.Row
    now = time.time()
    rows = con.execute("SELECT * FROM events WHERE alerted IS NULL ORDER BY seen_at").fetchall()
    send = [r for r in rows if r["type"] in ALERT_TYPES and now - r["seen_at"] <= MAX_AGE_S
            and now - (r["published"] or r["seen_at"]) <= MAX_AGE_S]   # stale backlog after a (re)start: skip
    if send:
        lines, cells = [], []
        for r in send:
            tag = ("TRADABLE " if r["tradable"] else "") + ("RUMOUR " if r["rumor"] else "") + ("ABRUPT " if r["abrupt"] else "")
            lines.append(f"{r['symbol']:6} {r['type']:16} {tag}[{r['source']}] {r['title']}\n"
                         f"       published {fmt_t(r['published'])}, seen {fmt_t(r['seen_at'])}\n       {r['url']}")
            cells.append(f"<tr><td><b>{html.escape(r['symbol'])}</b></td><td>{html.escape(r['type'])}</td>"
                         f"<td>{html.escape(tag)}{html.escape(r['source'])}</td>"
                         f"<td><a href='{html.escape(r['url'] or '')}'>{html.escape(r['title'] or '')}</a><br>"
                         f"<small>published {fmt_t(r['published'])}, seen {fmt_t(r['seen_at'])}</small></td></tr>")
        syms = ", ".join(dict.fromkeys(f"{r['symbol']} {r['type']}" for r in send))
        subject = f"News alert: {syms}"[:180]
        text = "Fresh market-moving news (paper trading only):\n\n" + "\n\n".join(lines)
        body = ("<p>Fresh market-moving news (paper trading only):</p><table cellpadding=6 border=1 "
                "style='border-collapse:collapse;font-family:sans-serif;font-size:14px'>" + "".join(cells) + "</table>")
        if a.dry_run:
            print(subject + "\n" + text)
            return
        to = recipient()
        msg = EmailMessage()
        msg["From"], msg["To"], msg["Subject"] = f"Trading Homelab <{to}>", to, subject
        msg["Date"], msg["Message-ID"] = formatdate(localtime=True), make_msgid(domain="h0melab")
        msg.set_content(text)
        msg.add_alternative(body, subtype="html")
        r = subprocess.run(["msmtp", to], input=msg.as_bytes(), capture_output=True, timeout=120)
        if r.returncode != 0:
            sys.exit(f"msmtp failed: {r.stderr.decode(errors='replace')[:300]}")
        print(f"{datetime.now(timezone.utc):%Y-%m-%dT%H:%M:%SZ} mailed {len(send)} events: {syms}")
    if rows and not a.dry_run:
        with con:
            con.executemany("UPDATE events SET alerted=? WHERE id=?", [(now, r["id"]) for r in rows])


if __name__ == "__main__":
    main()
