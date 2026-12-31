# MLB Dashboard — Models Reference

What each live model is, how it was trained and how it was checked.

---

## Live Models Summary

| Model | Version | Status | Min Pitches |
|---|---|---|---|
| Stuff+ | v5 | ACTIVE | None (EB shrinkage) |
| Location+ | v3 | ACTIVE | 300 |
| Deception+ | v2b | ACTIVE | 300 |
| Tunneling+ | pair composite | live | 100 per pitch type |

Live versions: `STUFF_ACTIVE_VERSION` (`analytics/stuff_model.py`), `LOCATION_ACTIVE_VERSION`
(`analytics/location_v3_model.py`), `DECEPTION_ACTIVE_VERSION` (`config/model_policy.py`).

**Reading the figures.** "In-sample" means measured on pitches or pitchers the model also trained on, which flatters it.
"Held-out" means the model that scored a pitcher never saw him.

---

## Next to plain K-BB%

Correlation with next season's xFIP, 2021 to 2025, pitchers with 30+ innings in both seasons (about 1,590 pairs).
"Adds" is what is left of the correlation once K-BB% and this season's xFIP are accounted for; below zero is useful.
From `training/compare_with_stats.py`, December 2026.

| | Next-season xFIP r | Adds | 95% range |
|---|---|---|---|
| K-BB% | −0.43 | | |
| Stuff+ (seasons it trained on) | −0.38 | −0.20 | −0.25 to −0.15 |
| Stuff+ (2023 to 2025, trained only on earlier seasons) | −0.17 | −0.10 | −0.15 to −0.06 |
| Location+ | −0.05 | +0.08 | +0.03 to +0.14 |
| Tunneling+ | −0.16 | −0.03 | −0.09 to +0.02 |
| Deception+ | −0.10 | −0.05 | −0.11 to 0.00 |

K-BB% alone beats every score. Stuff+ is the only one that clearly adds to it. The unseen-seasons row counts pitchers
with 100+ pitches, so its K-BB% figure is lower too (−0.25).

---

## Stuff+ v5

v4 with its horizontal approach angle corrected (it was solved from the wrong distance) and trained again on the same
seasons, inputs and settings with `training/stuff_plus.py`. Pitcher scores correlate 0.99 with v4's; the average move is
half a point and the largest is 3.6 (pitchers with 200+ pitches).

**Algorithm:** LightGBM ensemble  
**Trained:** 2026-12-30  
**Training data:** 2016–2026 without 2020, 7,027,427 pitches  
**Features (16):** release_speed, effective_speed, release_spin_rate, spin_axis, hb, ivb, vaa_residual, velo_sep_vs_primary_fb, hb_sep_vs_primary_fb, ivb_sep_vs_primary_fb, axis_differential, haa_residual + pitch_type, p_throws, stand, season (categorical)  
**Unit:** pitcher-pitch-type. 100 is the season's average pitch and 10 points is one SD of the per-pitch predictions, all pitch types pooled  
**Small samples:** Empirical Bayes shrinkage toward that pitch type's league mean (no hard minimum)  
**Inference:** `analytics/stuff_model.py` → `compute_stuff_plus()`

### Validation

In-sample (2016-2026, pitchers with 300+ pitches):

| Metric | Value | Threshold | Pass? |
|---|---|---|---|
| Split-half SB @100p (2025) | 0.983 | ≥0.98 | ✓ |
| YoY pooled r | 0.815 | ≥0.75 | ✓ |
| Same-season xFIP r | −0.448 | ≤−0.35 | ✓ |
| Next-season xFIP r (1,953 pairs from 2021) | −0.354 | ≤−0.30 | ✓ |

Held-out (`training/stuff_plus.py validate`, 100+ pitches, with fewer and larger training steps than the live model):

| Left out of training | Same-season xFIP r | Next-season xFIP r | K-BB%, next season |
|---|---|---|---|
| A fifth of all pitchers | −0.265 | −0.132 | −0.251 |
| 2023 and later, tested on 2023 | −0.308 | −0.191 | −0.271 |
| 2024 and later, tested on 2024 | −0.334 | −0.226 | −0.280 |
| 2025 and later, tested on 2025 | −0.313 | −0.132 | −0.214 |

The score of a pitcher the model never saw correlates 0.81 from one year to the next (851 pairs), the same as in-sample.
A new season is an unknown category to the model until it is trained again; these tests score 2023 to 2025 that way.

---

## Location+ v3

**Algorithm:** five LightGBM models, one per outcome: swing, called strike, whiff, foul, and the kind of ball in play  
**Trained:** 2026-10-02  
**Training data:** 2015–2026 (excluding 2020)  
**Features:** plate_x, plate_z, balls, strikes, pitch_type, stand, season  
**Unit:** pitcher-season (mean=100, sd=10 across the season's qualified pitchers)  
**Min pitches:** 300 (hard cutoff for qualification)  
**Inference:** `analytics/location_v3_model.py` → `_score_season()`

### Validation

In-sample unless marked:

| Metric | Value | Threshold | Pass? |
|---|---|---|---|
| YoY pooled r | 0.659 | ≥0.55 | ✓ |
| YoY r, held-out pitchers (987 pairs, ablation run) | 0.586 | none set | |
| Split-half SB @300p | 0.81 | ≥0.75 | ✓ |
| v2→v3 correlation | 0.886 | ≥0.80 | ✓ |
| Same-season BB% r | −0.685 | ≤−0.50 | ✓ |
| Same-season xFIP r | −0.332 | ≤−0.25 | ✓ |

---

## Deception+ v2b

**Algorithm:** LightGBM cross-validated ensemble (3 repeats × 5 folds = 15 models)  
**Created:** 2026-10-04  
**Features (4):** release_pos_x_as, release_pos_z, release_extension, arm_angle  
**Season dropped from v2:** Pre-registered rule — inconclusive season effect → drop  
**Unit:** pitcher-season (scaled to mean=100, sd=10 within each season; 300 usable pitches minimum)  
**Fold assignment:** pitcher_id mod 5 (pitcher-level CV, no data leakage)  
**EB shrinkage K:** 300  
**Scored seasons:** 2021–2026  
**Scoring:** `rescore_deception` in `tools/maintenance/rescore_models.py`, weekly in season

### Validation

Held-out (2021-2026):

| Metric | Value | Threshold | Pass? |
|---|---|---|---|
| YoY pooled r | 0.70 | ≥0.30 | ✓ |
| Same-season xFIP r | −0.09 | below 0 | ✓ |
| Next-season xFIP r | −0.08 | ≤−0.20 | ✗ |

Status: limited evidence. It says little about results.

**Note:** Deception+ measures arm-slot disguise (release position + extension + arm angle). It does NOT capture delivery timing — that is a separate research direction (video-based, not yet scaled).

---

## Tunneling+

**Status:** live. A hand-built score of each pair of a pitcher's pitch types (`analytics/tunneling_pair_composite.py`), averaged over his pairs. It needs two pitch types thrown 100+ times each. Every page shows this number (`_tunneling_plus_season` in `api/routers/players.py`). The older five-classifier model was deleted on 2026-12-28. See `10_tunneling_pair_composite.md`.

Validation (2021-2026, 2,244 pitcher-seasons, measured 2026-10-28): next-season xFIP r = −0.15, next-season ERA r = −0.07.
The formula has no fitted model, but its parts and signs were chosen on these seasons, so this is not a held-out test.

The `tunneling_plus` column in `pitcher_model_scores` holds old scores or NULL; no page reads it.

---

## Scoring Pipeline

Scores are saved as files, not in the database:

| Model | Saved as |
|---|---|
| Stuff+, Location+ | per-pitch predictions, `parquets/<model>_<season>.parquet`, and the pitcher scores made from them, `<model>_scores_<season>.parquet` |
| Deception+ | `diagnostics/deception_v2/deception_v2b_scores.parquet`, plus one file per rescored season in `parquets/` |
| Tunneling+ | `parquets/tunneling_pairs_v2_<season>.parquet` and `tunneling_totals_<season>.parquet` |

`tools/maintenance/rescore_models.py` writes the first three: in the Sunday 4 AM refresh and once when the regular season ends
(`api/pull.py`), or by hand after a retrain (`--force` for finished seasons). `tools/precompute_tunneling_pairs.py`
writes Tunneling+ when new pitches arrive. On the server new files go next to the database and win over the deployed
ones. Pages read only the small `_scores_` tables. A table that is missing, or was made from another per-pitch file, is
made again on first use; after changing how scores are computed from predictions, delete the tables and run the
rescore to make them again.

Nothing writes or reads the `pitcher_model_scores` table any more.

---

## Model Policy

See `config/model_policy.py` for:
- `DECEPTION_ACTIVE_VERSION = "v2b"`
- `CURRENT_SEASON`, which follows the games on record (`config/season_calendar.py`)

Minimum pitch counts are in `config/qualifiers.py`.

---

## Known Outstanding Issues

1. **Stuff+ out of sample** — next-season xFIP r is −0.132 on held-out pitchers against −0.354 in-sample.
2. **Deception+** — missed its next-season xFIP bar.

---

## Deferred Decisions

See `02_open_decisions.md`.

---

## Document Hierarchy

1. This file: model specs and validation
2. `04_stuff_plus_v4_methodology.html`: Stuff+ v4 in detail
3. `10_tunneling_pair_composite.md`: Tunneling+ in detail
4. `02_open_decisions.md`: what is still undecided
5. `archive/`: earlier models, and the project log up to December 2026 (`handoff_log_2026-12.md`)
