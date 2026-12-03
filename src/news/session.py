"""NYSE session helpers shared by the news bot (src/news/trader.py) and its backtest
(scripts/news/reaction_study.py), so live trading and the study judge a filing at the same moment."""
from __future__ import annotations

from datetime import date, datetime, time as dtime, timedelta, timezone

from src.brokers.market import NY, NYSE_EARLY_CLOSE, NYSE_HOLIDAYS


def trading_day(d: date) -> bool:
    return d.weekday() < 5 and d not in NYSE_HOLIDAYS


def session_bounds(d: date) -> tuple[datetime, datetime]:
    """(open, close) of the regular session on d, in UTC."""
    o = datetime.combine(d, dtime(9, 30), NY)
    c = datetime.combine(d, dtime(13, 0) if d in NYSE_EARLY_CLOSE else dtime(16, 0), NY)
    return o.astimezone(timezone.utc), c.astimezone(timezone.utc)


def reaction_start(t0: datetime) -> tuple[datetime, bool]:
    """(t_start, intraday) for a filing accepted at t0: t0 + 60 s (to the next full minute) when it lands
    in regular hours with >= 31 min left, else the next regular open (pre-market, after-hours, weekend)."""
    t0 = t0.astimezone(timezone.utc)
    d = t0.astimezone(NY).date()
    if trading_day(d):
        o, c = session_bounds(d)
        if o <= t0 and t0 + timedelta(minutes=31) < c:
            t = t0 + timedelta(seconds=60)
            if t.second or t.microsecond:
                t = t.replace(second=0, microsecond=0) + timedelta(minutes=1)
            return t, True
        if t0 < o:
            return o, False
    d += timedelta(days=1)
    while not trading_day(d):
        d += timedelta(days=1)
    return session_bounds(d)[0], False


def previous_session(d: date) -> date:
    d -= timedelta(days=1)
    while not trading_day(d):
        d -= timedelta(days=1)
    return d
