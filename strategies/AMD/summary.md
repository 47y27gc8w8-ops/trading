# AMD: optimization summary

Updated 2026-11-28T10:23:35Z · backtest.py version `d9c2f7124b` · 19,012 parameter sets tested with this version (19,012 rows in results.csv in total) · last run ended: see base optimization.log

## Setup

- Data: EURUSD (crypto, 15min bars)
- In-sample (tuning): 2011-01-01 → 2022-01-01; out-of-sample (validation only): 2022-01-01 → 2026-11-13
- Capital 10,000 USD, 100% of equity per trade, long only
- Fees 0.1% per side, slippage 0.05% per fill. An 'unusually bad trade' loses more than 2.0% of equity and more than 2.0× the median losing trade.
- Ranking uses in-sample results only. A variant is recommended only if it is profitable in-sample AND out-of-sample, has ≥ 20 in-sample and ≥ 5 out-of-sample trades, its out-of-sample return per year reaches ≥ 25% of the in-sample one, and ≥ 60% of its one-step parameter neighbours are profitable too.

## Recommended variants

No variant passed all checks yet. See optimization.log for why candidates were rejected.

## Pareto front (no other eligible set has both more in-sample profit and a smaller in-sample drawdown)

| iter | params | IS net | IS %/yr | IS max DD % | IS win % | OOS net | OOS %/yr | OOS max DD % | OOS eff. | trades IS/OOS | robust |
|---|---|---|---|---|---|---|---|---|---|---|---|
| 5426 | `{"asia_start": 20, "exit_hour": 16, "range_max_atr": 0.2, "sides": "both", "stop_buf": 0.5, "target_mode": "r", "target_r": 3.5, "trend_ma": 50, "win_end": 5, "win_start": 2}` | 70.13 | 0.1 | -3.9 | 34.2 | 875.37 | 1.7 | -1.4 | 29.00 | 240/89 | 0.38 |
| 5425 | `{"asia_start": 20, "exit_hour": 16, "range_max_atr": 0.2, "sides": "both", "stop_buf": 0.5, "target_mode": "r", "target_r": 2.5, "trend_ma": 50, "win_end": 5, "win_start": 2}` | 41.13 | 0.0 | -3.8 | 35.0 | 746.08 | 1.5 | -1.3 | 37.25 | 240/89 | 0.38 |
| 5428 | `{"asia_start": 20, "exit_hour": 16, "range_max_atr": 0.2, "sides": "both", "stop_buf": 0.5, "target_mode": "r", "target_r": 3.0, "trend_ma": 50, "win_end": 5, "win_start": 2}` | 13.52 | 0.0 | -3.7 | 34.6 | 845.21 | 1.7 | -1.3 | 168.00 | 240/89 | 0.38 |
| 626 | `{"asia_start": 20, "exit_hour": 16, "range_max_atr": 0.2, "sides": "both", "stop_buf": 0.0, "target_mode": "r", "target_r": 1.0, "trend_ma": 0, "win_end": 5, "win_start": 2}` | 13.07 | 0.0 | -2.3 | 49.0 | 228.22 | 0.5 | -0.9 | 47.00 | 394/139 | 0.00 |

## Screening: where does the strategy work? (in-sample ranking)

14 of 60 symbols had enough history. Ranked by how much of the sampled parameter space is profitable in-sample (a strategy that only works for one lucky setting on a symbol ranks low). OOS columns are shown for information and were not used for the ranking.

| # | symbol | profitable sets IS | median IS %/yr | best IS %/yr | buy&hold IS %/yr | default IS %/yr | default OOS %/yr | sets passing all gates |
|---|---|---|---|---|---|---|---|---|
| 1 | ETHUSDT | 39% | -0.5 | 10.5 | 61.9 | -4.2 | -18.4 | 0 |
| 2 | VETUSDT | 23% | -6.2 | 11.8 | 180.0 | -11.5 | -12.9 | 0 |
| 3 | BNBUSDT | 7% | -13.4 | 3.3 | 169.8 | -14.1 | -15.1 | 0 |
| 4 | TRXUSDT | 5% | -5.8 | 14.1 | 50.4 | -12.5 | -18.8 | 0 |
| 5 | DASHUSDT | 2% | -10.9 | 1.9 | 37.5 | -36.8 | -18.1 | 0 |
| 6 | ATOMUSDT | 2% | -16.7 | 3.5 | 201.8 | -20.2 | -24.3 | 0 |
| 7 | LTCUSDT | 2% | -18.5 | 0.1 | 20.4 | -28.3 | -23.5 | 0 |
| 8 | ZECUSDT | 2% | -20.4 | 1.0 | 87.0 | -12.4 | -18.8 | 0 |
| 9 | XRPUSDT | 0% | -15.5 | n/a | 29.1 | -16.0 | -12.2 | 0 |
| 10 | ADAUSDT | 0% | -15.9 | n/a | 148.2 | -16.9 | -18.6 | 0 |
| 11 | BTCUSDT | 0% | -17.2 | n/a | 59.3 | -21.4 | -17.5 | 0 |
| 12 | XLMUSDT | 0% | -19.0 | n/a | 30.7 | -17.2 | -16.7 | 0 |
| 13 | LINKUSDT | 0% | -21.7 | n/a | 144.0 | -34.0 | -15.2 | 0 |
| 14 | ETCUSDT | 0% | -24.1 | n/a | 87.5 | -30.3 | -15.2 | 0 |

## Results by symbol / basket

Each row is a separate optimization (symbols/<tag>/). Conservative %/yr = the lower of in-sample and out-of-sample.

| symbols | profile | file | IS %/yr | OOS %/yr | conservative %/yr | worst max DD % | win % IS | trades IS/OOS |
|---|---|---|---|---|---|---|---|---|
| broad | none passed | | | | | | | |


## Analyst notes

<!-- analyst-notes:start -->
**Verdict (2026-11-28): no tradable edge found. Don't paper-trade AMD in this form.**

- Setup line above is generic: for EURUSD the backtest really charged ~1 pip per round trip (COSTS override: no fee,
  0.005 % slippage on entry/stop/session fills, limit targets at their price) and traded **long and short**.
- EURUSD, the whole grid (19,012 sets: ATR range filter, stop buffer, split/range/R targets, runner R, trend filter):
  nothing is profitable in-sample, out-of-sample *and* robust. The best in-sample sets earn ~0.0–0.1 %/yr over
  2011–2021 (e.g. range ≤ 0.2 ATR, stop buffer 0.5 range, all at 2.5–3.5 R, SMA50 filter: 240 trades, max DD −3.9 %).
  Their 2022–2026 result (+1.5–1.7 %/yr, DD −1.4 %) looks better than in-sample, but only 38 % of their one-step
  neighbours are profitable (60 % required): an isolated corner of the grid, not a stable edge. With the
  description's own values the strategy loses 1 %/yr in-sample.
- Only very narrow Asian ranges (≤ 0.2 daily ATR) come close to break-even, which is in the spirit of the idea
  ("real accumulation"), but they leave ~22 trades a year and the effect is far too small to survive costs reliably.
- Crypto: the session framework does not transfer. 14 coins had enough history; all lose with the defaults
  (BTC −21 %/yr), costs of 0.3 % per round trip dwarf the typical intraday sweep. Ranking persistence: NOT persistent
  (rank correlation −0.05), so no coin can be targeted. Broad basket converged after 901 sets with no profitable set.
- This matches the only independent test found during research (Judas swing ≈ coin flip on 18 years of gold).
- If the idea is pursued further, it needs a different rule, not tuning: e.g. confirmation by a market-structure
  shift / fair-value gap (the ICT "entry model"), a higher-timeframe bias other than an SMA, or other markets
  (gold, NQ) that aren't in the project data. Those are new strategies to test separately.
<!-- analyst-notes:end -->

---

Searching 19,012 parameter sets means some will look good by luck. The out-of-sample gate and the neighbour check reduce that risk but don't remove it. Backtest results don't guarantee future performance: fees, slippage, liquidity, taxes and market behaviour can all differ in live trading.
