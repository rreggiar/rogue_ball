import math
from dataclasses import replace
from itertools import pairwise

import pytest

from rogue_ball import court
from rogue_ball.court import Point
from rogue_ball.render.draw import _figure_for, _over_hands
from rogue_ball.render.dunk import (
    DUNK_OVER_RIM,
    GRIP_FT,
    HANG_SECONDS,
    MISS_HANG_SECONDS,
    SLAM_SECONDS,
    dunk_floor,
    dunk_pose,
    dunk_seconds,
    hang_lift,
    peak_lift,
    slam_ball,
)
from rogue_ball.render.effects import Effects, clank, slam_shake
from rogue_ball.render.elevation import RIM_HEIGHT, ball_height
from rogue_ball.render.figure import OVERHEAD, Joint
from rogue_ball.render.motion import RISE_SECONDS, jump_pose
from rogue_ball.sim.setup import five_out_vs_man
from rogue_ball.sim.shooting import SHOT_HANG, SHOT_SPEED
from rogue_ball.sim.state import BallDead, BallLoose, BallShot
from rogue_ball.sim.step import TICK_HZ

RIM = court.LEFT_RIM
FEET = 2.0  # a dunk goes up about this far out
FLIGHT = math.ceil((SHOT_HANG + FEET / SHOT_SPEED) * TICK_HZ) / TICK_HZ  # the sim's, seconds
H = 6.75  # feet: a big


def _ages(span: float, step: float = 0.01):
    return [k * step for k in range(round(span / step) + 1)]


def test_he_is_airborne_from_the_release_and_carries_on_the_jump_he_took_off_in():
    first = dunk_pose(0.0, FLIGHT, H, made=True)
    assert first.lift == pytest.approx(jump_pose(RISE_SECONDS)[0]) and first.lift > 0.0
    assert first.reach == 0.0 and first.slam == 0.0
    assert dunk_pose(-0.01, FLIGHT, H, made=True) is None  # the sim's jump until the release


def test_his_hands_go_over_the_rim_then_down_onto_it_as_the_ball_arrives():
    top = dunk_pose(FLIGHT - SLAM_SECONDS, FLIGHT, H, made=True)
    assert top.lift == pytest.approx(peak_lift(H), abs=1e-6)
    assert OVERHEAD * H + top.lift == pytest.approx(RIM_HEIGHT + DUNK_OVER_RIM)
    assert top.reach == pytest.approx(1.0) and top.slam == pytest.approx(0.0)
    on_rim = dunk_pose(FLIGHT, FLIGHT, H, made=True)
    assert OVERHEAD * H + on_rim.lift == pytest.approx(RIM_HEIGHT) and on_rim.slam == 1.0


def test_a_make_hangs_on_the_rim_and_a_miss_barely_touches_it():
    for made, hang in ((True, HANG_SECONDS), (False, MISS_HANG_SECONDS)):
        assert dunk_pose(FLIGHT + hang - 0.01, FLIGHT, H, made).lift == pytest.approx(hang_lift(H))
        assert dunk_pose(FLIGHT + hang + 0.05, FLIGHT, H, made).lift < hang_lift(H)


def test_he_drops_lands_and_is_done_smoothly():
    for made in (True, False):
        span = dunk_seconds(FLIGHT, H, made)
        poses = [dunk_pose(t, FLIGHT, H, made) for t in _ages(span - 0.005)]
        assert all(p is not None and p.lift >= 0.0 for p in poses)
        steps = [abs(b.lift - a.lift) for a, b in pairwise(poses)]
        assert max(steps) < 0.15  # no jumps: never faster than 15 ft/s, a fall from the rim
        assert poses[-1].lift == 0.0 and poses[-1].reach == pytest.approx(0.0, abs=0.05)
        assert dunk_pose(span + 0.01, FLIGHT, H, made) is None


def test_he_moves_in_until_his_hands_are_on_the_front_of_the_rim():
    start = Point(RIM.x + FEET, RIM.y)
    assert dunk_floor(start, RIM, H, 0.0) == start
    under = dunk_floor(start, RIM, H, 1.0)
    assert under.distance_to(RIM) == pytest.approx(GRIP_FT + 0.08 * H)


def test_the_slam_takes_the_ball_from_over_his_hands_down_into_the_rim():
    over = Joint(Point(RIM.x + 1.0, RIM.y), RIM_HEIGHT + 1.0)
    path = [slam_ball(over, RIM, g / 10) for g in range(11)]
    heights = [j.z for j in path]
    assert heights == sorted(heights, reverse=True)
    assert path[-1].at == RIM and path[-1].z == pytest.approx(RIM_HEIGHT)


def _dunk_frames(made: bool):
    """A dunk from FEET out, the sim's flight, then the make dropping or the miss off the rim;
    yields (tick, state, effects) each tick through his landing."""
    state = five_out_vs_man()
    shooter = state.player("home-5")
    spot = Point(RIM.x + FEET, RIM.y)
    shooter = replace(shooter, position=spot, target=spot, heading=math.pi)
    state = replace(state, players=tuple(shooter if p.id == "home-5" else p for p in state.players))
    launch = 100
    arrival = launch + round(FLIGHT * TICK_HZ)
    shot = BallShot("home-5", spot, RIM, launch, arrival, made, 2, dunk=True)
    after = (BallDead(RIM, RIM, arrival, arrival + 16, "away-1", "away-2", RIM) if made
             else BallLoose(RIM, Point(RIM.x + 6, RIM.y), arrival, arrival + 12, "home-5", FEET,
                            dunk=True))
    fx, prev = Effects(), replace(state, tick=launch, ball=shot)
    end = arrival + math.ceil(dunk_seconds(FLIGHT, shooter.body.height_in / 12, made) * TICK_HZ)
    for tick in range(launch, end + 2):
        cur = replace(state, tick=tick, ball=shot if tick < arrival else after)
        fx.observe(prev, cur, 0.0)
        yield tick, cur, fx, prev
        prev = cur


def test_in_the_app_the_ball_rides_his_hands_up_and_goes_down_through_the_rim_on_arrival():
    path = []
    for _, cur, fx, prev in _dunk_frames(made=True):
        p = cur.player("home-5")
        pose = fx.dunking(p)
        if isinstance(cur.ball, BallShot):
            assert pose.lift > 0.0  # airborne from the release to the slam
            fig = _figure_for(cur, cur.ball, p, p, 0.0, fx)
            path.append(slam_ball(_over_hands(fig), RIM, pose.slam))
    arrival = round(FLIGHT * TICK_HZ)
    assert len(path) == arrival
    assert max(j.z for j in path) > RIM_HEIGHT + DUNK_OVER_RIM  # up over the rim ...
    last = path[-1]  # ... and coming down into it, at its middle by the arrival
    assert RIM_HEIGHT < last.z < path[-2].z and last.at.distance_to(RIM) < GRIP_FT  # inside the ring
    assert ball_height(replace(cur, tick=fx.dunk.arrival_tick)) == pytest.approx(RIM_HEIGHT)


def test_in_the_app_he_hangs_after_a_make_and_the_slam_shakes_the_rim():
    hung = landed = None
    for tick, cur, fx, _ in _dunk_frames(made=True):
        height = cur.player("home-5").body.height_in / 12.0
        pose = fx.dunking(cur.player("home-5"))
        arrival = fx.dunk.arrival_tick
        if tick == arrival + 2:
            hung = pose.lift
            assert slam_shake(fx.dunk, RIM, tick + 0.5) != 0.0
            assert slam_shake(fx.dunk, court.RIGHT_RIM, tick + 0.5) == 0.0
        landed = pose
    assert hung == pytest.approx(hang_lift(height)) and hung > 0.0
    assert landed is None  # up on the rim, then down and done
    assert "home-5" not in fx.takeoffs  # no leftover jump after the dunk


def test_a_missed_dunk_rattles_the_rim_harder_than_a_miss():
    loose = BallLoose(RIM, Point(RIM.x + 6, RIM.y), 100, 112)
    state = replace(five_out_vs_man(), ball=loose)
    plain = abs(clank(state, RIM, 101.0))
    rattle = abs(clank(replace(state, ball=replace(loose, dunk=True)), RIM, 101.0))
    assert rattle > plain > 0.0


def test_a_stuffed_dunk_is_driven_straight_down():
    stuffed = BallLoose(Point(RIM.x + 3, RIM.y), Point(RIM.x + 8, RIM.y), 100, 110,
                        "home-5", 3.0, "away-5", dunk=True)
    state = replace(five_out_vs_man(), ball=stuffed)
    heights = [ball_height(replace(state, tick=t)) for t in range(100, 111)]
    assert heights[0] == pytest.approx(RIM_HEIGHT) and heights[-1] == pytest.approx(0.0)
    assert heights == sorted(heights, reverse=True)  # no rise off the block
    swatted = ball_height(replace(state, tick=103, ball=replace(stuffed, dunk=False)))
    assert swatted > heights[3]
