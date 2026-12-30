"""The small score tables the site reads are always made from the per-pitch file in use."""
import pandas as pd

from analytics import score_parquet_cache as cache


def _summarise(raw):
    return raw.astype({"pred": "float64"}).groupby("pitcher_id")["pred"].mean().reset_index()


def test_table_is_remade_when_the_per_pitch_file_changes(tmp_path, monkeypatch):
    deployed, live = tmp_path / "deployed", tmp_path / "live"
    monkeypatch.setattr(cache, "SCORES_DIR", deployed)
    monkeypatch.setattr(cache, "LIVE_DIR", live)
    monkeypatch.setattr(cache, "_tables", {})
    made = []

    def table():
        cache.clear(2026)
        return cache.season_table("m_v1", 2026, lambda raw: made.append(1) or _summarise(raw))["pred"].tolist()

    cache.write_parquet(pd.DataFrame({"pitcher_id": [1, 1], "pred": [0.25, 0.75]}), deployed / "m_v1_2026.parquet")
    assert table() == [0.5]
    assert table() == [0.5] and len(made) == 1  # read back, not made again
    # the server's own newer scores, in the float32 form the rescore writes
    newer = pd.DataFrame({"pitcher_id": [1, 1], "pred": [1.0, 2.0]}).astype({"pred": "float32"})
    cache.write_parquet(newer, live / "m_v1_2026.parquet", compression="zstd")
    assert table() == [1.5] and len(made) == 2


def test_no_per_pitch_file_means_no_answer_without_scoring(tmp_path, monkeypatch):
    monkeypatch.setattr(cache, "SCORES_DIR", tmp_path)
    monkeypatch.setattr(cache, "LIVE_DIR", tmp_path)
    monkeypatch.setattr(cache, "_tables", {})
    assert cache.season_table("m_v1", 2027, _summarise) is None
    raw = pd.DataFrame({"pitcher_id": [1], "pred": [0.5]})
    assert cache.season_table("m_v1", 2027, _summarise, lambda: raw)["pred"].tolist() == [0.5]
