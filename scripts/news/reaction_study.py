"""Reaction study: after an 8-K, does the FIRST price reaction keep going (follow) or snap back (fade)?

This is the backtest behind the news-events bot's `trigger: reaction` rules, measured the way the bot
trades them live (src/news/trader.py):
  t_start = SEC acceptance + 60 s if the filing lands in regular hours, else the next regular open
            (most 8-Ks, incl. ~96 % of earnings, come before the open or after the close)
  ref     = for out-of-hours filings the previous regular close, for intraday filings the last 1-min
            close before the filing
  react   = price at t_start + W minutes / ref - 1                   (W in 5, 15, 30)
  entry   = open of the first 1-min bar at/after t_start + W        (regular hours only)
  exits   = regular close of the entry day (hold close), +1, +3, +5 sessions (daily closes)
Trade: |react| >= threshold, follow (same direction) or fade, net of 0.30 % round trip (0.1 % fee +
0.05 % slippage per side, the brokers' convention). Up- and down-reactions are evaluated separately.

Anti-overfitting: every cell of the grid is chosen on 2016-06..2022-12 (in-sample) and must hold on
2023-01..2026 (out-of-sample) with nothing re-tuned. t-stats are clustered by entry date (returns of
the same day are averaged first), because earnings-season days carry many correlated events.
Survivorship: the universe is TODAY's S&P 500 + extras, so stocks that later collapsed are missing.

Data (free Alpaca plan, SIP >= 15 min old, <= 200 req/min): 1-min bars only for ~45 min around each
t_start, fetched per (day, hour) for all symbols at once (cache data/news/cache/react/), plus daily
bars (cache data/news/cache/daily.parquet).

  docker compose run --rm --no-deps -v $PWD/scripts:/app/scripts:ro dashboard \
      python -m scripts.news.reaction_study
Outputs: data/news/history/reaction_events.parquet, reaction_study.txt, reaction_study_grid.parquet
"""
from __future__ import annotations

import argparse
import logging
import sys

import numpy as np
import pandas as pd

from scripts.news.event_study import HIST, ROOT, Alpaca
from src.brokers.market import NY
from src.news.session import reaction_start, session_bounds

CACHE = ROOT / "data" / "news" / "cache"
REACT = CACHE / "react"
COST = 0.0030
WINDOWS = (5, 15, 30)
THRESHOLDS = (0.02, 0.03, 0.05, 0.08)
HOLDS = ("close", "1d", "3d", "5d")
SPLIT = pd.Timestamp("2023-01-01", tz="UTC")
log = logging.getLogger("reaction_study")


def plan(t0: pd.Timestamp) -> tuple[pd.Timestamp, bool]:
    """(t_start, intraday) for a filing accepted at t0 (UTC): src.news.session.reaction_start, the bot's own timing."""
    t, intraday = reaction_start(t0.to_pydatetime())
    return pd.Timestamp(t), intraday


# ------------------------------------------------------------------ data
def daily_bars(api: Alpaca, symbols: list[str]) -> pd.DataFrame:
    f = CACHE / "daily.parquet"
    if f.exists():
        df = pd.read_parquet(f)
        if set(symbols) <= set(df.symbol.unique()):
            return df
    out = []
    for i in range(0, len(symbols), 50):
        chunk = symbols[i:i + 50]
        rows, token = [], None
        while True:
            p = {"symbols": ",".join(s.replace("-", ".") for s in chunk), "timeframe": "1Day", "start": "2016-01-01T00:00:00Z",
                 "end": (pd.Timestamp.now(tz="UTC") - pd.Timedelta(minutes=20)).isoformat(), "feed": "sip",
                 "adjustment": "split", "limit": 10000}
            if token:
                p["page_token"] = token
            j = api_get(api, p)
            for sym, bl in (j.get("bars") or {}).items():
                rows += [{"symbol": sym.replace(".", "-"), "t": b["t"], "c": b["c"]} for b in bl]
            token = j.get("next_page_token")
            if not token:
                break
        out.append(pd.DataFrame(rows))
        log.info("daily bars %d/%d", min(i + 50, len(symbols)), len(symbols))
    df = pd.concat(out, ignore_index=True)
    df["t"] = pd.to_datetime(df["t"], utc=True)
    df["day"] = df.t.dt.tz_convert(NY).dt.date
    df.to_parquet(f, index=False)
    return df


def api_get(api: Alpaca, params: dict) -> dict:
    import time
    while True:
        wait = api.last + 0.32 - time.monotonic()
        if wait > 0:
            time.sleep(wait)
        api.last = time.monotonic()
        r = api.s.get("https://data.alpaca.markets/v2/stocks/bars", params=params, timeout=30)
        if r.status_code == 429:
            time.sleep(30)
            continue
        r.raise_for_status()
        return r.json()


def minute_bars(api: Alpaca, key: str, symbols: list[str], start: pd.Timestamp, end: pd.Timestamp) -> pd.DataFrame:
    f = REACT / f"{key}.parquet"
    if f.exists():
        return pd.read_parquet(f)
    rows = []
    for i in range(0, len(symbols), 100):
        chunk, token = symbols[i:i + 100], None
        while True:
            p = {"symbols": ",".join(s.replace("-", ".") for s in chunk), "timeframe": "1Min", "start": start.isoformat(),
                 "end": end.isoformat(), "feed": "sip", "adjustment": "split", "limit": 10000}
            if token:
                p["page_token"] = token
            j = api_get(api, p)
            for sym, bl in (j.get("bars") or {}).items():
                rows += [{"symbol": sym.replace(".", "-"), "t": b["t"], "o": b["o"], "c": b["c"]} for b in bl]
            token = j.get("next_page_token")
            if not token:
                break
    df = pd.DataFrame(rows, columns=["symbol", "t", "o", "c"])
    df["t"] = pd.to_datetime(df["t"], utc=True)
    df.to_parquet(f, index=False)
    return df


# ------------------------------------------------------------------ measure
def measure(ev: pd.DataFrame, api: Alpaca) -> pd.DataFrame:
    daily = daily_bars(api, sorted(set(ev.ticker) | {"SPY"}))
    dclose = {s: g.set_index("day").c for s, g in daily.groupby("symbol")}
    sess_days = sorted(dclose["SPY"].index)
    sess_pos = {d: i for i, d in enumerate(sess_days)}
    out = []
    groups = list(ev.groupby("key"))
    for gi, (key, g) in enumerate(groups):
        start = g.t_start.min() - pd.Timedelta(minutes=15)
        end = g.t_start.max() + pd.Timedelta(minutes=max(WINDOWS) + 12)
        try:
            mb = minute_bars(api, key, sorted(set(g.ticker) | {"SPY"}), start, end)
        except Exception as ex:  # noqa: BLE001
            log.warning("%s: %s", key, ex)
            continue
        by = {s: x.set_index("t").sort_index() for s, x in mb.groupby("symbol")}
        spy_m = by.get("SPY")
        for e in g.itertuples():
            s = by.get(e.ticker)
            dc = dclose.get(e.ticker)
            if s is None or dc is None or spy_m is None:
                continue
            d0 = e.t_start.tz_convert(NY).date()
            if d0 not in sess_pos or d0 not in dc.index:
                continue
            k0 = sess_pos[d0]
            if e.intraday:
                pre = s[s.index + pd.Timedelta(minutes=1) <= e.accepted]
                if pre.empty:
                    continue
                ref = pre.c.iloc[-1]
            else:
                prev_d = sess_days[k0 - 1] if k0 else None
                # filings in the last 30 min of a session would use a close that came after them: skip
                if prev_d is None or prev_d not in dc.index or session_bounds(prev_d)[1] > e.accepted:
                    continue
                ref = dc[prev_d]
            for w in WINDOWS:
                tr = e.t_start + pd.Timedelta(minutes=w)
                seen = s[s.index + pd.Timedelta(minutes=1) <= tr]
                after = s[(s.index >= tr) & (s.index < tr + pd.Timedelta(minutes=10))]
                spy_after = spy_m[spy_m.index >= tr]
                if seen.empty or after.empty or spy_after.empty or seen.index[-1] < e.t_start - pd.Timedelta(minutes=1):
                    continue
                entry, spy_entry = after.o.iloc[0], spy_after.o.iloc[0]
                row = {"ticker": e.ticker, "accepted": e.accepted, "type": e.type, "intraday": e.intraday, "window": w,
                       "react": seen.c.iloc[-1] / ref - 1, "entry": entry, "entry_t": after.index[0]}
                for h in HOLDS:
                    k = 0 if h == "close" else int(h[:-1])
                    if k0 + k >= len(sess_days) or sess_days[k0 + k] not in dc.index:
                        row["r_" + h] = row["spy_" + h] = np.nan
                        continue
                    dk = sess_days[k0 + k]
                    row["r_" + h] = dc[dk] / entry - 1
                    row["spy_" + h] = dclose["SPY"][dk] / spy_entry - 1
                out.append(row)
        if gi % 100 == 0:
            log.info("groups %d/%d, measurements %d", gi, len(groups), len(out))
    return pd.DataFrame(out)


# ------------------------------------------------------------------ evaluate
def clustered(x: pd.Series, days: pd.Series) -> tuple[float, float, int]:
    """(mean of per-day means, t-stat over days, n days)."""
    m = x.groupby(days).mean().dropna()
    if len(m) < 3 or m.std(ddof=1) == 0:
        return float(m.mean()) if len(m) else np.nan, np.nan, len(m)
    return float(m.mean()), float(m.mean() / (m.std(ddof=1) / np.sqrt(len(m)))), len(m)


def grid(res: pd.DataFrame) -> pd.DataFrame:
    res = res.assign(group=np.where(res.type == "earnings", "earnings", "other_8k"),
                     day=res.entry_t.dt.tz_convert(NY).dt.date,
                     oos=res.accepted >= SPLIT)
    rows = []
    for (grp, w), g in res.groupby(["group", "window"]):
        for thr in THRESHOLDS:
            for direction, sel in (("up", g.react >= thr), ("down", g.react <= -thr)):
                x = g[sel]
                for h in HOLDS:
                    for side in ("follow", "fade"):
                        sign = (1 if direction == "up" else -1) * (1 if side == "follow" else -1)
                        net = sign * x["r_" + h] - COST
                        row = {"group": grp, "window": w, "thr": thr, "dir": direction, "hold": h, "side": side}
                        for part, mask in (("is", ~x.oos), ("oos", x.oos)):
                            m, t, n = clustered(net[mask], x.day[mask])
                            row.update({f"{part}_n": int(mask.sum()), f"{part}_days": n, f"{part}_net%": m * 100, f"{part}_t": t})
                        abn = sign * (x["r_" + h] - x["spy_" + h])
                        row["abn_all%"] = abn.mean() * 100
                        rows.append(row)
    return pd.DataFrame(rows)


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--types", default="", help="comma list; default all 8-K types incl. earnings")
    ap.add_argument("--remeasure", action="store_true", help="ignore reaction_events.parquet")
    a = ap.parse_args()
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(message)s", stream=sys.stdout)
    REACT.mkdir(parents=True, exist_ok=True)
    out = HIST / "reaction_events.parquet"
    if out.exists() and not a.remeasure:
        res = pd.read_parquet(out)
    else:
        ev = pd.read_parquet(HIST / "events.parquet")
        ev = ev[(ev.accepted >= "2016-06-01") & (ev.accepted <= pd.Timestamp.now(tz="UTC") - pd.Timedelta(days=8))]
        if a.types:
            ev = ev[ev.type.isin(a.types.split(","))]
        ev = ev.drop_duplicates(["ticker", "accession"])
        p = ev.accepted.map(plan)
        ev = ev.assign(t_start=[x[0] for x in p], intraday=[x[1] for x in p])
        ev["key"] = ev.t_start.dt.strftime("%Y%m%d_%H")
        log.info("events %d in %d fetch groups\n%s", len(ev), ev.key.nunique(), ev.type.value_counts().to_string())
        res = measure(ev, Alpaca())
        res.to_parquet(out, index=False)
    g = grid(res)
    g.to_parquet(HIST / "reaction_study_grid.parquet", index=False)
    # candidates: profitable after costs in-sample with t >= 3 (strict, ~400 cells tested), then OOS must agree
    cand = g[(g["is_net%"] > 0) & (g["is_t"] >= 3) & (g.is_days >= 30)].copy()
    cand["passes_oos"] = (cand["oos_net%"] > 0) & (cand["oos_t"] >= 2) & (cand.oos_days >= 20)
    pd.set_option("display.width", 250)
    pd.set_option("display.max_columns", 40)
    pd.set_option("display.max_rows", 400)
    txt = (f"reaction study {pd.Timestamp.now(tz="UTC"):%Y-%m-%d %H:%M} UTC, measurements {len(res)}, events "
           f"{res.drop_duplicates(['ticker', 'accepted']).shape[0]}\n"
           f"in-sample < {SPLIT.date()} <= out-of-sample; net = after {COST:.2%} round trip; t clustered by day\n\n"
           f"CANDIDATES (in-sample net > 0, t >= 3, >= 30 days):\n{cand.round(3).to_string(index=False)}\n\n"
           f"ALL CELLS, follow side:\n{g[g.side == 'follow'].round(3).to_string(index=False)}\n")
    (HIST / "reaction_study.txt").write_text(txt)
    print(txt[:20000])


if __name__ == "__main__":
    main()
