"""News-events paper bot: trades fresh SEC 8-K events whose type pays in the event study.

PAPER ONLY. Fills are rows in data/brokers/brokers.db (same accounting, fee and slippage as the
strategy bots, so the bot shows up on /brokers and in the 20:00 report). Prices are Alpaca IEX real-time
trades (free plan); nothing is ever sent to a broker.

Loop every 3 s:
  1. new events in data/news/news.db with tradable=1, a rule in config/news_trading.yaml, and fresh enough
     (now - SEC acceptance <= rule.max_age_s) -> entry at the latest IEX trade (must be < 120 s old;
     we retry for up to rule.max_age_s, then give up and journal 'missed').
     Long rules buy; short rules sell short (negative qty, proceeds credited to cash).
  2. open positions whose exit time has come (rule.hold: 'close' = last regular close at/after entry,
     '1d'/'3d' = that close plus 1/3 sessions; 'Nm' = N minutes) -> closed at the latest IEX trade.
  Rules with trigger: reaction are judged window_min after src.news.session.reaction_start (filing + 60 s in
  regular hours, else the next open), against the previous regular close (out-of-hours filings) or the last
  IEX 1-min close before the filing, and only act if |move| >= min_move and the move matches `direction`
  (up|down|both; side follow = trade in its direction). Backtest: scripts/news/reaction_study.py.
  Pending events survive restarts (state file).
  mode: shadow books nothing: entry and exit prices go to the journal (shadow_entry / shadow_exit) as a
  live forward test of rules that are not proven yet.
State (exit times, event ids, shadow trades) lives in the journal + data/brokers/news-events.state.json.

  python -m src.news.trader              (docker compose service `news-trader`)
"""
from __future__ import annotations

import json
import logging
import os
import signal
import sys
import time
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pandas as pd
import requests
import yaml

from src.brokers import db, journal, market
from src.brokers.base import setup_logging, single_instance
from src.news import store
from src.news.session import previous_session, reaction_start

BOT_ID = "news-events"
CFG = db.ROOT / "config" / "news_trading.yaml"
STATE = db.ROOT / "data" / "brokers" / f"{BOT_ID}.state.json"
NY = market.NY


class IEX:
    def __init__(self):
        self.s = requests.Session()
        self.s.headers.update({"APCA-API-KEY-ID": os.environ["ALPACA_KEY_ID"],
                               "APCA-API-SECRET-KEY": os.environ["ALPACA_SECRET_KEY"]})

    def last(self, symbols: list[str]) -> dict[str, tuple[float, float]]:
        """symbol -> (price, age_s) of the latest IEX trade."""
        if not symbols:
            return {}
        r = self.s.get("https://data.alpaca.markets/v2/stocks/trades/latest",
                       params={"symbols": ",".join(s.replace("-", ".") for s in symbols), "feed": "iex"}, timeout=10)
        r.raise_for_status()
        now = datetime.now(timezone.utc)
        out = {}
        for sym, t in (r.json().get("trades") or {}).items():
            ts = datetime.fromisoformat(t["t"][:26].rstrip("Z") + "+00:00") if "." in t["t"] else datetime.fromisoformat(t["t"].replace("Z", "+00:00"))
            out[sym.replace(".", "-")] = (float(t["p"]), (now - ts).total_seconds())
        return out


def session_closes(start: datetime, n: int) -> list[datetime]:
    """The next n regular-session closes (UTC) at/after `start`, NYSE calendar incl. early closes."""
    out, d = [], start.astimezone(NY).date()
    while len(out) < n:
        if d.weekday() < 5 and d not in market.NYSE_HOLIDAYS:
            close = datetime(d.year, d.month, d.day, 13 if d in market.NYSE_EARLY_CLOSE else 16, 0, tzinfo=NY)
            if close.astimezone(timezone.utc) > start:
                out.append(close.astimezone(timezone.utc))
        d += timedelta(days=1)
    return out


def exit_time(entry: datetime, hold: str) -> datetime:
    if hold.endswith("m"):
        return entry + timedelta(minutes=int(hold[:-1]))
    k = 0 if hold == "close" else int(hold[:-1])
    return session_closes(entry, k + 1)[k] - timedelta(minutes=2)   # 15:58 ET: before the closing auction


class NewsBot:
    def __init__(self):
        self.cfg = yaml.safe_load(CFG.read_text())
        self.rules = [r for r in (self.cfg.get("rules") or []) if r.get("enabled", True)]
        for i, r in enumerate(self.rules):
            r.setdefault("name", r.get("type") or f"rule{i}")
            r.setdefault("types", [r["type"]] if r.get("type") else [])
            r.setdefault("trigger", "event")     # event: trade at once | reaction: trade the first move
            r.setdefault("mode", "paper")        # paper: booked fills | shadow: journal only
            r.setdefault("proof", "backtest")    # backtest: passed the study | unproven: booked anyway (user's call)
        self.log = setup_logging(BOT_ID)
        self.fee = float(self.cfg.get("fee_pct", 0.10)) / 100
        self.slip = float(self.cfg.get("slippage_pct", 0.05)) / 100
        self.start_balance = float(self.cfg.get("start_balance_chf", 10_000))
        self.con = db.connect()
        self.news = store.connect()
        self.iex = IEX()
        self.fx, self.fx_at = None, 0.0
        self.stop = False
        self.state = json.loads(STATE.read_text()) if STATE.exists() else {"open": {}, "since_id": None}
        self.state.setdefault("shadow", {})
        self.pending: dict[str, dict] = self.state.setdefault("pending", {})   # "event id:rule" -> event, waiting
        self.ref_cache: dict[tuple[str, str], float] = {}
        if self.state["since_id"] is None:   # first start: never trade the backlog
            row = self.news.execute("SELECT max(id) FROM events").fetchone()
            self.state["since_id"] = row[0] or 0
        self._register()

    # ------------------------------------------------------------- bookkeeping
    def _register(self):
        with self.con:
            self.con.execute(
                "INSERT INTO bots(id, strategy, profile, asset_class, timeframe, symbols, params, variant_file, backtest,"
                " start_balance, created_at) VALUES (?,?,?,?,?,?,?,?,?,?,?) ON CONFLICT(id) DO UPDATE SET"
                " params=excluded.params, backtest=excluded.backtest",
                (BOT_ID, "news_events", "event-driven", "etf", "event", json.dumps(["US stock universe"]),
                 json.dumps({r["name"]: {k: v for k, v in r.items() if k != "name"} for r in self.rules}),
                 "config/news_trading.yaml", json.dumps(self.cfg.get("backtest", {})), self.start_balance, db.now_iso()))
            self.con.execute(
                "INSERT INTO state(bot_id, cash, status, message, started_at, heartbeat) VALUES (?,?,?,?,?,?)"
                " ON CONFLICT(bot_id) DO UPDATE SET status=excluded.status, message=excluded.message,"
                " started_at=excluded.started_at, heartbeat=excluded.heartbeat",
                (BOT_ID, self.start_balance, "starting", "starting", db.now_iso(), db.now_iso()))
        self.event("info", "start", "started with rules: " + (", ".join(f"{r['name']} ({r['mode']}, {r['proof']})" for r in self.rules) or "none"))
        self.journal("start", {"rules": self.rules, "fee_pct": self.fee * 100, "slippage_pct": self.slip * 100,
                               "since_event_id": self.state["since_id"]})

    def save(self):
        tmp = STATE.with_suffix(".tmp")
        tmp.write_text(json.dumps(self.state, indent=1))
        tmp.replace(STATE)

    def event(self, level, kind, msg):
        getattr(self.log, "error" if level == "error" else level)(msg)
        with self.con:
            self.con.execute("INSERT INTO events(bot_id, ts, level, kind, message) VALUES (?,?,?,?,?)",
                             (BOT_ID, db.now_iso(), level, kind, msg[:2000]))

    def journal(self, kind, data):
        try:
            journal.write(self.con, BOT_ID, db.now_iso(), kind, data)
        except Exception:  # noqa: BLE001
            self.log.exception("journal write failed")

    def cash(self) -> float:
        return float(self.con.execute("SELECT cash FROM state WHERE bot_id=?", (BOT_ID,)).fetchone()["cash"])

    def positions(self) -> dict[str, dict]:
        return {r["symbol"]: dict(r) for r in self.con.execute("SELECT * FROM positions WHERE bot_id=?", (BOT_ID,))}

    def equity(self) -> float:
        fx = self.fx or 0.0
        return self.cash() + sum(p["qty"] * (p["last_price_usd"] or p["avg_price_usd"]) * fx for p in self.positions().values())

    def refresh_fx(self):
        if self.fx is None or time.time() - self.fx_at > 900:
            try:
                self.fx, self.fx_at = market.usdchf(), time.time()
            except Exception as ex:  # noqa: BLE001
                if self.fx is None:
                    raise
                self.fx_at = time.time()
                self.event("warning", "data", f"USDCHF refresh failed, keeping {self.fx:.4f}: {ex}")

    # -------------------------------------------------------------------- fills
    def open_pos(self, sym: str, side: str, chf: float, px_ref: float, reason: str, meta: dict):
        sign = 1 if side == "long" else -1
        px = px_ref * (1 + self.slip * sign)                      # slippage against us
        qty = chf / (px * self.fx)
        notional = qty * px * self.fx
        fee = notional * self.fee
        now = db.now_iso()
        with self.con:
            # long: pay notional+fee; short: receive notional-fee (cost stored negative, so value-cost = P&L)
            self.con.execute("UPDATE state SET cash = cash + ? WHERE bot_id=?", (-notional - fee if sign > 0 else notional - fee, BOT_ID))
            self.con.execute("INSERT INTO positions(bot_id, symbol, qty, avg_price_usd, cost, sim_entry, opened_at, last_price_usd)"
                             " VALUES (?,?,?,?,?,?,?,?)",
                             (BOT_ID, sym, sign * qty, px, notional + fee if sign > 0 else -(notional - fee), str(meta["event_id"]), now, px_ref))
            cur = self.con.execute("INSERT INTO trades(bot_id, ts, symbol, side, qty, price_usd, ref_price_usd, fx_usdchf, notional,"
                                   " fee, pnl, reason) VALUES (?,?,?,?,?,?,?,?,?,?,?,?)",
                                   (BOT_ID, now, sym, "buy" if sign > 0 else "sell", qty, px, px_ref, self.fx, notional, fee, None, reason))
        self.journal("fill", {"trade_id": cur.lastrowid, "symbol": sym, "side": "buy" if sign > 0 else "short", "qty": qty,
                              "ref_price": px_ref, "fill_price": px, "fx": self.fx, "notional_chf": notional, "fee_chf": fee,
                              "reason": reason, **meta})
        self.log.info("PAPER %s %s %.4f @ %.4f USD (%.2f CHF) - %s", "BUY" if sign > 0 else "SHORT", sym, qty, px, notional, reason)

    def close_pos(self, sym: str, px_ref: float, reason: str, meta: dict):
        p = self.positions()[sym]
        sign = 1 if p["qty"] > 0 else -1
        qty = abs(p["qty"])
        px = px_ref * (1 - self.slip * sign)
        notional = qty * px * self.fx
        fee = notional * self.fee
        pnl = (notional - fee - p["cost"]) if sign > 0 else (-p["cost"] - notional - fee)
        with self.con:
            self.con.execute("UPDATE state SET cash = cash + ? WHERE bot_id=?", (notional - fee if sign > 0 else -notional - fee, BOT_ID))
            self.con.execute("DELETE FROM positions WHERE bot_id=? AND symbol=?", (BOT_ID, sym))
            cur = self.con.execute("INSERT INTO trades(bot_id, ts, symbol, side, qty, price_usd, ref_price_usd, fx_usdchf, notional,"
                                   " fee, pnl, reason) VALUES (?,?,?,?,?,?,?,?,?,?,?,?)",
                                   (BOT_ID, db.now_iso(), sym, "sell" if sign > 0 else "buy", qty, px, px_ref, self.fx, notional, fee, pnl, reason))
        self.journal("fill", {"trade_id": cur.lastrowid, "symbol": sym, "side": "sell" if sign > 0 else "cover", "qty": qty,
                              "ref_price": px_ref, "fill_price": px, "fx": self.fx, "pnl_chf": pnl, "reason": reason, **meta})
        self.log.info("PAPER %s %s @ %.4f USD, P&L %+.2f CHF - %s", "SELL" if sign > 0 else "COVER", sym, px, pnl, reason)

    # -------------------------------------------------------------------- logic
    def new_events(self):
        rows = self.news.execute("SELECT * FROM events WHERE id > ? AND tradable=1 ORDER BY id", (self.state["since_id"],)).fetchall()
        for r in rows:
            self.state["since_id"] = r["id"]
            for rule in self.rules:
                if r["type"] not in rule["types"] or (rule.get("abrupt_only") and not r["abrupt"]):
                    continue
                e = dict(r)
                e["rule"] = rule["name"]
                t0 = r["published"] or r["seen_at"]
                if rule["trigger"] == "reaction":
                    # same timing as scripts/news/reaction_study.py: out-of-hours filings are judged at the next open
                    t_start, e["intraday"] = reaction_start(datetime.fromtimestamp(t0, timezone.utc))
                    e["check_at"] = t_start.timestamp() + 60 * float(rule.get("window_min", 0))
                else:
                    e["check_at"] = t0 + 60 * float(rule.get("window_min", 0))
                self.pending[f"{r['id']}:{rule['name']}"] = e
                self.journal("event", {"event_id": r["id"], "rule": rule["name"], "symbol": r["symbol"], "type": r["type"],
                                       "abrupt": r["abrupt"], "published": r["published"], "seen_at": r["seen_at"],
                                       "title": r["title"], "url": r["url"]})
        if rows:
            self.save()

    def rule(self, name: str) -> dict:
        return next(r for r in self.rules if r["name"] == name)

    def prev_close(self, sym: str, check_at: float) -> float | None:
        """Official (SIP) close of the regular session before the one the reaction is judged in. SIP data
        older than 15 min is free on Alpaca, and that close is always > 17 h old by then."""
        d = previous_session(datetime.fromtimestamp(check_at, timezone.utc).astimezone(NY).date())
        key = (sym, d.isoformat())
        if key not in self.ref_cache:
            r = self.iex.s.get("https://data.alpaca.markets/v2/stocks/bars",
                               params={"symbols": sym.replace("-", "."), "timeframe": "1Day", "feed": "sip",
                                       "start": f"{d.isoformat()}T00:00:00Z", "end": f"{d.isoformat()}T23:00:00Z"}, timeout=15)
            r.raise_for_status()
            bars = (r.json().get("bars") or {}).get(sym.replace("-", ".")) or []
            if not bars:
                return None
            self.ref_cache[key] = float(bars[-1]["c"])
        return self.ref_cache[key]

    def reaction(self, sym: str, e: dict) -> tuple[float, float] | None:
        """(first reaction, latest IEX price) or None without data. Reference: the previous regular close for
        filings outside regular hours, else the last IEX 1-min close before the filing."""
        last = self.iex.last([sym]).get(sym)
        if not last or last[1] > 120:
            return None
        published = e["published"] or e["seen_at"]
        if not e.get("intraday", True):
            ref = self.prev_close(sym, e["check_at"])
        else:
            start = datetime.fromtimestamp(published, timezone.utc) - timedelta(hours=2)
            r = self.iex.s.get("https://data.alpaca.markets/v2/stocks/bars",
                               params={"symbols": sym.replace("-", "."), "timeframe": "1Min", "start": start.isoformat(),
                                       "feed": "iex", "limit": 10000}, timeout=15)
            r.raise_for_status()
            bars = (r.json().get("bars") or {}).get(sym.replace("-", ".")) or []
            before = [b for b in bars if datetime.fromisoformat(b["t"].replace("Z", "+00:00")).timestamp() + 60 <= published]
            ref = before[-1]["c"] if before else None
        if not ref:
            return None
        return last[0] / ref - 1, last[0]

    def try_entries(self):
        if not self.pending:
            return
        now = time.time()
        held = self.positions()
        prices = self.iex.last(sorted({e["symbol"] for e in self.pending.values()}))
        for key, e in list(self.pending.items()):
            rule = self.rule(e["rule"])
            if now < e["check_at"]:
                continue
            age = now - e["check_at"]
            sym, shadow = e["symbol"], rule["mode"] == "shadow"
            why = None
            if age > rule.get("max_age_s", 600):
                why = f"too late: {age:.0f}s after the check time, no fresh price / data in time"
            elif not shadow and sym in held:
                why = "already holding this stock"
            elif not shadow and len(held) >= int(self.cfg.get("max_positions", 5)):
                why = f"max {self.cfg.get('max_positions', 5)} positions reached"
            elif rule.get("sessions") and self.session_now() not in rule["sessions"]:
                if self.session_now() == "closed":
                    continue   # wait for the session (max_age still applies)
                why = f"session {self.session_now()} not allowed by the rule"
            side = rule.get("side", "long")
            react = None
            if not why and rule["trigger"] == "reaction":
                rx = self.reaction(sym, e)
                if rx is None:
                    continue   # no IEX data yet: keep trying until max_age
                react = rx[0]
                direction = rule.get("direction", "both")
                if abs(react) < float(rule.get("min_move", 0.02)):
                    why = f"first reaction {react:+.2%} below the {float(rule.get('min_move', 0.02)):.0%} threshold"
                elif (direction == "up" and react < 0) or (direction == "down" and react > 0):
                    why = f"first reaction {react:+.2%} is not the rule's direction ({direction})"
                elif side == "follow":
                    side = "long" if react > 0 else "short"
                elif side == "fade":
                    side = "short" if react > 0 else "long"
            if why:
                self.journal("missed", {"event_id": e["id"], "rule": rule["name"], "symbol": sym, "type": e["type"],
                                        "why": why, "reaction": react, "shadow": shadow})
                self.log.info("skip %s %s [%s]: %s", sym, e["type"], rule["name"], why)
                if not shadow:
                    self.news.execute("UPDATE events SET traded=-1 WHERE id=? AND traded IS NULL", (e["id"],))
                del self.pending[key]
                self.save()
                continue
            px = prices.get(sym)
            if not px or px[1] > 120:
                continue   # no fresh IEX trade yet: keep waiting
            entry_t = datetime.now(timezone.utc)
            ex_t = exit_time(entry_t, rule["hold"])
            meta = {"event_id": e["id"], "rule": rule["name"], "type": e["type"], "reaction": react,
                    "delay_s": round(now - (e["published"] or now), 1), "price_age_s": round(px[1], 1), "exit_at": ex_t.isoformat()}
            tag = " UNPROVEN" if rule.get("proof") == "unproven" else ""
            label = f"{e['type']} [{rule['name']}{tag}] ({side}, hold {rule['hold']}): {e['title'][:110]}"
            if shadow:
                self.state["shadow"][key] = {**meta, "symbol": sym, "side": side, "entry": px[0], "entry_t": entry_t.isoformat()}
                self.journal("shadow_entry", {**meta, "symbol": sym, "side": side, "price": px[0], "label": label})
                self.log.info("SHADOW %s %s @ %.4f - %s", side.upper(), sym, px[0], label)
            else:
                eq = self.equity()
                chf = min(eq * float(self.cfg.get("position_pct", 20)) / 100, self.cash() / (1 + self.fee) if side == "long" else eq)
                if chf < 5:
                    continue
                self.open_pos(sym, side, chf, px[0], label, meta)
                self.state["open"][sym] = {"event_id": e["id"], "exit_at": ex_t.isoformat(), "type": e["type"], "rule": rule["name"]}
                self.news.execute("UPDATE events SET traded=? WHERE id=?", (now, e["id"]))
                held = self.positions()
            del self.pending[key]
            self.save()

    def try_exits(self):
        self.shadow_exits()
        due = [s for s, o in self.state["open"].items() if datetime.fromisoformat(o["exit_at"]) <= datetime.now(timezone.utc)]
        held = self.positions()
        for s in [x for x in list(self.state["open"]) if x not in held]:   # position gone (manual cleanup): forget it
            del self.state["open"][s]
        if not due:
            return
        prices = self.iex.last(due)
        for s in due:
            if s not in held:
                continue
            px = prices.get(s)
            if not px or px[1] > 300:
                continue   # wait for a fresh trade
            o = self.state["open"].pop(s)
            self.close_pos(s, px[0], f"exit: hold time reached ({o['type']})", {"event_id": o["event_id"], "price_age_s": round(px[1], 1)})
            self.save()

    def shadow_exits(self):
        now = datetime.now(timezone.utc)
        due = {k: o for k, o in self.state["shadow"].items() if datetime.fromisoformat(o["exit_at"]) <= now}
        if not due:
            return
        prices = self.iex.last(sorted({o["symbol"] for o in due.values()}))
        for k, o in due.items():
            px = prices.get(o["symbol"])
            if not px or px[1] > 300:
                continue
            sign = 1 if o["side"] == "long" else -1
            gross = sign * (px[0] / o["entry"] - 1)
            net = gross - 2 * (self.fee + self.slip)
            self.journal("shadow_exit", {**o, "exit": px[0], "gross_pct": round(gross * 100, 3), "net_pct": round(net * 100, 3)})
            self.event("info", "trade", f"shadow {o['side']} {o['symbol']} [{o['rule']}] closed: {net:+.2%} after costs (not booked)")
            del self.state["shadow"][k]
            self.save()

    def session_now(self) -> str:
        n = datetime.now(NY)
        if n.weekday() >= 5:
            return "closed"
        m = n.hour * 60 + n.minute
        if market.nyse_open():
            return "rth"
        return "ext" if 240 <= m < 1200 else "closed"

    def mark_prices(self):
        held = self.positions()
        if not held:
            return
        try:
            prices = self.iex.last(list(held))
        except Exception:  # noqa: BLE001
            return
        with self.con:
            for s, (px, _age) in prices.items():
                self.con.execute("UPDATE positions SET last_price_usd=? WHERE bot_id=? AND symbol=?", (px, BOT_ID, s))

    def record(self, status: str, msg: str):
        eq = self.equity()
        ts = datetime.now(timezone.utc).replace(second=0).strftime("%Y-%m-%dT%H:%M:%SZ")
        with self.con:
            self.con.execute("INSERT OR REPLACE INTO equity(bot_id, ts, equity, cash) VALUES (?,?,?,?)", (BOT_ID, ts, eq, self.cash()))
            self.con.execute("UPDATE state SET peak = max(coalesce(peak, ?), ?) WHERE bot_id=?", (self.start_balance, eq, BOT_ID))
            self.con.execute("UPDATE state SET max_dd = min(coalesce(max_dd, 0), ? / peak - 1) WHERE bot_id=?", (eq, BOT_ID))
            self.con.execute("UPDATE state SET status=?, message=?, heartbeat=?, fx_usdchf=? WHERE bot_id=?",
                             (status, msg[:500], db.now_iso(), self.fx, BOT_ID))

    def run(self):
        signal.signal(signal.SIGTERM, lambda *_: setattr(self, "stop", True))
        last_rec = 0.0
        fails = 0
        while not self.stop:
            try:
                self.refresh_fx()
                self.new_events()
                self.try_entries()
                self.try_exits()
                fails = 0
                if time.time() - last_rec >= 60:
                    self.mark_prices()
                    held = ", ".join(sorted(self.positions())) or "flat"
                    sess = self.session_now()
                    self.record("running" if sess != "closed" else "idle",
                                f"{'watching' if sess != 'closed' else 'market closed, watching'} SEC 8-Ks; holding {held}")
                    last_rec = time.time()
            except Exception as ex:  # noqa: BLE001
                fails += 1
                self.event("error", "error", f"cycle failed ({type(ex).__name__}: {str(ex)[:300]})")
                self.journal("error", {"type": type(ex).__name__, "message": str(ex)[:1000]})
                time.sleep(min(60, 5 * fails))
            time.sleep(3)
        self.event("info", "stop", "stopped (SIGTERM)")
        self.record("stopped", "stopped")


def main():
    _lock = single_instance(BOT_ID)  # noqa: F841
    NewsBot().run()


if __name__ == "__main__":
    main()
