# Boot watch (email when the app has trouble starting)

`api/boot_watch.py` sends an email, through the same Resend sender as the morning visit email, when:
- the last run stopped without shutting down cleanly (a crash, or being killed for running out of memory);
- the warm-up that fills the caches had a step fail (`warmup._warm` returns the failed phases);
- the warm-up has not finished 30 minutes after the app started.

At most one email every 30 minutes. It covers every start, not just the 4 AM run: deploys, crashes and the
nightly restart. Whether the last run exited cleanly is kept in `boot_watch.json` next to the database
(written clean at shutdown and before the nightly restart for the rebuild, unclean at startup).

Nothing is sent unless `RESEND_API_KEY` and `VISITS_EMAIL_TO` are set, and nothing runs with `SKIP_WARMUP=1`.

To unplug: delete `api/boot_watch.py` and the lines marked `boot watch` in `api/main.py`, `api/warmup.py` and
`api/pull.py`, then `tests/test_boot_watch.py`.
