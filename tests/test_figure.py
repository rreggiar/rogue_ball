import math

import pytest

from rogue_ball.court import Point
from rogue_ball.render.figure import (
    DRIBBLE_SECONDS,
    HEAD_CENTRE,
    Arms,
    Joint,
    cycle_length,
    dribble_bounce,
    dribble_height,
    figure,
    knee,
    phase_step,
    raise_arms,
    stride_amount,
)

SPOT = Point(30.0, 25.0)


def test_the_figure_scales_with_body_height():
    short, tall = figure(SPOT, 0.0, 0.0, 6.0, 0.0, 0.0), figure(SPOT, 0.0, 0.0, 7.0, 0.0, 0.0)
    assert short.head.z == pytest.approx(HEAD_CENTRE * 6.0)
    assert tall.head.z > short.head.z
    assert all(f.z == 0.0 for f in short.feet)


def test_standing_still_the_feet_sit_either_side_of_the_spot():
    fig = figure(SPOT, 0.0, 0.0, 6.5, 1.3, 0.0)
    left, right = fig.feet
    assert left.at.x == pytest.approx(SPOT.x) == pytest.approx(right.at.x)
    assert left.at.y > SPOT.y > right.at.y  # facing +x, his left is +y


def test_running_swings_the_legs_apart_along_the_way_he_moves():
    sideways = math.pi / 2  # facing +x, sliding toward +y
    fig = figure(SPOT, 0.0, sideways, 6.5, math.pi / 2, 1.0)
    left, right = fig.feet
    assert left.at.y - right.at.y > 2.0  # a wide stride along y
    assert left.at.x == pytest.approx(right.at.x)


def test_the_swinging_foot_is_off_the_floor_and_the_planted_one_on_it():
    fig = figure(SPOT, 0.0, 0.0, 6.5, 0.0, 1.0)  # cos(0) = 1: the left foot travels forward
    assert fig.feet[0].z > 0.0
    assert fig.feet[1].z == 0.0


def test_a_jump_lifts_the_whole_figure_and_shooting_raises_the_hands_over_the_head():
    fig = figure(SPOT, 0.0, 0.0, 6.5, 0.0, 0.0, lift=2.0, arms=Arms.UP)
    assert all(f.z == 2.0 for f in fig.feet)
    assert all(hand.z > fig.head.z for hand in fig.hands)


def test_stride_amount_grows_with_speed_and_tops_out():
    assert stride_amount(0.0) == 0.0
    assert 0.0 < stride_amount(5.0) < stride_amount(10.0) < 1.0
    assert stride_amount(30.0) == 1.0


def test_the_phase_advances_with_distance_and_a_taller_man_takes_longer_strides():
    assert phase_step(0.0, 6.5) == 0.0
    assert phase_step(1.0, 7.0) < phase_step(1.0, 6.0)


def test_a_dribble_leaves_the_hand_hits_the_floor_and_comes_back():
    assert dribble_height(0.0, 3.0) == pytest.approx(3.0)
    assert dribble_height(DRIBBLE_SECONDS / 2, 3.0) == pytest.approx(0.0, abs=1e-9)
    assert dribble_height(DRIBBLE_SECONDS, 3.0) == pytest.approx(3.0)


def test_a_faster_runner_covers_more_ground_per_stride():
    walk, run = phase_step(1.0, 6.5, 0.2), phase_step(1.0, 6.5, 1.0)
    assert walk > run > 0.0  # same distance, fewer (longer) strides at a run
    assert cycle_length(6.5, 1.0) > cycle_length(6.5, 0.0)


def test_the_knee_bends_out_further_the_closer_the_foot_is_to_the_hip():
    hip = Joint(SPOT, 3.4)
    straight = knee(hip, Joint(SPOT, 3.4 - 2 * 1.7), 3.4, 0.0)
    bent = knee(hip, Joint(SPOT, 1.0), 3.4, 0.0)
    assert straight.at.x == pytest.approx(SPOT.x)
    assert bent.at.x > SPOT.x  # out toward heading 0
    bone = math.dist((hip.at.x, hip.z), (bent.at.x, bent.z))
    assert bone == pytest.approx(1.7)


def test_a_crouch_lowers_the_hips_and_widens_the_feet():
    up, down = figure(SPOT, 0.0, 0.0, 6.5, 0.0, 0.0), figure(SPOT, 0.0, 0.0, 6.5, 0.0, 0.0, crouch=1.0)
    assert down.head.z < up.head.z
    width = lambda f: abs(f.feet[0].at.y - f.feet[1].at.y)
    assert width(down) > width(up)
    assert all(f.z == 0.0 for f in down.feet)


def test_a_lean_tips_the_head_over_the_hips():
    fig = figure(SPOT, 0.0, 0.0, 6.5, 0.0, 0.0, lean=Point(0.4, 0.0))
    assert fig.head.at.x > SPOT.x + 0.3


def test_the_dribble_bounce_matches_the_timed_dribble():
    for s in (0.0, 0.1, 0.25, 0.4):
        assert dribble_bounce(2 * math.pi * s / DRIBBLE_SECONDS, 2.6) == pytest.approx(
            dribble_height(s, 2.6))


def test_raising_the_arms_moves_only_the_arms_from_the_chest_to_over_the_head():
    chest = figure(SPOT, 0.0, 0.0, 6.5, 0.0, 0.0, arms=Arms.CHEST)
    up = figure(SPOT, 0.0, 0.0, 6.5, 0.0, 0.0, arms=Arms.UP)
    assert raise_arms(chest, up, 0.0) == chest
    assert raise_arms(chest, up, 1.0).hands == up.hands
    half = raise_arms(chest, up, 0.5)
    assert chest.hands[0].z < half.hands[0].z < up.hands[0].z
    assert half.feet == chest.feet and half.head == chest.head
