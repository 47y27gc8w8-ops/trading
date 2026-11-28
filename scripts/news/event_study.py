"""Does reacting to a fresh 8-K pay at OUR speed? Event study on Alpaca 1-minute SIP bars.

For each event in data/news/history/events.parquet (t0 = SEC acceptance time, to the second):
  entry   = open of the first 1-min bar starting >= t0 + LATENCY (pre/after-market bars included;
            a filing at night enters at the 04:00 ET pre-market bar)
  ref     = last regular-session close before t0 (price before the news)
  pre     = entry/ref - 1            how much of the move happened before we could act
  r_30m, r_2h, r_close (same/next regular close), r_1d (close of the following session),
  r_5d (5 sessions later, close)     all measured from entry, raw and minus SPY (abnormal)
Costs: 0.30 % round trip in regular hours (0.1 % fee + 0.05 % slippage per side, the brokers'
convention) plus 0.60 % extra when the entry is outside regular hours (wider pre-market spreads).

Bars are cached per filing in data/news/cache/bars/<accession>.parquet. Free Alpaca plan: SIP data
is allowed for anything older than 15 min, <= 200 requests/min.

  docker compose run --rm --no-deps -v $PWD/scripts:/app/scripts:ro dashboard \
      python -m scripts.news.event_study [--latency 60] [--types ceo_departure,...]
"""
from __future__ import annotations

import argparse
import logging
import os
import sys
import time
from datetime import timedelta
from pathlib import Path

import numpy as np
import pandas as pd
import requests

ROOT = Path(os.environ.get("APP_ROOT", Path(__file__).resolve().parents[2]))
HIST = ROOT / "data" / "news" / "history"
BARS = ROOT / "data" / "news" / "cache" / "bars"
SKIP_TYPES = {"earnings"}            # direction unknown from the item number alone
COST_RTH, COST_EXT = 0.0030, 0.0060
log = logging.getLogger("event_study")


def env() -> dict:
    out = dict(os.environ)
    f = ROOT / ".env"
    if f.exists():
        for line in f.read_text().splitlines():
            if "=" in line and not line.lstrip().startswith("#"):
                k, v = line.split("=", 1)
                out.setdefault(k.strip(), v.strip().strip('"'))
    return out


class Alpaca:
    def __init__(self):
        e = env()
        self.s = requests.Session()
        self.s.headers.update({"APCA-API-KEY-ID": e["ALPACA_KEY_ID"], "APCA-API-SECRET-KEY": e["ALPACA_SECRET_KEY"]})
        self.last = 0.0

    def bars(self, symbols: list[str], start, end) -> pd.DataFrame:
        rows, token = [], None
        while True:
            wait = self.last + 0.32 - time.monotonic()      # <= ~190 req/min
            if wait > 0:
                time.sleep(wait)
            self.last = time.monotonic()
            p = {"symbols": ",".join(symbols), "timeframe": "1Min", "start": start.isoformat(),
                 "end": end.isoformat(), "feed": "sip", "adjustment": "split", "limit": 10000}
            if token:
                p["page_token"] = token
            r = self.s.get("https://data.alpaca.markets/v2/stocks/bars", params=p, timeout=30)
            if r.status_code == 429:
                time.sleep(30)
                continue
            r.raise_for_status()
            j = r.json()
            for sym, bl in (j.get("bars") or {}).items():
                rows += [{"symbol": sym, "t": b["t"], "o": b["o"], "c": b["c"], "v": b["v"]} for b in bl]
            token = j.get("next_page_token")
            if not token:
                break
        df = pd.DataFrame(rows, columns=["symbol", "t", "o", "c", "v"])
        df["t"] = pd.to_datetime(df["t"], utc=True)
        return df


def load_bars(api: Alpaca, ev) -> pd.DataFrame:
    f = BARS / f"{ev.accession}_{ev.ticker}.parquet"
    if f.exists():
        return pd.read_parquet(f)
    t0 = ev.accepted
    df = api.bars([ev.ticker, "SPY"], t0 - timedelta(days=4), min(t0 + timedelta(days=10), pd.Timestamp.now(tz="UTC") - timedelta(minutes=20)))
    df.to_parquet(f, index=False)
    return df


def session_of(ts: pd.Timestamp) -> str:
    ny = ts.tz_convert("America/New_York")
    m = ny.hour * 60 + ny.minute
    return "rth" if 570 <= m < 960 else "ext"


def measure(bars: pd.DataFrame, ev, latency: int) -> dict | None:
    s = bars[bars.symbol == ev.ticker].set_index("t").sort_index()
    spy = bars[bars.symbol == "SPY"].set_index("t").sort_index()
    if s.empty:
        return None
    ny = s.index.tz_convert("America/New_York")
    mins = ny.hour * 60 + ny.minute
    s = s.assign(rth=(mins >= 570) & (mins < 960), day=ny.date)
    t_in = (ev.accepted + pd.Timedelta(seconds=latency)).ceil("min")
    after = s[s.index >= t_in]
    before_rth = s[(s.index < ev.accepted) & s.rth]
    if after.empty or before_rth.empty:
        return None
    entry_t = after.index[0]
    if entry_t - t_in > pd.Timedelta(days=4):
        return None
    entry = after.o.iloc[0]
    ref = before_rth.c.iloc[-1]
    rth_after = after[after.rth]
    days = list(dict.fromkeys(rth_after.day))

    def close_of(k):  # close of the k-th regular session at/after the entry
        if k >= len(days):
            return None, None
        d = rth_after[rth_after.day == days[k]]
        return d.index[-1], d.c.iloc[-1]

    first_close_k = 0   # days[0] is the first regular session that closes after the entry
    out ={"entry_t": entry_t, "session": session_of(entry_t), "entry": entry, "ref": ref, "pre": entry / ref - 1}

    def spy_ret(t1, t2):
        a, b = spy[spy.index <= t1], spy[spy.index <= t2]
        if a.empty or b.empty:
            return np.nan
        return b.c.iloc[-1] / a.c.iloc[-1] - 1

    targets = {"r_30m": entry_t + pd.Timedelta(minutes=30), "r_2h": entry_t + pd.Timedelta(hours=2)}
    for name, tt in targets.items():
        w = s[s.index <= tt]
        out[name] = w.c.iloc[-1] / entry - 1
        out["a" + name[1:]] = out[name] - spy_ret(entry_t, tt)
    for name, k in (("r_close", first_close_k), ("r_1d", first_close_k + 1), ("r_3d", first_close_k + 3)):
        tt, px = close_of(k)
        out[name] = px / entry - 1 if px else np.nan
        out["a" + name[1:]] = out[name] - spy_ret(entry_t, tt) if px else np.nan
    return out


def tstat(x: pd.Series) -> float:
    x = x.dropna()
    return float(x.mean() / (x.std(ddof=1) / np.sqrt(len(x)))) if len(x) > 2 and x.std() > 0 else np.nan


def summarize(res: pd.DataFrame) -> pd.DataFrame:
    rows = []
    for (typ, sess), g in res.groupby(["type", "session"]):
        cost = COST_RTH if sess == "rth" else COST_RTH + COST_EXT
        row = {"type": typ, "session": sess, "n": len(g), "pre_med%": g.pre.median() * 100}
        for h in ("30m", "2h", "close", "1d", "3d"):
            a = g["a_" + h]
            row[f"{h}_mean%"] = a.mean() * 100
            row[f"{h}_t"] = tstat(a)
            # trade in the direction of the average move, after costs
            row[f"{h}_net%"] = (abs(a.mean()) - cost) * 100
        rows.append(row)
    return pd.DataFrame(rows).sort_values(["type", "session"])


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--latency", type=int, default=60, help="seconds from SEC acceptance to our order")
    ap.add_argument("--types", default="")
    ap.add_argument("--max-per-type", type=int, default=0)
    ap.add_argument("--events", default="events.parquet", help="file in data/news/history")
    ap.add_argument("--tag", default="", help="suffix for the output files")
    a = ap.parse_args()
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(message)s", stream=sys.stdout)
    BARS.mkdir(parents=True, exist_ok=True)
    ev = pd.read_parquet(HIST / a.events)
    ev = ev[~ev.type.isin(SKIP_TYPES) & (ev.accepted >= "2016-06-01")]
    if a.types:
        ev = ev[ev.type.isin(a.types.split(","))]
    if a.max_per_type:
        ev = ev.groupby("type", group_keys=False).apply(lambda g: g.sample(min(len(g), a.max_per_type), random_state=1))
    log.info("events to measure: %d\n%s", len(ev), ev.type.value_counts().to_string())
    api = Alpaca()
    res = []
    for k, e in enumerate(ev.itertuples()):
        try:
            m = measure(load_bars(api, e), e, a.latency)
        except Exception as ex:  # noqa: BLE001
            log.warning("%s %s: %s", e.ticker, e.accession, ex)
            continue
        if m:
            res.append({"ticker": e.ticker, "accession": e.accession, "accepted": e.accepted, "type": e.type,
                        "abrupt": getattr(e, "abrupt", None), **m})
        if k % 200 == 0:
            log.info("%d/%d", k, len(ev))
    res = pd.DataFrame(res)
    res.to_parquet(HIST / f"event_returns_lat{a.latency}{a.tag}.parquet", index=False)
    # split abrupt CEO/CFO departures out as their own type
    res.loc[(res.type == "ceo_departure") & (res.abrupt == True), "type"] = "ceo_departure_abrupt"  # noqa: E712
    summ = summarize(res)
    pd.set_option("display.width", 250)
    pd.set_option("display.max_columns", 40)
    txt = summ.round(2).to_string(index=False)
    (HIST / f"event_study_lat{a.latency}{a.tag}.txt").write_text(txt + "\n")
    print(txt)


if __name__ == "__main__":
    main()
