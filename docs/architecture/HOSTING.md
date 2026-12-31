# Hosting Guide

## Platform: Fly.io

The app deploys to [Fly.io](https://fly.io) using `fly.toml` and the repo's `Dockerfile`.
Full steps are in `deploy/FLY_DEPLOY.md`.

- App config (region `yyz`, 1 shared CPU, 1 GB RAM, one volume at `/data`): `fly.toml`
- `DB_PATH=/data/mlb_data.db` is set in `fly.toml [env]` (the season phase comes from the clock, not a setting)
- `ADMIN_TOKEN` is a Fly secret, never in `fly.toml`
- The machine stays running; the daily refresh runs at 04:00 America/Toronto

---

## How Updates Work After Hosting

`fly deploy` rebuilds and replaces the machine. The volume keeps `mlb_data.db` across deploys.
The 04:00 Toronto scheduler keeps data current, so nothing needs to be triggered by hand.

---

## Backups and restoring

There are two copies: Fly's daily snapshots of the volume (kept five days), and the one on the laptop made by
`py tools/maintenance/fetch_live_db.py` (`Desktop\mlb_data_live_copy\mlb_data.db`). Neither restore has been
tried on the live app yet. Do it outside the 04:00 refresh.

**From a Fly snapshot** (a new volume, then a new machine on it):

```bash
fly volumes list -a thewholenine
fly volumes snapshots list <old-volume-id>
fly volumes create mlb_data --snapshot-id <snapshot-id> --size 15 --region yyz -a thewholenine
fly machine list -a thewholenine
fly machine clone <old-machine-id> --attach-volume <new-volume-id>:/data -a thewholenine
fly machine destroy <old-machine-id> --force -a thewholenine
```

Keep the old volume until the site has been checked, then `fly volumes destroy <old-volume-id>`.

**From the laptop copy** (PowerShell, from the Desktop; needs room on `/data` for a second database):

```bash
fly ssh sftp put mlb_data_live_copy\mlb_data.db /data/mlb_data.db.restore -a thewholenine
fly ssh console -a thewholenine -C "sh -c 'cd /data && chown 1000:1000 mlb_data.db.restore && rm -f mlb_data.db-wal mlb_data.db-shm && mv mlb_data.db.restore mlb_data.db'"
fly apps restart thewholenine
```

The next 04:00 refresh fetches the game days the copy does not have. Visit counts since the copy are lost.

---

## Environment Variables

| Variable | Required | Default | Purpose |
|---|---|---|---|
| `DB_PATH` | On the server | `mlb_data.db` in the folder the app is started from | Path to the SQLite database (`fly.toml` sets `/data/mlb_data.db`) |
| `ADMIN_TOKEN` | For admin actions | (unset: every admin request is refused) | Secures the admin data-pull and cache endpoints |
| `HEARTBEAT_URL` | No | (unset: nothing is sent) | Address pinged when a night's update finishes, for an outside alarm |

---

## Local Dev

```bash
python -m uvicorn api.main:app --port 8010
```

No env vars needed: the database defaults to `mlb_data.db` in the repo root, and admin endpoints refuse every request until `ADMIN_TOKEN` is set. Set `SKIP_WARMUP=1` to stop the app pulling new data.

---

## Files That Don't Go to the Host

`.gitignore` and `.dockerignore` already exclude:
- `mlb_data.db` — lives on the Fly volume, not in git
- `Archive/` and most of `diagnostics/` — not needed at runtime (see `.dockerignore`)
- `__pycache__/`, `*.pyc`

---

## Alternative: Railway

Railway is a similar Docker-friendly platform. It works with this codebase too — add a
persistent volume at `/data`, set `DB_PATH=/data/mlb_data.db`, and use `./start.sh` as the
start command. Configure through Railway's dashboard.
