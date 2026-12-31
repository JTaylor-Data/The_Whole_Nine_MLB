"""
FastAPI app: mounts the API routers plus the static frontend. Run from the
mlb_dashboard/ directory with:

    python -m uvicorn api.main:app --port 8010

(cwd on sys.path is what lets api/routers/*.py do `from analytics.metrics import ...`
etc. against the analytics/ package, same as the Streamlit pages did.)
"""
import logging
import sys
import threading
import time
from datetime import date
from pathlib import Path

import os

# Without this, log.info()/log.warning() calls across the app (pull.py,
# scheduler.py, warmup.py, etc.) never reach stdout - only bare log.error
# text makes it out, via Python's unconfigured-logging fallback, with no
# timestamp or logger name. This makes every level visible in the Fly log
# viewer.
logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s %(levelname)s %(name)s: %(message)s",
)

from fastapi import APIRouter, Depends, FastAPI, Request
from fastapi.concurrency import run_in_threadpool
from fastapi.exception_handlers import http_exception_handler
from fastapi.middleware.gzip import GZipMiddleware
from slowapi import Limiter, _rate_limit_exceeded_handler
from slowapi.errors import RateLimitExceeded
from slowapi.middleware import SlowAPIMiddleware
from fastapi.staticfiles import StaticFiles
from fastapi.responses import FileResponse, HTMLResponse, JSONResponse, RedirectResponse
from starlette.exceptions import HTTPException as StarletteHTTPException
from api import refresh_window

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from analytics import boxscore as _boxscore
from api import boot_watch, cache, pull, scheduler  # boot watch: unplug here
from api.auth import require_admin as _require_admin
from api.db import add_missing_columns, available_seasons, get_conn
from api.routers import (
    analysis, career, deception_report, heatmaps, hitzones, location_report, news, outings, players, playoffs,
    probable_pitchers, prospects, similar_players, splits, standings, stuff_model_report, team_card, top_performers,
    trends, tunneling_3d, tunneling_report,
)
from api.routers import roster_board  # roster board page - remove with its include_router line to unplug
from api import visits  # morning visit email - remove with its lines below to unplug
from api.routers import spring_games  # spring training Games tab - unplug with its include line below
from api.routers import winter_leagues  # offseason Games tab - see docs/architecture/winter_leagues.md to unplug
from api.routers import live_scores  # scores on the Games page - unplug with its include line below
from api.routers import home  # homepage clips and moves - unplug with its include line below
from api.warmup import _rss_mb, warm_cache_background
from config import season_calendar
from config.model_policy import CURRENT_SEASON

# API docs (/docs, /redoc, /openapi.json) are off unless ENABLE_API_DOCS=1,
# so production doesn't publish the full route map.
_DOCS = os.environ.get("ENABLE_API_DOCS", "") == "1"
app = FastAPI(
    title="MLB Dashboard API",
    docs_url="/docs" if _DOCS else None,
    redoc_url="/redoc" if _DOCS else None,
    openapi_url="/openapi.json" if _DOCS else None,
)
# Compress API JSON responses ≥1KB — leaderboard/player payloads can be
# 100KB+; gzip typically cuts that 5-10x on the wire.
app.add_middleware(GZipMiddleware, minimum_size=1000)


def _client_ip(request: Request) -> str:
    """The visitor's own IP, for rate limiting. Every request arrives through Fly's proxy, so
    request.client.host is the proxy. Fly-Client-IP is written by the proxy itself; X-Forwarded-For
    is not used because a visitor can send their own and the proxy only adds to it."""
    fly_ip = request.headers.get("fly-client-ip")
    if fly_ip:
        return fly_ip
    if request.client and request.client.host:
        return request.client.host
    return "127.0.0.1"


# Per-IP limit on everything. Admin routes get a tighter one below.
limiter = Limiter(key_func=_client_ip, default_limits=["240/minute"])
app.state.limiter = limiter
app.add_exception_handler(RateLimitExceeded, _rate_limit_exceeded_handler)
app.add_middleware(SlowAPIMiddleware)


@app.exception_handler(OverflowError)
def _id_too_large(request: Request, exc: OverflowError):
    """An id too long for SQLite's integers names nothing: a 404 on every route, not a 500."""
    if "SQLite INTEGER" not in str(exc):
        raise exc
    return JSONResponse({"detail": "Not Found"}, status_code=404)


def _log_memory():
    """One line an hour with the process's memory, to see how close the machine runs to its limit.
    Needs /proc, so it does nothing outside Linux."""
    while (mb := _rss_mb()) >= 0:
        logging.getLogger("memory").info("resident %.0f MB", mb)
        time.sleep(3600)


@app.on_event("startup")
def _refresh_on_startup():
    # Pulls fresh data AND warms the cache (not just the cache-only warm
    # this used to do) - see api/scheduler.py. Also arms the daily
    # 6 AM auto-refresh, so this is the only automatic trigger needed;
    # the nav's "Refresh data" button is now a manual fallback on top of it.
    boot_watch.start()  # boot watch: unplug here
    add_missing_columns()
    scheduler.start()
    visits.start()  # morning visit email - unplug here
    threading.Thread(target=_log_memory, daemon=True).start()


@app.on_event("shutdown")
def _note_clean_shutdown():
    boot_watch.clean_exit()  # boot watch: unplug here


admin_router = APIRouter(prefix="/api")


def _special_day(conn):
    """The Games tab's special header for today, if any. Opening Day only counts when games are scheduled."""
    day = season_calendar.special_day()
    if day == "opening_day" and not conn.execute(
            "SELECT 1 FROM schedule_games WHERE game_date = ? LIMIT 1", (date.today().isoformat(),)).fetchone():
        return None
    return day


@admin_router.get("/meta")
def get_meta(conn=Depends(get_conn)):
    row = conn.execute("SELECT MAX(game_date) FROM games").fetchone()
    sched_row = conn.execute("SELECT MAX(game_date) FROM schedule_games WHERE game_date <= ?",
                             (date.today().isoformat(),)).fetchone()
    seasons = available_seasons(conn)
    return {
        "latest_game_date": row[0] if row else None,
        "latest_schedule_date": sched_row[0] if sched_row else None,
        "available_seasons": seasons,
        "current_season": CURRENT_SEASON,
        # WINTER / SPRING / REGULAR_SEASON / POSTSEASON (config/season_calendar.py); the frontend's
        # banners, menu and Games tab key off these instead of dates of their own.
        "season_phase": season_calendar.phase(),
        "season_started": season_calendar.season_started(),
        "pages": season_calendar.pages(),
        "special_day": _special_day(conn),
        # When the last data pull completed (unix seconds), whether or not it
        # found anything new - lets the nav tell visitors the site is being
        # kept up to date even in the offseason. None if unknown.
        "last_pull_at": pull.last_pull_finished_at(),
    }


@admin_router.post("/admin/refresh-cache")
@limiter.limit("10/minute")
def refresh_cache(request: Request, _=Depends(_require_admin)):
    """Cache-only refresh - use when you've re-run the pull scripts yourself
    and just want the app to pick up what's already on disk."""
    cache.clear_all()
    _boxscore.clear_cache()
    warm_cache_background()
    return {"status": "ok"}


@admin_router.post("/admin/pull-data")
@limiter.limit("10/minute")
def pull_data(request: Request, _=Depends(_require_admin)):
    """The nav's "Refresh data" button - actually fetches new Statcast/
    schedule data (not just cache invalidation), then re-warms the cache.
    Runs in the background; poll /api/admin/pull-status for progress."""
    started = pull.start_pull()
    return {"started": started, "status": pull.get_status()}


@admin_router.get("/admin/pull-status")
@limiter.limit("10/minute")
def pull_status(request: Request, _=Depends(_require_admin)):
    return pull.get_status()


@admin_router.get("/admin/cache-stats")
@limiter.limit("10/minute")
def cache_stats(request: Request, _=Depends(_require_admin)):
    """Internal: report cache entry counts per registered function.
    Disabled externally by ADMIN_TOKEN when set (same as other admin endpoints)."""
    import time as _time
    stats = []
    for fn in cache._registry:
        store = dict(fn.store)
        now = _time.monotonic()
        live = sum(1 for _, exp in store.values() if now < exp)
        stats.append({
            "function": fn.__name__,
            "total_entries": len(store),
            "live_entries": live,
            "expired_entries": len(store) - live,
        })
    return {"caches": stats, "total_registered": len(cache._registry)}


app.include_router(admin_router)
app.include_router(players.router)
app.include_router(outings.router)
app.include_router(standings.router)
app.include_router(top_performers.router)
app.include_router(prospects.router)
app.include_router(splits.router)
app.include_router(analysis.router)
app.include_router(stuff_model_report.router)
app.include_router(tunneling_report.router)
app.include_router(tunneling_3d.router)
app.include_router(deception_report.router)
app.include_router(location_report.router)
app.include_router(team_card.router)
app.include_router(heatmaps.router)
app.include_router(hitzones.router)
app.include_router(similar_players.router)
app.include_router(playoffs.router)
app.include_router(probable_pitchers.router)
app.include_router(news.router)
app.include_router(trends.router)
app.include_router(career.router)
app.include_router(roster_board.router)  # roster board page - unplug here
app.include_router(spring_games.router)  # spring training Games tab - unplug here
app.include_router(winter_leagues.router)  # offseason Games tab - unplug here
app.include_router(live_scores.router)  # scores on the Games page - unplug here
app.include_router(home.router)  # homepage clips and moves - unplug here
app.include_router(visits.router)  # morning visit email - unplug here


# Several pages have inline <script> blocks and JS-generated inline style="" attributes,
# so script-src and style-src need 'unsafe-inline'. A new outside host has to be added here.
CSP_POLICY = (
    "default-src 'self'; "
    "script-src 'self' 'unsafe-inline' https://www.youtube.com; "  # homepage winter clips
    "style-src 'self' 'unsafe-inline' https://fonts.googleapis.com; "
    "font-src 'self' https://fonts.gstatic.com; "
    "img-src 'self' data: https://img.mlbstatic.com https://www.mlbstatic.com https://midfield.mlbstatic.com; "
    "connect-src 'self' https://www.youtube.com; "  # homepage winter clips
    "frame-src https://streamable.com https://www.youtube-nocookie.com; "  # homepage clips
    "object-src 'none'; "
    "base-uri 'self'; "
    "frame-ancestors 'none'"
)


@app.middleware("http")
async def security_headers(request, call_next):
    response = await call_next(request)
    response.headers.setdefault("X-Content-Type-Options", "nosniff")
    response.headers.setdefault("X-Frame-Options", "DENY")
    response.headers.setdefault("Referrer-Policy", "strict-origin-when-cross-origin")
    response.headers.setdefault("Content-Security-Policy", CSP_POLICY)
    # The platform terminates TLS in front of this app, so every request this
    # process actually sees has already gone over HTTPS - safe to tell
    # browsers to always use HTTPS for this host going forward.
    response.headers.setdefault(
        "Strict-Transport-Security", "max-age=63072000; includeSubDomains"
    )
    return response


@app.middleware("http")
async def no_cache_static(request, call_next):
    # HTML pages must never be served stale — strip conditional headers so the
    # browser can't 304 itself back to an old page structure. Versioned static
    # assets (JS/CSS with ?v=N query params) are safe to cache in the browser;
    # stripping their conditional headers just wastes bandwidth on a forced
    # re-download every time.
    path = request.url.path
    is_html = (
        path == "/"
        or path.endswith(".html")
        or (not path.startswith("/api/") and "." not in path.split("/")[-1])
    )
    # Stadium photos are replaced in place (same URL, new content), so the browser asks each time
    # whether its copy is still current and only downloads a photo that changed.
    is_stadium_photo = path.startswith("/img/stadiums/")
    # JS/CSS served with a ?v=N version query param are fingerprinted — safe to
    # cache aggressively. Without the version param, fall back to no-store so
    # unversioned assets never go stale.
    is_versioned_asset = (
        (path.endswith(".js") or path.endswith(".css"))
        and bool(request.query_params.get("v"))
    )
    if is_html:
        request.scope["headers"] = [
            (k, v) for k, v in request.scope["headers"]
            if k not in (b"if-none-match", b"if-modified-since")
        ]
    response = await call_next(request)
    if is_html:
        response.headers["Cache-Control"] = "no-store"
    elif is_stadium_photo:
        response.headers["Cache-Control"] = "no-cache"
    elif is_versioned_asset:
        response.headers["Cache-Control"] = "public, max-age=31536000, immutable"
    return response


@app.middleware("http")
async def refresh_screen(request, call_next):
    # During the nightly refresh, and while a restart warms up, every page gets a small "back by ..."
    # screen instead of the site (see api/refresh_window.py). Admin endpoints stay reachable.
    closed = refresh_window.active()
    if closed is None or request.url.path.startswith("/api/admin/") or request.url.path == refresh_window.LOGO_PATH:
        return await call_next(request)
    kind, eta = closed
    headers = {"Retry-After": "120", "Cache-Control": "no-store"}
    if request.url.path.startswith("/api/"):
        return JSONResponse({"detail": "refreshing", "back_at": eta}, status_code=503, headers=headers)
    return HTMLResponse(refresh_window.screen_html(kind, eta), status_code=503, headers=headers)


@app.middleware("http")
async def count_visits(request, call_next):
    # morning visit email (api/visits.py) - unplug here
    response = await call_next(request)
    if visits.ENABLED:
        try:
            # In a thread: writing can wait on the database, and here that would hold up every visitor.
            await run_in_threadpool(visits.record, request, response.status_code, _client_ip(request))
        except Exception as e:
            logging.getLogger("visits").warning("not recorded: %s", e)
    return response


frontend_dir = Path(__file__).resolve().parent.parent / "frontend"


@app.exception_handler(StarletteHTTPException)
async def _not_found_page(request: Request, exc: StarletteHTTPException):
    """A page address that doesn't exist gets a page of the site; /api addresses keep their JSON."""
    if exc.status_code == 404 and not request.url.path.startswith("/api/"):
        return FileResponse(frontend_dir / "not-found.html", status_code=404)
    return await http_exception_handler(request, exc)


@app.get("/", include_in_schema=False)
def landing():
    """The site opens on the homepage. With that page deleted it opens on the Articles page, and with
    both deleted "/" serves the player page (see api/routers/home.py and docs/architecture/research_page.md)."""
    for page in ("home.html", "research.html"):
        if (frontend_dir / page).exists():
            return RedirectResponse(f"/{page}")
    return FileResponse(frontend_dir / "index.html")


app.mount("/", StaticFiles(directory=str(frontend_dir), html=True), name="frontend")
