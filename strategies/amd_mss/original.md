# AMD idea with a market-structure-shift entry

Same idea as strategies/AMD (ICT "Power of 3": Asian accumulation, London manipulation, New York
distribution), but the first version entered on the first candle that closed back inside the Asian
range, and that didn't work (no robust edge on EURUSD, see strategies/AMD/summary.md).

ICT traders usually don't enter on the first close back inside. They wait for a
**market-structure shift (MSS)** after the stop hunt:

1. Mark the Asian range (20:00 – 00:00 New York time) on 15-minute candles.
2. Between 02:00 and 05:00 (London open) price runs the stops below the Asian low (or above the high).
3. Wait until price breaks the structure the other way: for a long, a candle **closes above the last
   swing high that was made before the sweep low** (the lower high on the way down). For a short,
   the mirror image: a close below the last swing low before the sweep high.
   The shift may come a bit later than 05:00, but not too late in the morning (around 07:00 NY).
4. Enter at the next candle. Stop just below the sweep low (above the sweep high for shorts).
5. Targets as before: half at the other side of the Asian range, the rest at 2–3x the risk.
   Close everything at 16:00 New York time. One trade per day.

Keep the same filters as before: skip days with a wide Asian range (more than about half the daily
ATR), optional daily trend filter.

Market: EURUSD like the first version (gold and NQ futures aren't in the data). Big coins can be
screened again, though costs killed the first version there.
