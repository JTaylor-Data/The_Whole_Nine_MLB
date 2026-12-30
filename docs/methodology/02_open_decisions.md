# Open decisions

What still needs the owner's judgment. Settled items, and the full notes behind the ones below, are in
[archive/open_decisions_log_2026-10.md](archive/open_decisions_log_2026-10.md) under the code in brackets.

## Before the 2027 season

**Stuff+ and Location+ have never seen "2027"** (ND-01). Both use the season as an input and were trained through
2026. LightGBM treats an unknown season as a missing value, which is not a choice anyone made. Options: retrain both
with 2026 data each winter, or score a new season as the latest known one (Location+ already does something like this
for 2020, which it was not trained on). Deception+ and Tunneling+ do not use the season.

**2027's wOBA weights.** `WOBA_WEIGHTS` in `analytics/splits.py` has no 2027 row, so the site uses 2026's until one
is added. Add it once MLB's numbers settle.

## Models

**Hitter archetypes use the wrong denominator.** Their xBA and xSLG (`analytics/percentiles.py`) are divided by plate
appearances instead of at-bats, which gives 44 of 1,006 hitters the wrong label.

**Stuff+ v4 missed one of its own targets** (ND-09, ND-11). It was meant to track next season's xFIP at -0.30 or
better and reached -0.225. It was accepted as provisional. Never run for v4: year-to-year stability on pitchers left
out of training, retraining with other random seeds, and the test of whether it recognizes individual pitchers.

**Deception+ v2b's added value over last season's xFIP** (DEC-V2-03) is positive in every pair of years, but no
confidence interval was worked out, and one pair is close to zero.

## Features

**The 3D tunneling viewer** (ND-07) works at `/tunnel3d.html`, but no menu links to it and it shows the first
Tunneling+, not the live one. Finish it or remove it.
