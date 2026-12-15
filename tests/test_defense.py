import random

import pytest

from rogue_ball.sim.commands import Pass
from rogue_ball.sim.defense import GUARD_DISTANCE, goal_side, man_target
from rogue_ball.sim.setup import five_out_vs_man
from rogue_ball.sim.state import BallHeld
from rogue_ball.sim.step import step


def settle(state, commands, ticks=120):
    rng = random.Random(0)
    state = step(state, commands, rng).state
    for _ in range(ticks):
        state = step(state, [], rng).state
    return state


def test_settled_setup_does_not_drift():
    state = five_out_vs_man()
    after = settle(state, [])
    for before, now in zip(state.players, after.players):
        assert now.position.distance_to(before.position) == pytest.approx(0, abs=1e-6)


def test_on_ball_defender_follows_the_ball():
    state = settle(five_out_vs_man(), [Pass("home-1", "home-2")])
    assert state.ball == BallHeld("home-2")
    holder, defender = state.player("home-2"), state.player("away-2")
    assert defender.position == goal_side(holder.position, state.basket, GUARD_DISTANCE)


def test_far_side_defender_sags_toward_ball():
    start = five_out_vs_man()
    state = settle(start, [Pass("home-1", "home-2")])  # ball to the y=42 wing
    ball = state.player("home-2").position
    man = state.player("home-5").position  # opposite corner, y=2
    defender = state.player("away-5")
    straight_up = goal_side(man, state.basket, GUARD_DISTANCE)
    assert defender.position.distance_to(ball) < straight_up.distance_to(ball) - 5
    # and it moved there from where it started
    assert defender.position.distance_to(start.player("away-5").position) > 3


def test_sag_is_capped():
    s = five_out_vs_man()
    far = man_target(s.player("home-5").position, s.player("home-4").position, s.basket)
    base = goal_side(s.player("home-5").position, s.basket, GUARD_DISTANCE)
    ball = s.player("home-4").position
    assert far.distance_to(base) <= 0.4 * base.distance_to(ball) + 1e-9
