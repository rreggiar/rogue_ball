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
    LEAD_IN,
    RIM_HEIGHT,
    RIM_RADIUS,
    G,
    arrival,
    bank_spot,
    board_x,
    falling,
    off_the_block,
    off_the_rim,
    off_the_strip,
    step_off,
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


@pytest.mark.parametrize("jumper", [0.0, 0.5, 1.0])  # a finish, a floater, a jumper
def test_a_miss_never_drops_through_the_rim(jumper):
    rng = random.Random(0)
    for d in (2.0, 8.0, 15.0, 24.0):
        for _ in range(60):
            path = off_the_rim(Point(RIM.x + d, RIM.y + 3.0), RIM, rng, jumper)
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
    far = lambda rows: mean(p.distance_to(RIM) for p, _ in rows)  # noqa: E731
    assert far(long) > far(short) + 2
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


@pytest.mark.parametrize("jumper", [0.0, 0.5, 1.0])  # banks too: a finish, a floater, a jumper
def test_a_miss_never_goes_through_the_backboard(jumper):
    """The board's face (court.BACKBOARD_FROM_BASELINE) stops the ball: a miss is only
    behind it under the board or wide of it, never through it; over it, it is out.

    Spec change (short misses, banks): it never crosses the face's plane within the board,
    either way. Behind the board it may bounce back up to the board's height, under it or
    beside it (a ball that went under it and off the floor), which the old check, nothing
    behind the face at the board's height, did not allow."""
    rng = random.Random(7)
    face = board_x(RIM)
    for d, side in ((2.0, 0.5), (2.0, 2.0), (6.0, 4.0), (15.0, 8.0), (24.0, 0.0), (24.0, 15.0)):
        for _ in range(60):
            path = off_the_rim(Point(RIM.x + d, RIM.y + side), RIM, rng, jumper)
            last = min(path.out or 3.0, 3.0)  # after 3 s it is far below the board
            before = path.at(0.0)
            for k in range(1, int(last / 0.002)):
                now = path.at(k * 0.002)
                crossed = (before[0] - face) * (now[0] - face) <= 0 and before[0] != now[0]
                on_board = abs(now[1] - RIM.y) <= BOARD_HALF_WIDTH \
                    and BOARD_BOTTOM <= now[2] <= BOARD_TOP
                assert not (crossed and on_board)
                before = now


def test_a_floater_drops_in_steeper_than_a_finish_or_a_jumper():
    finish, floater, jumper = (arrival(j)[1] for j in (0.0, 0.5, 1.0))
    assert floater > jumper > finish
    assert arrival(0.0)[0] > arrival(1.0)[0]  # a finish leaves the hand higher


def bank_from(d, degrees):
    a = math.radians(degrees)
    return Point(RIM.x + d * math.cos(a), RIM.y + d * math.sin(a))


@pytest.mark.parametrize("d,degrees,jumper", [(3.0, 45.0, 0.0), (6.0, 35.0, 0.2),
                                              (9.0, 50.0, 0.5), (12.0, 45.0, 0.8)])
def test_a_bank_aimed_true_goes_off_the_glass_and_down_through_the_rim(d, degrees, jumper):
    shooter = bank_from(d, degrees)
    y, z, across, down, _, _ = bank_spot(shooter, RIM, jumper)
    face = board_x(RIM) + BALL_RADIUS
    a = shooter.angle_to(Point(face, y))
    ux, uy = math.cos(a), math.sin(a)
    p = [face - across * ux * LEAD_IN, y - across * uy * LEAD_IN,
         z + down * LEAD_IN - G * LEAD_IN * LEAD_IN / 2]
    v = [across * ux, across * uy, -down + G * LEAD_IN]
    arcs, _, ended, _, _, _ = step_off(RIM, p, v, -LEAD_IN)
    assert ended == "made"
    assert len(arcs) == 2 and arcs[1].x == pytest.approx(face, abs=0.02)  # the glass, only
    assert BOARD_BOTTOM < z < BOARD_TOP  # on the glass, above the rim
    assert abs(y - RIM.y) < BOARD_HALF_WIDTH


def test_a_finish_from_the_bank_zone_goes_off_the_glass_and_a_jumper_does_not():
    face = board_x(RIM) + BALL_RADIUS
    def glass_first(jumper):
        rng = random.Random(11)
        paths = [off_the_rim(bank_from(4.0, 45.0), RIM, rng, jumper) for _ in range(100)]
        return mean(len(p.arcs) > 1 and abs(p.arcs[1].x - face) < 0.02 for p in paths)
    assert glass_first(0.0) > 0.8  # the rest clip the rim on the way in
    assert glass_first(1.0) < 0.1


@pytest.mark.parametrize("jumper", [0.0, 0.5, 1.0])
def test_a_soft_miss_rolls_off_the_rim_and_does_not_sit_on_it(jumper):
    """A ball settling on the back of the rim against the glass rolls off it (or in): it
    does not come to rest on the rod through a run of tiny bounces."""
    rng = random.Random(2)
    for d, degrees in ((1.0, 0.0), (2.0, 100.0), (2.5, 45.0), (3.5, 160.0)):
        clears = [off_the_rim(bank_from(d, degrees), RIM, rng, jumper).clear for _ in range(100)]
        assert max(clears) < 2.0


def test_a_block_comes_off_the_hand_away_from_the_blocker():
    rng = random.Random(3)
    shooter, blocker = Point(RIM.x + 10.0, RIM.y), Point(RIM.x + 8.0, RIM.y)  # in his face
    away = 0
    for _ in range(200):
        path = off_the_block(shooter, RIM, blocker, 4.0, 0.8, rng)
        first = path.arcs[0]
        away += first.vx > 0  # back out toward the shooter, away from the rim
        assert 8.0 <= first.x - RIM.x < 10.0  # met between them, on the way up
    assert away / 200 > 0.8


def test_a_block_by_the_baseline_goes_out_where_it_touches_the_floor_over_the_line():
    """From the baseline side, swatted toward the line: out where it comes down over it,
    off the blocker (sim/rebounding.py `out_of_bounds`)."""
    rng = random.Random(4)
    shooter, blocker = Point(4.0, RIM.y + 8.0), Point(6.0, RIM.y + 6.0)
    outs = [off_the_block(shooter, RIM, blocker, 4.0, 0.3, rng) for _ in range(200)]
    gone = [p for p in outs if p.out is not None]
    assert len(gone) > 50
    for p in gone:
        x, y, z = p.at(p.out)
        assert z == pytest.approx(BALL_RADIUS) and not court.inside_lines(Point(x, y))


def test_a_block_at_the_rim_never_goes_through_the_backboard():
    rng = random.Random(5)
    face = board_x(RIM)
    for shooter, blocker in ((Point(RIM.x + 2.0, RIM.y + 1.0), Point(RIM.x + 1.0, RIM.y + 2.0)),
                             (Point(RIM.x + 1.0, RIM.y - 3.0), Point(RIM.x + 3.0, RIM.y - 1.0))):
        for _ in range(100):
            path = off_the_block(shooter, RIM, blocker, 4.0, 0.0, rng)
            before = path.at(0.0)
            for k in range(1, int(min(path.out or 3.0, 3.0) / 0.002)):
                now = path.at(k * 0.002)
                crossed = (before[0] - face) * (now[0] - face) <= 0 and before[0] != now[0]
                on_board = abs(now[1] - RIM.y) <= BOARD_HALF_WIDTH \
                    and BOARD_BOTTOM <= now[2] <= BOARD_TOP
                assert not (crossed and on_board)
                before = now


def test_a_strip_knocks_the_ball_away_from_the_stripper_along_the_floor():
    """The defender's hand drives it on through the handler: it goes away from him, low,
    and nobody has it before he has seen it go (`clear`)."""
    rng = random.Random(0)
    holder, stripper = Point(40.0, 25.0), Point(38.0, 25.0)
    paths = [off_the_strip(holder, stripper, RIM, 0.3, rng) for _ in range(200)]
    assert mean(p.point(1.0).x > holder.x for p in paths) > 0.8
    assert all(p.height(t / 10) <= 3.0 for p in paths for t in range(30))
    assert all(not p.playable(0.2) and p.playable(0.3) for p in paths)


@pytest.mark.parametrize("jumper", [0.0, 1.0])
def test_a_shot_from_under_or_behind_the_board_stays_a_real_ball(jumper):
    """A reverse from under the board comes up on the court side (`in_front`): started
    behind the face it was trapped against the glass and flew 44,000 ft up (scout seed 30)."""
    rng = random.Random(0)
    for dx, dy in ((-1.24, 1.29), (-1.0, 0.0), (-0.5, -2.0), (0.0, 1.5)):
        path = off_the_rim(Point(RIM.x + dx, RIM.y + dy), RIM, rng, jumper)
        assert max(path.height(t / 20) for t in range(120)) < 16.0
        assert path.out is not None or path.arcs[-1].rolling
