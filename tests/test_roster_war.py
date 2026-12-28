"""WAR on the roster cards comes from the player's own job."""
from api.routers.roster_board import _war

WAR = {1: (2.9, -0.1), 2: (-0.2, 5.6), 3: (3.7, 2.9), 4: (1.0, None)}


def _row(player_id, position):
    return {"player_id": player_id, "position": position}


def test_war_by_role():
    assert _war(_row(1, "CF"), WAR) == 2.9  # a hitter who threw an inning in a blowout
    assert _war(_row(2, "P"), WAR) == 5.6
    assert round(_war(_row(3, "TWP"), WAR), 1) == 6.6
    assert _war(_row(4, "P"), WAR) is None
    assert _war(_row(9, "SS"), WAR) is None
