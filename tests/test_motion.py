import math
from dataclasses import replace

import pytest

from rogue_ball.court import Point
from rogue_ball.render.figure import Gait
from rogue_ball.render.motion import (
    DIP,
    DIP_SECONDS,
    FOLLOW_SECONDS,
    HANDLER_STANCE,
    JUMP_FT,
    JUMP_SECONDS,
    LAND_SECONDS,
    MAX_LEAN,
    OFF_BALL_STANCE,
    ON_BALL_STANCE,
    RISE_SECONDS,
    SET_DIP,
    SET_SECONDS,
    crouch_target,
    dribble_hand,
    ease,
    gait,
    jump_pose,
    lean_target,
    set_shot_pose,
    stance_depth,
    takeoff_tick,
)
from rogue_ball.sim.setup import five_out_vs_man
from rogue_ball.sim.state import BallLoose
from rogue_ball.sim.step import TICK_HZ


def test_a_jump_dips_flies_and_lands():
    assert jump_pose(-DIP_SECONDS - 0.01) == (0.0, 0.0)
    lift, crouch = jump_pose(-0.01)
    assert lift == 0.0 and crouch == pytest.approx(DIP, abs=0.05)  # deepest just before take-off
    assert jump_pose(JUMP_SECONDS / 2)[0] == pytest.approx(JUMP_FT)  # the peak, legs straight
    assert jump_pose(JUMP_SECONDS / 2)[1] == 0.0
    assert jump_pose(JUMP_SECONDS + 0.01)[0] == 0.0 and jump_pose(JUMP_SECONDS + 0.01)[1] > 0.0
    assert jump_pose(JUMP_SECONDS + LAND_SECONDS) == (0.0, 0.0)


def test_the_lean_follows_the_acceleration_and_is_capped():
    small = lean_target(Point(10.0, 0.0), 6.5)
    assert small.x > 0.0 and small.y == 0.0
    big = lean_target(Point(0.0, -1000.0), 6.5)
    assert big.y < 0.0 and math.hypot(big.x, big.y) == pytest.approx(MAX_LEAN * 6.5)
    assert lean_target(Point(0.0, 0.0), 6.5) == Point(0.0, 0.0)


def test_defenders_sit_deepest_on_the_ball_and_the_handler_a_little():
    state = five_out_vs_man()
    assert stance_depth(state, state.player("away-1")) == ON_BALL_STANCE  # on the handler
    assert stance_depth(state, state.player("away-2")) == OFF_BALL_STANCE  # near his man
    assert stance_depth(state, state.player("home-1")) == HANDLER_STANCE  # dribbling
    assert stance_depth(state, state.player("home-2")) == 0.0  # offense off the ball


def test_nobody_sits_in_a_stance_while_a_miss_is_loose():
    state = replace(five_out_vs_man(), ball=BallLoose(Point(5.25, 25.0), Point(10.0, 25.0), 0, 10))
    assert all(stance_depth(state, p) == 0.0 for p in state.players)


def test_sliding_keeps_the_crouch_and_running_stands_him_up():
    assert crouch_target(1.0, Point(0.0, 0.0), 0.0) == 1.0
    slide = crouch_target(1.0, Point(0.0, 8.0), 0.0)  # facing +x, moving sideways
    run = crouch_target(1.0, Point(8.0, 0.0), 0.0)  # straight ahead
    back = crouch_target(1.0, Point(-8.0, 0.0), 0.0)  # backpedalling
    assert slide == 1.0 and run == back == 0.0


def test_ease_closes_most_of_the_gap_over_a_few_time_constants():
    assert ease(0.0, 1.0, 0.0, 0.1) == 0.0
    assert 0.0 < ease(0.0, 1.0, 0.05, 0.1) < 1.0
    assert ease(0.0, 1.0, 0.5, 0.1) == pytest.approx(1.0, abs=0.01)


def test_a_shooter_leaves_the_floor_just_before_his_release():
    state = five_out_vs_man()
    shooting = replace(state, ball=replace(state.ball, shot_at=state.tick + 4))
    assert takeoff_tick(shooting, state.player("home-1")) == pytest.approx(
        state.tick + 4 - RISE_SECONDS * TICK_HZ)
    assert takeoff_tick(state, state.player("home-1")) is None  # not shooting


def test_a_set_shot_carries_the_ball_up_with_a_knee_dip_and_follows_through():
    assert set_shot_pose(-0.1) == (0.0, 0.0)  # at the chest, standing, until it starts
    raised, crouch = set_shot_pose(SET_SECONDS / 2)
    assert 0.0 < raised < 1.0 and crouch == pytest.approx(SET_DIP)  # half way up, knees bent
    assert set_shot_pose(SET_SECONDS) == (1.0, 0.0)  # released over his head
    assert set_shot_pose(SET_SECONDS + FOLLOW_SECONDS / 2) == (1.0, 0.0)  # follow-through
    assert set_shot_pose(SET_SECONDS + FOLLOW_SECONDS) is None


def test_the_gait_reads_the_run_against_the_hips_not_the_eyes():
    hips = 0.0  # squared to +x
    assert gait(Point(0.0, 0.0), hips) is Gait.STAND
    assert gait(Point(8.0, 1.0), hips) is Gait.RUN
    assert gait(Point(1.0, 8.0), hips) is Gait.SLIDE
    assert gait(Point(-1.0, -8.0), hips) is Gait.SLIDE
    assert gait(Point(-8.0, 1.0), hips) is Gait.BACKPEDAL
    assert gait(Point(-8.0, 1.0), math.pi) is Gait.RUN  # hips opened to run back


def test_the_dribble_belongs_in_the_hand_away_from_the_guard():
    state = five_out_vs_man()
    holder = replace(state.player("home-1"), position=Point(60.0, 25.0), heading=0.0, hips=None)
    guard = state.player("away-1")
    on_left = replace(guard, position=Point(63.0, 27.0))  # facing +x, his left is +y
    on_right = replace(guard, position=Point(63.0, 23.0))
    ahead = replace(guard, position=Point(63.0, 25.3))
    assert dribble_hand(holder, on_left, -1.0) == 1.0  # the right hand
    assert dribble_hand(holder, on_right, 1.0) == -1.0
    assert dribble_hand(holder, ahead, -1.0) == -1.0  # straight ahead: where it is
    assert dribble_hand(holder, None, -1.0) == -1.0
    squared_back = replace(holder, hips=math.pi)  # sides go by his hips
    assert dribble_hand(squared_back, on_left, 1.0) == -1.0
