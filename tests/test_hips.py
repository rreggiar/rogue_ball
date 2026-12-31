import math
from dataclasses import replace

import pytest

from rogue_ball.court import Point
from rogue_ball.sim.contact import separate
from rogue_ball.sim.hips import (
    BACKPEDAL,
    HIP_TURN,
    SLIDE,
    STANCE_BACK,
    hip_past,
    in_gait,
    in_stance,
    update_hips,
)
from rogue_ball.sim.movement import update_movement
from rogue_ball.sim.setup import five_out_vs_man
from rogue_ball.sim.state import BallHeld
from rogue_ball.sim.step import DT


def test_ahead_of_his_hips_he_runs_at_full_pace():
    assert in_gait(0.0, Point(10.0, 0.0), 10.0) == Point(10.0, 0.0)


def test_across_his_hips_he_slides_and_back_over_his_heels_he_backpedals():
    assert in_gait(0.0, Point(0.0, 10.0), 10.0).y == pytest.approx(SLIDE * 10.0)
    assert in_gait(0.0, Point(-10.0, 0.0), 10.0).x == pytest.approx(-BACKPEDAL * 10.0)


def test_giving_ground_he_still_slides_across_at_his_full_slide():
    v = in_gait(0.0, Point(-10.0, 10.0), 10.0)
    assert v.x == pytest.approx(-BACKPEDAL * 10.0)
    assert v.y == pytest.approx(SLIDE * 10.0)


def test_the_gait_turns_with_his_hips():
    v = in_gait(math.pi / 2, Point(0.0, -10.0), 10.0)  # hips up the floor, run down it
    assert v.x == pytest.approx(0.0, abs=1e-9) and v.y == pytest.approx(-BACKPEDAL * 10.0)


def facing_off(gap=3.0):
    """home-1 holding the ball 25 ft from the rim, away-1 `gap` feet in front of him on
    the line to the rim, hips square to it."""
    state = five_out_vs_man()
    rim = state.basket
    toward = -1.0 if rim.x < 47.0 else 1.0
    one = replace(state.player("home-1"), position=Point(rim.x - toward * 25.0, rim.y))
    guard = replace(state.player("away-1"), assignment=one.id,
                    position=Point(one.position.x + toward * gap, rim.y),
                    hips=rim.angle_to(one.position))
    players = tuple({one.id: one, guard.id: guard}.get(p.id, p) for p in state.players)
    return replace(state, players=players, ball=BallHeld(one.id)), toward


def test_square_in_front_of_his_man_the_ball_defender_is_in_stance():
    state, _ = facing_off()
    guard = state.player("away-1")
    assert in_stance(state, guard) == state.player("home-1")
    assert not hip_past(guard, state.player("home-1"))


def test_once_the_handler_is_past_his_hip_he_is_out_of_stance():
    state, toward = facing_off()
    guard = state.player("away-1")
    one = replace(state.player("home-1"),
                  position=Point(guard.position.x + toward * 1.0, guard.position.y + 2.0))
    state = replace(state, players=tuple(one if p.id == one.id else p for p in state.players))
    assert hip_past(guard, one) and in_stance(state, guard) is None


def test_hips_turn_at_their_share_of_his_turn_rate():
    state = five_out_vs_man()
    p = state.player("home-2")
    p = replace(p, hips=0.0, target=Point(p.position.x, p.position.y + 30.0))  # a quarter turn
    state = replace(state, players=tuple(p if o.id == p.id else o for o in state.players))
    turned = update_hips(state, DT).player(p.id)
    assert turned.hips == pytest.approx(HIP_TURN * p.turn_rate * DT)
    assert turned.heading == p.heading  # his eyes are another matter


def test_a_defender_square_in_front_holds_a_driver_to_his_backpedal():
    """The contain from bodies alone: home-1 drives straight at the rim into away-1, who
    stays 3 ft goal side of him. Once they meet, the driver gains ground at about the
    guard's backpedal in stance (contact pushes him a little past it), not at his own pace.
    (2026-12-31, fix/hips-follow-eyes: the stance's retreat is STANCE_BACK, split from an
    upright man's BACKPEDAL; same spec, renamed share.)"""
    state, toward = facing_off()
    rim = state.basket
    one, guard = state.player("home-1"), state.player("away-1")
    players = tuple(replace(p, target=rim) if p.id == one.id
                    else replace(p, target=p.position) for p in state.players)
    state = replace(state, players=players)
    to_rim = []
    for _ in range(30):
        driver = state.player(one.id)
        stay = Point(driver.position.x + toward * 3.0, driver.position.y)
        state = replace(state, tick=state.tick + 1, players=tuple(
            replace(p, target=stay) if p.id == guard.id else p for p in state.players))
        state = separate(update_movement(update_hips(state, DT), DT))
        to_rim.append(state.player(one.id).position.distance_to(rim))
    met = 10  # ticks: they are in contact by then
    pace = (to_rim[met] - to_rim[-1]) / ((len(to_rim) - 1 - met) * DT)
    assert in_stance(state, state.player(guard.id)) is not None
    assert pace <= 1.5 * STANCE_BACK * guard.max_speed < 0.5 * one.max_speed
