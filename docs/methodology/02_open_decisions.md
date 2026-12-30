# Open decisions

What still needs the owner's judgment. Settled items, and the full notes behind the ones below, are in
[archive/open_decisions_log_2026-10.md](archive/open_decisions_log_2026-10.md) under the code in brackets.

## Before the 2027 season

**Stuff+ and Location+ have never seen "2027"** (ND-01). Both use the season as an input and were trained through
2026, so 2027 is an unknown season to them. Tested for Stuff+ on 2023 to 2025 with models trained only on earlier
seasons: leaving the season unknown tracked same-season xFIP best (r = -0.25, against -0.19 when the new season was
passed off as the latest known one and -0.21 with no season input at all). Nothing needs to change on Opening Day;
train both again after the season. Deception+ and Tunneling+ do not use the season.

**2027's wOBA weights.** `WOBA_WEIGHTS` in `analytics/splits.py` has no 2027 row, so the site uses 2026's until one
is added. Add it once MLB's numbers settle.

## Models

**Stuff+ v5 on pitchers and seasons it never saw** (ND-09, ND-10, ND-11). It tracks next season's xFIP at -0.35 on
pitchers it trained on (the target was -0.30 or better), but at -0.13 to -0.23 on ones it did not. K-BB% does better in
every one of those tests, though Stuff+ still adds to it. Not run: retraining with other random seeds, and the test of
whether it recognizes individual pitchers.

**Deception+ v2b's added value over last season's xFIP** (DEC-V2-03) is above zero in every pair of years, but only
barely: the lower ends of the intervals are almost zero.

## Features

**The 3D tunneling viewer** (ND-07) works at `/tunnel3d.html`, but no menu links to it and it shows the first
Tunneling+, not the live one. Finish it or remove it.
