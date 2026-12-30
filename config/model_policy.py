"""
config/model_policy.py - which season is current and which Deception+ version is live.

Minimum pitch counts and other cutoffs are in config/qualifiers.py. The live Stuff+ version is
STUFF_ACTIVE_VERSION in analytics/stuff_model.py; the live Location+ version is LOCATION_ACTIVE_VERSION in
analytics/location_v3_model.py.
"""

from config.season_calendar import data_season

DECEPTION_ACTIVE_VERSION = "v2b"

# ---------------------------------------------------------------------------
# Season constants — single source of truth used by the pull, the warm-up and the
# percentile cache.  A season is "complete" when it is < CURRENT_SEASON.
# ---------------------------------------------------------------------------
CURRENT_SEASON = data_season()  # the latest season with games on record (config/season_calendar.py)
# First season for which any model produces scores (Stuff+ starts 2016, but
# percentile pools use the broader pitch database which starts 2015).
EARLIEST_SEASON = 2015
