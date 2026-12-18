import math
import random
from dataclasses import replace

import pytest

from rogue_ball import court
from rogue_ball.sim.facing import turn_toward, wrap_angle
from rogue_ball.sim.fouls import line
from rogue_ball.sim.setup import five_out_vs_man
from rogue_ball.sim.state import BallAtLine, BallHeld
from rogue_ball.sim.step import DT, step


@pytest.mark.parametrize("a, expected", [(0, 0), (math.pi, -math.pi), (3 * math.pi / 2, -math.pi / 2),
                                         (-3 * math.pi / 2, math.pi / 2)])
def test_wrap_angle(a, expected):
    assert wrap_angle(a) == pytest.approx(expected)


def test_turn_is_capped():
    assert turn_toward(0.0, 1.0, 0.1) == pytest.approx(0.1)
    assert turn_toward(0.0, -1.0, 0.1) == pytest.approx(-0.1)
    assert turn_toward(0.0, 0.05, 0.1) == pytest.approx(0.05)


def test_turn_takes_short_way_across_pi():
    # from just below +pi to just above -pi: should step forward through pi, not swing back
    h = turn_toward(math.pi - 0.1, -math.pi + 0.1, 0.05)
    assert h == pytest.approx(math.pi - 0.05)


def test_defenders_converge_on_ball():
    state = five_out_vs_man()
    # spin everyone to face the wrong way
    state = replace(state, players=tuple(replace(p, heading=wrap_angle(p.heading + math.pi))
                                         for p in state.players))
    rng = random.Random(0)
    max_turn = state.players[0].turn_rate * DT
    prev = state
    for _ in range(40):  # 2 s at 270 deg/s is enough to turn 180 deg
        state = step(state, [], rng).state
        for before, after in zip(prev.players, state.players):
            assert abs(wrap_angle(after.heading - before.heading)) <= max_turn + 1e-9
        prev = state
    for p in state.players:
        assert wrap_angle(p.heading - p.target_heading) == pytest.approx(0, abs=1e-9)
    holder = state.player(state.ball.holder) if isinstance(state.ball, BallHeld) else None
    assert holder is not None
    to_basket = holder.position.angle_to(state.basket)
    assert wrap_angle(holder.heading - to_basket) == pytest.approx(0, abs=1e-9)


@pytest.mark.parametrize("rim", [court.LEFT_RIM, court.RIGHT_RIM])
def test_at_free_throws_everyone_turns_to_the_rim_the_shooter_included(rim):
    """The shooter holds the ball at the line: facing the ball would face himself (angle 0,
    away from the left rim)."""
    state = replace(five_out_vs_man(), basket=rim)
    shooter = state.player("home-1")
    state = replace(state, ball=BallAtLine("home-1", 2, state.tick + 100),
                    players=tuple(replace(p, position=line(rim)) if p is shooter else p
                                  for p in state.players))
    rng = random.Random(0)
    for _ in range(40):
        state = step(state, [], rng).state
    for p in state.players:
        assert abs(wrap_angle(p.heading - p.position.angle_to(rim))) < 0.05, p.id
