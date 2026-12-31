"""The score formulas and the direction of every percentile, on small made-up data."""
import pandas as pd
import pytest

from analytics import location_v3_model, stuff_model
from analytics import tunneling_pair_composite as tunneling
from analytics.percentiles import (
    BATTER_POLARITY, PITCHER_POLARITY, player_percentiles, player_percentiles_allow_unqualified,
)
from api.presentation import BATTER_GROUPS, PITCHER_GROUPS
from api.routers import deception_report


# ---------------------------------------------------------------------------
# Stuff+: shrinkage and scaling
# ---------------------------------------------------------------------------

def _pitches(pitcher_id, pitch_type, preds):
    return pd.DataFrame({"pitcher_id": pitcher_id, "pitch_type": pitch_type, "stand": "R", "pred": preds})


def _stuff(monkeypatch, *groups):
    raw = pd.concat(groups, ignore_index=True)
    monkeypatch.setattr(stuff_model, "season_table", lambda model, season, summarise, score=None: summarise(raw))
    return raw, stuff_model.compute_stuff_plus(None, 2026)


def test_stuff_plus_scale(monkeypatch):
    """100 is the league's average pitch, 10 points one pitch-level SD, and fewer predicted runs score higher."""
    raw, table = _stuff(monkeypatch,
                        _pitches(1, "FF", [-0.02, -0.01] * 500), _pitches(2, "FF", [0.01, 0.02] * 500),
                        _pitches(3, "SL", [-0.01, 0.01] * 500))
    mean, std = raw["pred"].mean(), raw["pred"].std()
    # Too few pitchers per type to estimate K, so the default is used
    reliability = 1000 / (1000 + stuff_model.DEFAULT_SHRINKAGE_K)
    type_mean = raw[raw["pitch_type"] == "FF"]["pred"].mean()
    shrunk = type_mean + reliability * (-0.015 - type_mean)
    assert table.loc[(1, "FF"), "stuff_plus"] == pytest.approx(100 - 10 * (shrunk - mean) / std)
    assert table.loc[(1, "FF"), "stuff_plus"] > table.loc[(3, "SL"), "stuff_plus"] > table.loc[(2, "FF"), "stuff_plus"]


def test_stuff_plus_small_samples_move_toward_their_pitch_type(monkeypatch):
    """Toward the average of that pitch type, not of all pitches: the sliders here are far better than the fastballs."""
    _, table = _stuff(monkeypatch,
                      _pitches(1, "FF", [-0.03] * 3), _pitches(2, "FF", [-0.03] * 300),
                      _pitches(3, "FF", [0.03] * 300), _pitches(4, "SL", [-0.20] * 600))
    few, many = table.loc[(1, "FF"), "stuff_plus"], table.loc[(2, "FF"), "stuff_plus"]
    assert few < many  # same pitches, less trusted: pulled toward the fastball average, away from the sliders


def test_stuff_plus_overall_is_weighted_by_usage():
    table = pd.DataFrame({"n_pitches": [300, 100], "stuff_plus": [110.0, 90.0]},
                         index=pd.MultiIndex.from_tuples([(1, "FF"), (1, "SL")], names=["pitcher_id", "pitch_type"]))
    assert stuff_model.overall_stuff_plus(table, 1) == pytest.approx(105)


# ---------------------------------------------------------------------------
# Location+
# ---------------------------------------------------------------------------

def _location_league():
    """Run values per pitch for two qualified pitchers (1 and 2) and one below the 300-pitch minimum (3)."""
    return pd.DataFrame({"pitcher_id": [1] * 300 + [2] * 300 + [3] * 299,
                         "xrv": [-0.01] * 300 + [0.01] * 300 + [-0.5] * 299})


def test_location_plus_pitcher_score(monkeypatch):
    """Scaled by qualified pitchers only (average 100, 10 per SD); allowing fewer runs scores higher."""
    league = _location_league()
    monkeypatch.setattr(location_v3_model, "season_table", lambda model, season, summarise, score=None: summarise(league))
    one_sd = pd.Series([-0.01, 0.01]).std()
    assert location_v3_model.pitcher_score(None, 2026, 1) == pytest.approx(100 + 10 * 0.01 / one_sd)
    assert location_v3_model.pitcher_score(None, 2026, 2) == pytest.approx(100 - 10 * 0.01 / one_sd)
    assert location_v3_model.pitcher_score(None, 2026, 3) is None
    assert location_v3_model.pitcher_score(None, 2020, 3) > 100  # 2020's minimum is 111


# ---------------------------------------------------------------------------
# Tunneling+
# ---------------------------------------------------------------------------

def _pairs(rows):
    cols = ["pitcher_id", "type_a", "type_b", "commit_distance", "divergence", "shape_break_plus", "pair_weight"]
    return pd.DataFrame(rows, columns=cols)


def _scored(pairs):
    means = tunneling._compute_pair_type_means(pairs)
    return tunneling._compute_composite(pairs, means, tunneling._residual_stats(pairs, means))


@pytest.mark.parametrize("column, better", [("commit_distance", -1), ("divergence", 1), ("shape_break_plus", 1)])
def test_tunneling_sign_of_each_part(column, better):
    """Alike at the decision point, further apart after it and more unexpected movement all raise the score."""
    # Pitchers 1 and 3 differ only in this part; pitcher 2 gives the other two parts some spread
    pairs = _pairs([[1, "FF", "SL", 5.0, 10.0, 0.0, 1.0], [2, "FF", "SL", 6.0, 11.0, 1.0, 1.0],
                    [3, "FF", "SL", 5.0, 10.0, 0.0, 1.0]])
    pairs.loc[0, column] += better
    pairs.loc[2, column] -= better
    score = _scored(pairs)["composite_score"]
    assert score[0] > score[2]


def test_tunneling_compares_a_pair_with_its_own_pitch_types():
    """A curveball pair is further apart by nature, which by itself must not move its score."""
    pairs = _pairs([[1, "FF", "SL", 4.0, 10.0, -1.0, 1.0], [2, "FF", "SL", 6.0, 12.0, 1.0, 1.0],
                    [3, "CU", "FF", 14.0, 30.0, -1.0, 1.0], [4, "CU", "FF", 16.0, 32.0, 1.0, 1.0]])
    score = _scored(pairs)["composite_score"].tolist()
    assert score[0] == pytest.approx(score[2]) and score[1] == pytest.approx(score[3])
    assert sum(score) / 4 == pytest.approx(100)


def test_tunneling_pitcher_score_is_weighted_by_pair():
    pairs = pd.DataFrame({"pitcher_id": [1, 1], "composite_score": [110.0, 90.0], "pair_weight": [0.3, 0.1]})
    out = tunneling.pitcher_composite_scores(None, 2026, all_pairs_df=pairs,
                                             total_pitches=pd.Series({1: 900}, name="total_pitches"))
    assert out.loc[0, "tunneling_plus"] == pytest.approx(105)


# ---------------------------------------------------------------------------
# Percentiles: a better value never ranks lower
# ---------------------------------------------------------------------------

# Every metric with a percentile bar on the player page. FB VAA is left out: what counts as better depends on the
# fastball.
LOWER_IS_BETTER = {
    "pitcher": {"xfip", "avg_exit_velo", "barrel_pct", "bb_pct", "release_height"},
    "batter": {"k_pct", "chase_pct", "whiff_pct"},
}
PAGE_METRICS = [(role, metric, polarity)
                for role, groups, polarity in (("pitcher", PITCHER_GROUPS, PITCHER_POLARITY),
                                               ("batter", BATTER_GROUPS, BATTER_POLARITY))
                for _, metrics in groups for metric in metrics if metric != "fb_vaa"]


@pytest.mark.parametrize("role, metric, polarity", PAGE_METRICS, ids=[f"{r}-{m}" for r, m, _ in PAGE_METRICS])
def test_a_better_value_never_ranks_lower(role, metric, polarity):
    values = [1.0, 2.0, 2.0, 3.0, 4.0]
    pool = pd.DataFrame({metric: values})
    best_last = sorted(pool.index, key=lambda i: values[i], reverse=metric in LOWER_IS_BETTER[role])
    qualified = [player_percentiles(pool, i, polarity)[metric][1] for i in best_last]
    assert qualified == sorted(qualified) and qualified[0] < qualified[-1]
    # A player below the playing-time minimum is ranked against the same pool
    others = pd.DataFrame({metric: values}, index=range(10, 15))
    unqualified = [player_percentiles_allow_unqualified(pool, 10 + i, polarity, others)[0][metric][1]
                   for i in best_last]
    assert unqualified == qualified


# ---------------------------------------------------------------------------
# Deception+: the weekly rescore replaces its season
# ---------------------------------------------------------------------------

def test_rescored_season_replaces_the_shipped_scores(monkeypatch, tmp_path):
    def save(name, rows):
        pd.DataFrame(rows, columns=["pitcher_id", "season", "n_pitches", "deception_plus_v2b"]).to_parquet(
            tmp_path / name)

    save("shipped.parquet", [[1, "2025", 900, 100.0], [1, "2026", 100, 80.0]])
    save("deception_plus_v2b_2026.parquet", [[1, "2026", 900, 90.0], [2, "2026", 900, 110.0]])
    monkeypatch.setitem(deception_report._SCORES_PATHS, "v2b", tmp_path / "shipped.parquet")
    monkeypatch.setattr(deception_report, "score_path", lambda name: tmp_path / name)
    monkeypatch.setattr(deception_report, "CURRENT_SEASON", 2026)

    scores = deception_report._load_scores.__wrapped__("v2b").set_index(["pitcher_id", "season"])
    assert sorted(scores.index) == [(1, "2025"), (1, "2026"), (2, "2026")]
    assert scores.loc[(1, "2026"), "deception_plus_v2b"] == 90.0
    assert scores.loc[(2, "2026"), "percentile"] > scores.loc[(1, "2026"), "percentile"]
