"""The loose ball's physics (sim/ball_path.py): off the rim and the board, bouncing and
rolling, and out of bounds where it touches the floor over a line."""

import math
import random
from statistics import mean

import pytest

from rogue_ball import court
from rogue_ball.court import Point
from rogue_ball.sim.ball_path import (
    BALL_RADIUS,
    BOARD_BOTTOM,
    BOARD_HALF_WIDTH,
    BOARD_TOP,
    RIM_HEIGHT,
    RIM_RADIUS,
    board_x,
    falling,
    off_the_rim,
)

RIM = court.LEFT_RIM


def peaks(arcs):
    """The bottom height of the ball at the top of each bounce off the floor."""
    return [a.z - BALL_RADIUS + a.vz * a.vz / (2 * 32.17) for a in arcs[1:] if not a.rolling]


def test_a_ball_dropped_from_six_feet_comes_back_as_the_nba_inflation_rule_has_it():
    """NBA rule 1: dropped from 6 ft (its bottom), it comes back to 49-54 in (its top)."""
    arcs, out = falling(0.0, 47.0, 25.0, 6.0 + BALL_RADIUS, 0.0, 0.0, 0.0)
    top = peaks(arcs)[0] + 2 * BALL_RADIUS
    assert 49 / 12 <= top <= 54 / 12
    assert out is None


def test_each_bounce_is_lower_until_it_rolls_to_a_stop():
    arcs, _ = falling(0.0, 47.0, 25.0, 10.0, 3.0, 0.0, 0.0)
    tops = peaks(arcs)
    assert tops == sorted(tops, reverse=True) and len(tops) >= 3
    assert arcs[-1].rolling
    rest = arcs[-1].at(1e3)
    assert arcs[-1].at(1e3 + 5) == rest  # it stops


def test_a_ball_rolling_over_a_line_is_out_where_it_crosses():
    # rolling toward the near sideline (y = 0) from 2 ft inside
    arcs, out = falling(0.0, 47.0, 2.0, BALL_RADIUS + 0.01, 0.0, -6.0, 0.0)
    assert out is not None and arcs[-1].rolling
    x, y, _ = arcs[-1].at(out)
    assert y == pytest.approx(0.0, abs=1e-5)


def test_a_ball_landing_over_a_line_is_out_where_it_lands():
    # off the rim toward the baseline (x = 0): it comes down past it
    arcs, out = falling(0.0, RIM.x, RIM.y, RIM_HEIGHT, -8.0, 0.0, 2.0)
    landed = arcs[0].at(out)
    assert landed[2] == pytest.approx(BALL_RADIUS)
    assert landed[0] < 0 and len(arcs) == 1  # no bounce: the first touch is out


def test_a_miss_never_drops_through_the_rim():
    rng = random.Random(0)
    for d in (2.0, 8.0, 15.0, 24.0):
        for _ in range(60):
            path = off_the_rim(Point(RIM.x + d, RIM.y + 3.0), RIM, rng)
            before = path.at(0.0)
            for k in range(1, 800):
                now = path.at(k * 0.002)
                inside = math.hypot(now[0] - RIM.x, now[1] - RIM.y) < RIM_RADIUS - BALL_RADIUS
                assert not (before[2] >= RIM_HEIGHT > now[2] and inside)
                before = now


def first_down(path, height=9.0):
    """Where it first comes below `height` after it is off the rim for good."""
    t, last = path.clear, path.out if path.out is not None else math.inf
    while path.height(t) > height and t < last:  # over the board it is out up there
        t += 0.01
    return path.point(t), t


def test_longer_misses_carom_further_and_faster():
    rng = random.Random(3)
    def caroms(d):
        return [first_down(off_the_rim(Point(RIM.x + d, RIM.y), RIM, rng)) for _ in range(300)]
    short, long = caroms(4.0), caroms(24.0)
    assert mean(p.distance_to(RIM) for p, _ in long) > mean(p.distance_to(RIM) for p, _ in short) + 2
    speed = lambda rows: mean(p.distance_to(RIM) / max(t, 0.05) for p, t in rows)  # noqa: E731
    assert speed(long) > speed(short)


def test_a_straight_on_miss_mostly_comes_back_toward_the_shooter():
    rng = random.Random(5)
    shooter = Point(RIM.x + 20.0, RIM.y)
    back = 0
    for _ in range(300):
        path = off_the_rim(shooter, RIM, rng)
        spot, _ = first_down(path)
        back += spot.x > RIM.x
    assert back / 300 > 0.6


def test_a_miss_never_goes_through_the_backboard():
    """The board's face (court.BACKBOARD_FROM_BASELINE) stops the ball: a miss is only
    behind it under the board or wide of it, never through it; over it, it is out."""
    rng = random.Random(7)
    face = board_x(RIM)
    for d, side in ((2.0, 0.5), (6.0, 4.0), (15.0, 8.0), (24.0, 0.0), (24.0, 15.0)):
        for _ in range(60):
            path = off_the_rim(Point(RIM.x + d, RIM.y + side), RIM, rng)
            last = min(path.out or 3.0, 3.0)  # after 3 s it is far below the board
            for k in range(0, int(last / 0.002)):
                x, y, z = path.at(k * 0.002)
                if abs(y - RIM.y) <= BOARD_HALF_WIDTH and BOARD_BOTTOM <= z <= BOARD_TOP:
                    assert x > face
