from dataclasses import replace

import pytest

from rogue_ball.court import Point
from rogue_ball.render.effects import Effects
from rogue_ball.render.figure import Joint
from rogue_ball.render.passes import flight_point, pass_point, pass_progress, shown_ball
from rogue_ball.sim.setup import five_out_vs_man
from rogue_ball.sim.state import BallHeld, BallInFlight

PASS = BallInFlight("home-1", "home-2", Point(0.0, 30.0), Point(20.0, 30.0), 10, 20)


def _states(a_ball, b_ball):
    a = replace(five_out_vs_man(), tick=10, ball=a_ball)
    return a, replace(a, tick=11, ball=b_ball)


def test_a_throw_shows_the_ball_held_until_the_throw_tick_ends():
    held = BallHeld("home-1", picked_up=True)
    assert shown_ball(*_states(held, PASS)) is held


def test_a_catch_shows_the_ball_in_the_air_until_the_catch_tick_ends():
    assert shown_ball(*_states(PASS, BallHeld("home-2"))) is PASS


def test_a_ball_staying_in_the_air_is_shown_as_it_is():
    assert shown_ball(*_states(PASS, PASS)) is PASS


def test_progress_runs_from_the_throw_to_the_catch_and_stops_there():
    assert pass_progress(PASS, 10.0) == 0.0
    assert pass_progress(PASS, 15.0) == pytest.approx(0.5)
    assert pass_progress(PASS, 25.0) == 1.0


def test_the_ball_leaves_one_pair_of_hands_and_arrives_in_the_other():
    src, dst = Joint(Point(0.0, 30.0), 4.0), Joint(Point(20.0, 34.0), 4.5)
    assert pass_point(src, dst, 0.0) == src
    assert pass_point(src, dst, 1.0).at.x == pytest.approx(20.0)
    assert pass_point(src, dst, 1.0).z == pytest.approx(4.5)


def test_a_pass_flies_the_line_it_was_thrown_and_finishes_in_the_hands():
    """Spec change (was: the ball homes on the receiver where he is now). Passes are led
    and the receiver runs to the ball, so homing on him bent the drawn ball (user report);
    it flies the thrown line and closes on his hands only at the end."""
    src, dst = Joint(Point(0.0, 31.0), 4.0), Joint(Point(20.0, 34.0), 4.5)
    mid = flight_point(PASS.start, PASS.end, src, dst, 0.5)
    assert mid.at.y < 31.0  # near the line (30); homing on him put it at 32.5
    assert flight_point(PASS.start, PASS.end, src, dst, 0.0) == src
    end = flight_point(PASS.start, PASS.end, src, dst, 1.0)
    assert (end.at.x, end.at.y, end.z) == pytest.approx((20.0, 34.0, 4.5))


def test_a_pass_is_lofted_mid_flight():
    src, dst = Joint(Point(0.0, 30.0), 4.0), Joint(Point(20.0, 30.0), 4.0)
    assert pass_point(src, dst, 0.5).z > 4.0


def test_effects_note_when_the_ball_changed_hands_on_screen():
    a, b = _states(PASS, BallHeld("home-2"))
    fx = Effects()
    fx.observe(a, a, 0.0)
    assert fx.carrier is None
    fx.observe(a, b, 0.5)
    assert fx.carrier is None  # still in the air on screen
    c = replace(b, tick=12)
    fx.observe(b, c, 0.25)
    assert fx.carrier == "home-2"
    assert fx.carried_since == pytest.approx(11.25)
