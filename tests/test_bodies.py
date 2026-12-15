import random
import statistics

import pytest

from rogue_ball.sim.setup import (
    ARCHETYPES,
    five_out_vs_man,
    roster_lines,
    sample_body,
    with_sampled_bodies,
)
from rogue_ball.sim.shooting import lift_over_rim


def _draws(slot, n=2000):
    rng = random.Random(3)
    return [sample_body(rng, slot) for _ in range(n)]


@pytest.mark.parametrize("slot", [1, 3, 5])
def test_bodies_spread_around_the_slots_archetype(slot):
    kind, draws = ARCHETYPES[slot], _draws(slot)
    heights = [d.body.height_in for d in draws]
    assert abs(statistics.mean(heights) - kind.body.height_in) < 0.3
    assert 1.5 < statistics.stdev(heights) < 3.5
    assert abs(statistics.mean(d.max_speed for d in draws) - kind.max_speed) < 0.2
    assert abs(statistics.mean(d.acceleration for d in draws) - kind.acceleration) < 0.5


def test_taller_players_are_heavier_longer_and_a_step_slower():
    draws = _draws(3)
    heights = [d.body.height_in for d in draws]
    assert statistics.correlation(heights, [d.body.weight_lb for d in draws]) > 0.5
    assert statistics.correlation(heights, [d.body.wingspan_in for d in draws]) > 0.7
    assert statistics.correlation(heights, [d.acceleration for d in draws]) < -0.1


def test_some_guards_cannot_dunk_and_some_bigs_have_lift_to_spare():
    state = five_out_vs_man()
    lifts = {slot: [] for slot in (1, 5)}
    for seed in range(200):
        sampled = with_sampled_bodies(state, random.Random(seed))
        for slot, seen in lifts.items():
            seen.append(lift_over_rim(sampled.player(f"home-{slot}")))
    assert min(lifts[1]) < 0 < max(lifts[1])
    assert max(lifts[5]) > 12.0


def test_sampled_bodies_are_reproducible_and_differ_by_player():
    state = five_out_vs_man()
    a = with_sampled_bodies(state, random.Random(7))
    assert a == with_sampled_bodies(state, random.Random(7))
    assert a.player("home-1").body != a.player("away-1").body


def test_roster_lines_show_each_players_body():
    line = roster_lines(with_sampled_bodies(five_out_vs_man(), random.Random(1)))[0]
    assert line.startswith("home-1 ") and " in " in line and " lb " in line and "ft/s" in line
