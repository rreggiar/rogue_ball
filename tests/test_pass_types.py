import math
from dataclasses import replace

import pytest

from rogue_ball.court import Point
from rogue_ball.sim.lanes import LANE_JUMP, LOW_HANDS, in_his_reach, read_lane
from rogue_ball.sim.pass_types import (
    CATCH_HEIGHT,
    STYLES,
    G,
    PassType,
    flight_seconds,
    height,
    lift,
    reach,
)
from rogue_ball.sim.passing import PASS_SPEED, pass_seconds, thrown_as
from rogue_ball.sim.setup import five_out_vs_man
from rogue_ball.sim.state import BallInFlight
from rogue_ball.sim.step import TICK_HZ


def test_a_chest_pass_flies_flat_and_a_touch_slower_than_its_release_over_the_floor():
    seconds = flight_seconds(PassType.CHEST, 20.0, PASS_SPEED)
    angle = 0.5 * math.asin(G * 20.0 / PASS_SPEED ** 2)
    assert seconds == pytest.approx(20.0 / (PASS_SPEED * math.cos(angle)))
    assert 0.5 < seconds < 0.52  # 12 degrees up: 2% slower over the floor than 40 ft/s


def test_a_pass_beyond_a_chest_passs_reach_is_thrown_overhead_from_higher():
    passer = five_out_vs_man().player("home-1")
    far = reach(PassType.CHEST, PASS_SPEED)
    assert 25.0 < far < 40.0
    assert thrown_as(passer, far - 1.0) is PassType.CHEST
    assert thrown_as(passer, far + 1.0) is PassType.OVERHEAD
    assert reach(PassType.OVERHEAD, PASS_SPEED) > far
    assert STYLES[PassType.OVERHEAD].release > STYLES[PassType.CHEST].release
    assert pass_seconds(passer, 45.0) == flight_seconds(PassType.OVERHEAD, 45.0, PASS_SPEED)


def test_a_pass_beyond_any_reach_is_forced_at_the_steepest_angle():
    top = math.radians(STYLES[PassType.OVERHEAD].max_angle)
    d = reach(PassType.OVERHEAD, PASS_SPEED) + 20.0
    v = math.sqrt(G * d / math.sin(2 * top))
    expected = d / (v * math.cos(top))
    assert flight_seconds(PassType.OVERHEAD, d, PASS_SPEED) == pytest.approx(expected)


def test_the_ball_leaves_at_the_release_height_and_is_caught_at_the_chest():
    for kind in PassType:
        assert height(kind, 0.0, 1.0) == pytest.approx(STYLES[kind].release)
        assert height(kind, 1.0, 1.0) == pytest.approx(CATCH_HEIGHT)
        assert lift(kind, 0.0, 1.0) == lift(kind, 1.0, 1.0) == pytest.approx(0.0)
    assert lift(PassType.OVERHEAD, 0.5, 1.2) == pytest.approx(G * 1.2 ** 2 / 8)


def test_a_defender_can_only_get_a_hand_to_a_ball_within_his_reach_off_the_floor():
    d = five_out_vs_man().player("away-2")
    assert in_his_reach(d, CATCH_HEIGHT)
    assert not in_his_reach(d, LOW_HANDS - 0.1)
    assert not in_his_reach(d, d.body.reach + LANE_JUMP + 0.1)


def test_a_high_pass_sails_over_a_defender_standing_under_its_middle():
    """The same line, the ball 0.8 s in the air, is read near him; hanging 1.6 s it is
    over his reach in the middle, so he can only get to it near either end."""
    state = five_out_vs_man()
    start, end = Point(0.0, 40.0), Point(40.0, 40.0)
    mid = Point(20.0, 40.0)
    moved = {"home-1": replace(state.player("home-1"), position=start),
             "away-2": replace(state.player("away-2"), position=mid, heading=mid.angle_to(start))}
    players = tuple(moved.get(p.id, p) for p in state.players)
    state = replace(state, players=players)
    flat = BallInFlight("home-1", "home-4", start, end, 0, 16)
    high = replace(flat, arrival_tick=32)
    read = read_lane(state, flat, TICK_HZ)
    assert read is not None and read.defender == "away-2"
    assert read.point.distance_to(mid) < 5.0
    assert height(PassType.CHEST, 0.5, 1.6) > state.player("away-2").body.reach + LANE_JUMP
    high_read = read_lane(state, high, TICK_HZ)
    assert high_read is None or high_read.point.distance_to(mid) > 5.0
