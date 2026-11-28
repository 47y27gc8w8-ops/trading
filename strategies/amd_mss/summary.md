# amd_mss: optimization summary

Updated 2026-11-28T20:40:49Z · backtest.py version `a8c81fac68` · 781 parameter sets tested with this version (781 rows in results.csv in total) · last run ended: see base optimization.log

## Setup

- Data: EURUSD (crypto, 15min bars)
- In-sample (tuning): 2011-01-01 → 2022-01-01; out-of-sample (validation only): 2022-01-01 → 2026-11-13
- Capital 10,000 USD, 100% of equity per trade, long only
- Fees 0.1% per side, slippage 0.05% per fill. An 'unusually bad trade' loses more than 2.0% of equity and more than 2.0× the median losing trade.
- Ranking uses in-sample results only. A variant is recommended only if it is profitable in-sample AND out-of-sample, has ≥ 20 in-sample and ≥ 5 out-of-sample trades, its out-of-sample return per year reaches ≥ 25% of the in-sample one, and ≥ 60% of its one-step parameter neighbours are profitable too.

## Recommended variants

No variant passed all checks yet. See optimization.log for why candidates were rejected.

## Pareto front (no other eligible set has both more in-sample profit and a smaller in-sample drawdown)

No eligible parameter sets yet.

## Screening: where does the strategy work? (in-sample ranking)

14 of 60 symbols had enough history. Ranked by how much of the sampled parameter space is profitable in-sample (a strategy that only works for one lucky setting on a symbol ranks low). OOS columns are shown for information and were not used for the ranking.

| # | symbol | profitable sets IS | median IS %/yr | best IS %/yr | buy&hold IS %/yr | default IS %/yr | default OOS %/yr | sets passing all gates |
|---|---|---|---|---|---|---|---|---|
| 1 | DASHUSDT | 10% | -18.7 | 5.2 | 37.5 | -39.6 | -33.0 | 0 |
| 2 | ETHUSDT | 8% | -12.4 | 5.4 | 61.9 | -29.1 | -31.1 | 0 |
| 3 | LTCUSDT | 8% | -20.5 | 9.6 | 20.4 | -43.1 | -31.6 | 0 |
| 4 | BNBUSDT | 7% | -18.8 | 2.6 | 169.8 | -23.8 | -27.9 | 0 |
| 5 | ATOMUSDT | 5% | -20.0 | 9.3 | 201.8 | -31.1 | -29.1 | 0 |
| 6 | XLMUSDT | 3% | -22.7 | 1.2 | 30.7 | -25.8 | -26.8 | 0 |
| 7 | BTCUSDT | 2% | -19.1 | 2.6 | 59.3 | -35.9 | -32.5 | 0 |
| 8 | LINKUSDT | 2% | -23.4 | 1.4 | 144.0 | -46.2 | -34.2 | 0 |
| 9 | ADAUSDT | 2% | -24.3 | 0.6 | 148.2 | -33.2 | -29.6 | 0 |
| 10 | VETUSDT | 2% | -25.9 | 0.9 | 180.0 | -32.2 | -20.3 | 0 |
| 11 | ETCUSDT | 2% | -26.1 | 4.7 | 87.5 | -41.4 | -34.2 | 0 |
| 12 | TRXUSDT | 0% | -16.2 | n/a | 50.4 | -28.3 | -22.2 | 0 |
| 13 | XRPUSDT | 0% | -20.5 | n/a | 29.1 | -36.8 | -25.4 | 0 |
| 14 | ZECUSDT | 0% | -42.1 | n/a | 87.0 | -60.0 | -18.2 | 0 |

## Results by symbol / basket

Each row is a separate optimization (symbols/<tag>/). Conservative %/yr = the lower of in-sample and out-of-sample.

| symbols | profile | file | IS %/yr | OOS %/yr | conservative %/yr | worst max DD % | win % IS | trades IS/OOS |
|---|---|---|---|---|---|---|---|---|
| broad | none passed | | | | | | | |


## Analyst notes

<!-- analyst-notes:start -->
**Verdict (2026-11-28): the market-structure-shift entry is worse than the first AMD version. No tradable edge.**

- Setup line above is generic: for EURUSD the backtest charged ~1 pip per round trip and traded long and short
  (same costs, data and exits as strategies/AMD).
- EURUSD: 0 of 781 tested sets is profitable in-sample (2011–2021). Median −0.65 %/yr, best 1 % ≤ −0.09 %/yr, best
  −0.06 %/yr (a set that barely trades: shift must come before 05:00, range ≤ 0.25 ATR, SMA50 filter). The run
  "converged" after 781 sets because nothing ever became eligible, so only a slice of the ~300k grid was tested,
  but the random broad phase covered every parameter and the refinement around the best sets never crossed zero:
  there is no profitable region to find. Defaults: −0.98 %/yr in-sample, −1.02 %/yr out-of-sample.
- Compared with strategies/AMD (close back inside the range): AMD's best sets were around 0 %/yr in-sample with a
  non-robust +1.5 %/yr out-of-sample; MSS doesn't even reach 0. Waiting for the shift enters later and further from
  the sweep low, so the stop is wider and less of the move is left; the extra confirmation doesn't pay for that.
- Crypto: all 14 coins lose with the defaults (−24 to −43 %/yr); best basket set +2.2 %/yr in-sample but it failed
  the out-of-sample / robustness gates. Ranking persistence NOT persistent, so no coin can be targeted.
- Conclusion for both AMD versions on this data: the Asian-range / London-sweep pattern on EURUSD 15-min bars has no
  edge large enough to beat ~1 pip costs, with either confirmation. Don't paper-trade it.
<!-- analyst-notes:end -->

---

Searching 781 parameter sets means some will look good by luck. The out-of-sample gate and the neighbour check reduce that risk but don't remove it. Backtest results don't guarantee future performance: fees, slippage, liquidity, taxes and market behaviour can all differ in live trading.
