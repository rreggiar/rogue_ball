import math

from rogue_ball.sim.profile import AVERAGE, Profile, edge, tilt
from rogue_ball.sim.setup import five_out_vs_man


def test_every_rating_starts_at_the_league_average():
    assert all(v == AVERAGE for v in vars(Profile()).values())
    assert all(p.profile == Profile() for p in five_out_vs_man().players)


def test_even_ratings_leave_the_odds_alone():
    assert edge(0.7, 0.7, 2.0) == tilt(AVERAGE, 2.0) == 1.0


def test_a_rating_edge_moves_the_odds_symmetrically():
    assert edge(1.0, 0.0, 1.0) == math.e
    assert math.isclose(edge(0.8, 0.3, 1.5) * edge(0.3, 0.8, 1.5), 1.0)
    assert tilt(1.0, 2.0) > 1.0 > tilt(0.0, 2.0)
