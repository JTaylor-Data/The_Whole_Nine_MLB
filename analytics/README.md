# analytics/

The calculations: statistics, percentiles and model scores. Nothing here knows about web pages; `api/routers/` calls it.

## The four models

| Model | File |
|---|---|
| Stuff+ v4 | `stuff_model.py`, inputs built in `stuff_features.py` and `spin_physics.py` |
| Location+ v3 | `location_v3_model.py`, inputs from `location_features.py` |
| Tunneling+ | `tunneling_pair_composite.py`, pitch flight in `tunneling_features.py` |
| Deception+ v2b | Scored by `tools/maintenance/rescore_models.py`, read by `api/routers/deception_report.py` |

`tunneling_model.py` keeps the few flight-path functions the 3D viewer needs. `score_parquet_cache.py` finds and reads
the saved scores. Functions marked "training only" are used by the training scripts in the local `Archive/`.

## Everything else

| Subject | Files |
|---|---|
| Player page | `player_page.py`, `ages.py`, `player_body.py`, `archetypes.py`, `similarity.py` |
| Percentiles | `percentiles.py`, `percentile_cache.py` (saved pools), `qualified_players.py` |
| Rates and splits | `metrics.py`, `splits.py` |
| Games | `boxscore.py`, `wpa.py` |
| Teams | `standings.py`, `playoffs.py`, `strength_of_schedule.py`, `team_card.py` |
| Prospects | `prospect_performance.py` |
