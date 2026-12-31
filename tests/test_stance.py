import math
import random

import pytest

from rogue_ball.court import Point
from rogue_ball.fastcopy import replace
from rogue_ball.sim.setup import five_out_vs_man
from rogue_ball.sim.stance import (
    DROP_STEP,
    ball_guard,
    choose_lead,
    hip_turn_rate,
    run_side,
    set_lead,
)
from rogue_ball.sim.step import step


def placed(state, **spots):
    """`state` with each named player (home_1=...) moved to his spot, standing."""
    moved = {k.replace("_", "-"): v for k, v in spots.items()}
    return replace(state, players=tuple(
        replace(p, position=moved[p.id], velocity=Point(0.0, 0.0)) if p.id in moved else p
        for p in state.players))


def rated(state, pid, on_ball_d):
    """`state` with `pid`'s on-ball D set to `on_ball_d`."""
    return replace(state, players=tuple(
        replace(p, profile=replace(p.profile, on_ball_d=on_ball_d)) if p.id == pid else p
        for p in state.players))


def duel_at(handler: Point, helpers: list[Point]):
    """home-1 with the ball at `handler` (the rim is at the left, x = 5.25), away-1 3 ft
    goal side of him, away-2..5 at `helpers`."""
    state = five_out_vs_man()
    rim = state.basket
    ux, uy = rim.x - handler.x, rim.y - handler.y
    n = math.hypot(ux, uy)
    guard = Point(handler.x + 3.0 * ux / n, handler.y + 3.0 * uy / n)
    spots = {"home_1": handler, "away_1": guard}
    spots.update({f"away_{i}": h for i, h in enumerate(helpers, start=2)})
    return placed(state, **spots)


AT_THE_RIM = [Point(6.0, 25.0)] * 4  # help with no side: on the handler's line to the rim


def test_top_of_the_key_with_even_help_plays_square():
    state = duel_at(Point(31.25, 25.0), AT_THE_RIM)
    assert choose_lead(state, state.player("away-1")) == pytest.approx(0.0, abs=1e-9)


def test_near_a_sideline_the_back_foot_gives_up_the_sideline():
    # Facing out at the handler, the y = 0 sideline is on the defender's right.
    low = duel_at(Point(25.0, 3.0), AT_THE_RIM)
    high = duel_at(Point(25.0, 47.0), AT_THE_RIM)
    assert choose_lead(low, low.player("away-1")) < -0.5  # left foot up: middle taken away
    assert choose_lead(high, high.player("away-1")) > 0.5  # right foot up


def test_near_the_baseline_the_back_foot_gives_up_the_baseline():
    # A handler on the right block's short corner: the baseline is the defender's left.
    state = duel_at(Point(8.0, 40.0), AT_THE_RIM)
    rim = state.basket
    handler = state.player("home-1").position
    out = math.atan2(handler.y - rim.y, handler.x - rim.x)
    left = (math.cos(out + math.pi / 2), math.sin(out + math.pi / 2))
    assert left[0] < 0.0  # his left runs toward the baseline
    assert choose_lead(state, state.player("away-1")) > 0.0  # right foot up


def test_help_on_one_side_gives_up_that_side():
    right_help = duel_at(Point(31.25, 25.0), [Point(15.0, 12.0)] * 4)
    left_help = duel_at(Point(31.25, 25.0), [Point(15.0, 38.0)] * 4)
    assert choose_lead(right_help, right_help.player("away-1")) < 0.0
    assert choose_lead(left_help, left_help.player("away-1")) > 0.0


def test_a_better_defender_sets_his_foot_more_fully():
    state = duel_at(Point(31.25, 25.0), [Point(15.0, 20.0)] * 4)  # a slight lean
    leads = []
    for r in (0.1, 0.5, 0.9):
        graded = rated(state, "away-1", r)
        leads.append(abs(choose_lead(graded, graded.player("away-1"))))
    assert 0.0 < leads[0] < leads[1] < leads[2] <= 1.0


def test_only_the_balls_guard_sets_a_foot():
    state = duel_at(Point(25.0, 3.0), AT_THE_RIM)
    state = replace(state, players=tuple(replace(p, lead=0.7) for p in state.players))
    led = set_lead(state)
    assert ball_guard(led).id == "away-1"
    assert led.player("away-1").lead < -0.5
    assert all(p.lead == 0.0 for p in led.players if p.id != "away-1")


def test_a_picked_up_dribble_has_no_guard_in_stance():
    state = duel_at(Point(25.0, 3.0), AT_THE_RIM)
    state = replace(state, ball=replace(state.ball, picked_up=True))
    assert ball_guard(state) is None
    assert all(p.lead == 0.0 for p in set_lead(state).players)


def test_the_step_sets_the_guards_foot():
    state = duel_at(Point(25.0, 3.0), AT_THE_RIM)
    after = step(state, [], random.Random(0)).state
    assert after.player("away-1").lead < -0.5


def test_run_side_is_signed_to_his_right():
    p = replace(five_out_vs_man().player("away-1"), heading=0.0, hips=0.0)
    assert run_side(p, -math.pi / 2) == pytest.approx(1.0)  # slide right
    assert run_side(p, math.pi / 2) == pytest.approx(-1.0)
    assert run_side(p, 0.0) == pytest.approx(0.0)
    assert run_side(p, math.pi) == pytest.approx(0.0, abs=1e-9)


def test_hips_open_faster_to_the_back_foot_and_slower_over_the_lead_foot():
    p = replace(five_out_vs_man().player("away-1"), heading=0.0, hips=0.0, lead=1.0)
    right, left = -math.pi / 2, math.pi / 2
    assert hip_turn_rate(p, right) == pytest.approx(p.turn_rate * (1 - DROP_STEP))
    assert hip_turn_rate(p, left) == pytest.approx(p.turn_rate * (1 + DROP_STEP))
    half = replace(p, lead=-0.5)
    assert hip_turn_rate(half, right) == pytest.approx(p.turn_rate * (1 + DROP_STEP / 2))
    square = replace(p, lead=0.0)
    assert hip_turn_rate(square, right) == hip_turn_rate(square, left) == p.turn_rate
    assert hip_turn_rate(p, 0.0) == p.turn_rate  # no turn
