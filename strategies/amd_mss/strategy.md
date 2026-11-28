# AMD + market-structure shift (ICT "Power of 3" with an MSS entry)

Source: original.md (2026-11-28, follow-up to strategies/AMD whose "first close back inside the range" entry had
no robust edge). This file is the testable version; `backtest.py` implements exactly these rules.

## Idea
Same three phases as AMD (Asian accumulation, London stop hunt, New York distribution), but instead of buying the
first close back inside the range, wait until price confirms the turn by breaking the last swing point made before
the stop hunt (market-structure shift).

## Market
- Base symbol: **EURUSD**, 15-min bars (histdata.com M1 bid → 15 min), 2010-01 → 2026-11-13. Session logic in NY time.
- Screening: the Binance USDT coins (expected weak: costs killed the first version there).
- Long and short, at most one trade per day, flat every evening.

## Definitions (NY time)
- Asian range: bars from `asia_start` 20:00 (previous evening) to 00:00; ≥ 50 % of bars present. Height = high − low.
- ATR(14) = RMA of session-day true range, previous days only.
- Sweep window [`win_start`, `win_end`) = 02:00–05:00. Entry-signal window [`win_start`, `mss_end`) = 02:00–07:00.

## Long trigger (evaluated at each bar close t in the entry-signal window)
- skip the day if `range_max_atr` > 0 and height > `range_max_atr` × ATR(14)
- some bar in the sweep window traded **below the Asian low** (sweep)
- k = the bar that made the lowest low since `win_start` (up to t); swing high = highest high of the `mss_lookback`
  bars before k
- t comes after k and **close(t) > swing high** (market-structure shift)
- optional `trend_ma` > 0: previous session close > SMA(`trend_ma`) of session closes
- first qualifying bar of the day only; enter at the open of bar t+1.

## Short trigger
Mirror image: sweep above the Asian high; swing low = lowest low of the `mss_lookback` bars before the bar that made
the highest high since `win_start`; close(t) < swing low; optional previous close < SMA.

## Exits (unchanged from AMD)
- Stop (intrabar, always active): sweep low − `stop_buf` × height (long) / sweep high + `stop_buf` × height (short).
- Targets (limits, fill at the limit), risk = |entry − stop|: `split` = half at the opposite side of the Asian range,
  half at `target_r` × risk; `range` = all at the opposite side; `r` = all at `target_r` × risk. Stop not moved.
  If the entry is already beyond the range target, that part exits at the entry price.
- Session exit at the open of the first bar at/after `exit_hour` 16:00. Stop assumed before target in the same bar.

## Parameters
| name | meaning | description's value | range | step |
|---|---|---|---|---|
| mss_lookback | bars before the sweep extreme that define the swing point | 4 ("last swing high") | 2 – 12 | 1 |
| mss_end | latest hour (NY) the shift may close | 7 ("around 07:00") | 5 – 10 | 1 |
| range_max_atr | max Asian range in daily ATRs (0 = off) | 0.5 | 0 – 1.5 | 0.25 |
| stop_buf | stop beyond the sweep extreme, × range height | 0.1 ("just below") | 0 – 0.5 | 0.1 |
| target_mode | profit taking | split | split / range / r | – |
| target_r | runner target, risk multiples | 2.5 ("2–3x") | 1 – 5 | 0.5 |
| trend_ma | optional daily trend filter (0 = off) | 0 | 0, 50, 100, 200 | – |

Fixed (from the description): asia_start 20, win_start 2, win_end 5, exit_hour 16, sides both.
Grid ≈ 300k sets (7 parameters, more than the usual 5: the MSS needs two of its own while all AMD exits stay
searchable, so results can be compared with strategies/AMD).

## Setup
- In-sample 2011-01-01 → 2021-12-31; out-of-sample 2022-01-01 → 2026-11-13 (same split as AMD).
- 10,000 USD, 100 % of equity notional, no leverage.
- EURUSD costs ~1 pip round trip (0.005 % slippage on entry/stop/session fills, no fee); crypto 0.10 % + 0.05 %.

## Assumptions
- Swing point = extreme of the N bars before the sweep extreme (an N-bar "last swing high"), not a confirmed
  fractal pivot: a fractal needs bars after the pivot, which would delay or leak; the N-bar form is causal.
- The sweep extreme keeps updating until `mss_end` (a deeper low after 05:00 resets the swing point), but the
  first breach of the Asian range must happen inside 02:00–05:00.
- The midnight-open condition of the first version is dropped: the MSS replaces the "close back inside" confirmation.
- Everything else (costs, sizing, stop, targets, session exit, data) identical to strategies/AMD.

## Open questions
- none (user asked for "a market-structure shift entry"; details above are defaults, logged)
