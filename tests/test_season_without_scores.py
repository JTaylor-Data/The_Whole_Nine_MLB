"""A season with no Stuff+ scores (2015, or a new one before Opening Day) still has working pitcher pages."""
import numpy as np
import pandas as pd

from analytics import stuff_model


def test_empty_stuff_tables_look_like_full_ones(monkeypatch):
    empty = pd.DataFrame(columns=["pitcher_id", "pitch_type", "stand", "pred"])
    monkeypatch.setattr(stuff_model, "season_table", lambda model, season, summarise, score=None: summarise(empty))
    table = stuff_model.compute_stuff_plus(None, 2015)
    assert table.index.names == ["pitcher_id", "pitch_type"]
    assert stuff_model.compute_stuff_plus_by_stand(None, 2015).index.names == ["pitcher_id", "pitch_type", "stand"]
    assert np.isnan(stuff_model.overall_stuff_plus(table, 453286))
