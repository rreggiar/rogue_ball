import math
import random
import statistics
from dataclasses import fields

import pytest

from rogue_ball.sim.profile import AVERAGE, RATING_SD, Profile, edge, sample_profile, tilt
from rogue_ball.sim.setup import five_out_vs_man, roster_lines, with_sampled_profiles


def test_every_rating_starts_at_the_league_average():
    assert all(v == AVERAGE for v in vars(Profile()).values())
    assert all(p.profile == Profile() for p in five_out_vs_man().players)


def test_even_ratings_leave_the_odds_alone():
    assert edge(0.7, 0.7, 2.0) == tilt(AVERAGE, 2.0) == 1.0


def test_a_rating_edge_moves_the_odds_symmetrically():
    assert edge(1.0, 0.0, 1.0) == math.e
    assert math.isclose(edge(0.8, 0.3, 1.5) * edge(0.3, 0.8, 1.5), 1.0)
    assert tilt(1.0, 2.0) > 1.0 > tilt(0.0, 2.0)


def test_sampled_profiles_spread_around_the_average_within_bounds():
    profiles = [sample_profile(random.Random(k)) for k in range(400)]
    values = [getattr(p, f.name) for p in profiles for f in fields(Profile)]
    assert all(0.0 <= v <= 1.0 for v in values)
    assert abs(sum(values) / len(values) - AVERAGE) < 0.01
    assert 0.12 < statistics.pstdev(values) < 0.16


def _corr(xs, ys):
    return statistics.correlation(xs, ys)


def test_sampled_ratings_hang_together():
    """Shooters shoot from everywhere; good players are good at many things."""
    profiles = [sample_profile(random.Random(k)) for k in range(1000)]
    assert _corr([p.three for p in profiles], [p.mid for p in profiles]) > 0.3
    means = [statistics.mean(getattr(p, f.name) for f in fields(Profile)) for p in profiles]
    independent = RATING_SD / math.sqrt(len(fields(Profile)))
    assert statistics.pstdev(means) > 1.4 * independent


@pytest.mark.parametrize("rating, bigger", [("rebounding", 5), ("screening", 5),
                                            ("finishing", 5), ("handle", 1), ("three", 1)])
def test_a_slot_leans_its_ratings_to_the_position(rating, bigger):
    def mean_at(slot):
        return statistics.mean(getattr(sample_profile(random.Random(k), slot), rating)
                               for k in range(400))
    other = 6 - bigger
    assert mean_at(bigger) - mean_at(other) > 0.08


def test_a_roster_seed_gives_one_roster():
    state = five_out_vs_man()
    a = with_sampled_profiles(state, random.Random(7))
    b = with_sampled_profiles(state, random.Random(7))
    assert a.players == b.players
    assert len({p.profile for p in a.players}) == len(a.players)


def test_roster_lines_name_each_player_and_his_ratings():
    lines = roster_lines(with_sampled_profiles(five_out_vs_man(), random.Random(1)))
    assert len(lines) == 10
    assert lines[0].startswith("home-1 handle=0.")
    assert "motor=" in lines[-1]
