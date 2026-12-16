import math

import pytest

from rogue_ball.court import Point
from rogue_ball.render.figure import (
    DRIBBLE_SECONDS,
    HEAD_CENTRE,
    Arms,
    dribble_height,
    figure,
    phase_step,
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
