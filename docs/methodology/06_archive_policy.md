# Where old files go

Git keeps every version of every file, so nothing has to stay in the project only as a record.

| What | Where it goes |
|---|---|
| Code nothing uses any more | Removed. Worth keeping within reach: a copy in the local `Archive/` folder |
| A replaced model | Its files move to the local `Archive/models_archive/`. The version before the live one stays in `models/` while it is the way back (Stuff+ v3) |
| A guide that describes how something used to be | `docs/methodology/archive/`, with the date in its name |
| Large files that can be rebuilt | Never committed; add them to `.gitignore` |

`Archive/` is on the owner's laptop only (git ignores it, apart from its README and `MOVED_FILES.csv`, the record of
the moves made in October 2026). It holds the training scripts, which still import from `analytics/`: some functions
there say in a comment that only training uses them.

## Before removing a file

1. `python tools/maintenance/check_archive_hygiene.py` lists tracked files that nothing mentions. They are only
   candidates: guides and tools run by hand can be on the list too.
2. Search for the name yourself, including names built in code (`f"stuff_plus_v5_{season}.parquet"`).
3. `diagnostics/deception_v2/` and `diagnostics/location_v3/` are read by the live app. Leave them where they are.
4. Run the tests. `tests/test_no_archive_refs.py` fails if live code points into the archive.
