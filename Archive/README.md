Root-level dead files.
- x.db: an empty 4 KB SQLite file that was committed by accident (commit 274879e); nothing reads it. To restore, git mv it back to the project root.
See docs/methodology/06_archive_policy.md for the rules and MOVED_FILES.csv for the record of moves.
