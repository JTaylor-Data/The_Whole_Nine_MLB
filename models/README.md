# models/

The trained models. The `.txt` files are LightGBM's own format; `.gitattributes` marks them as binary.

| Files | What |
|---|---|
| `stuff_plus_v4_lgbm.txt`, `..._meta.json` | Stuff+ v4 (live) |
| `stuff_plus_v3_lgbm.txt`, `..._meta.json` | Stuff+ v3, kept as the way back: set `STUFF_ACTIVE_VERSION` in `analytics/stuff_model.py` |
| `location_plus_v3_*.txt`, `location_plus_v3_meta.json` | Location+ v3 (live): one model per outcome |
| `deception_plus_v2b_fold*_rep*.txt`, `deception_plus_v2b_meta.json` | Deception+ v2b (live): 15 models, averaged. The only copy |
| `deception_plus_v2_meta.json` | Read when v2b's details are missing |
| `tunneling_v1_pitchers_<season>.json` | Saved results of the first Tunneling+, shown by the 3D viewer |

Tunneling+ (live) has no trained model; it is worked out in `analytics/tunneling_pair_composite.py`.
Older models are in the local `Archive/models_archive/`.
