# Training and validation

Run by hand from the project root; nothing on the site calls these. Each needs `mlb_data.db` (or `DB_PATH`) and
writes only to `training/output/` or `training/cache/`, except where its own header says otherwise. The header
also says what was rerun.

| Model | Script | Target | How it is tested |
|---|---|---|---|
| Stuff+ | `stuff_plus.py` | run value of each pitch (`delta_run_exp`) | pitchers and seasons the model has not seen |
| Location+ v3 | `location_plus.py` | chance of each pitch outcome, priced by count | same and next season walk rate and xFIP, year to year, split-half (in-sample) |
| Deception+ v2b | `deception_plus.py` | pitcher-season average run value per pitch | held-out pitchers: xFIP and ERA, next-season xFIP, year to year |
| All four | `compare_with_stats.py` | none | what each score adds to K-BB% and xFIP about next season |
| Tunneling+ | `validate_tunneling.py` | none (a formula, not fitted) | year to year, same and next season xFIP and whiff rate |
