from dataclasses import replace

import pytest

from rogue_ball import court
from rogue_ball.court import Point
from rogue_ball.render.elevation import PASS_HEIGHT, RELEASE_HEIGHT, RIM_HEIGHT, ball_height
from rogue_ball.sim.setup import five_out_vs_man
from rogue_ball.sim.state import BallInFlight, BallLoose, BallShot

THREE = Point(court.LEFT_RIM.x + 24.0, court.LEFT_RIM.y)


def at(ball, tick):
    return replace(five_out_vs_man(), ball=ball, tick=tick)


def test_a_held_ball_is_not_lifted():
    assert ball_height(five_out_vs_man()) == 0.0


def test_a_shot_leaves_the_hand_arcs_over_the_rim_and_drops_in():
    shot = BallShot("home-1", THREE, court.LEFT_RIM, 0, 20, made=True, points=3)
    heights = [ball_height(at(shot, t)) for t in range(21)]
    assert heights[0] == pytest.approx(RELEASE_HEIGHT)
    assert heights[-1] == pytest.approx(RIM_HEIGHT)
    assert max(heights) > RIM_HEIGHT + 4.0  # a real arc, not a line drive
    assert heights[-2] > heights[-1]  # coming down into the rim


def test_a_miss_falls_off_the_rim_to_the_floor_and_stays_there():
    loose = BallLoose(court.LEFT_RIM, Point(15.0, 20.0), 0, 10)
    assert ball_height(at(loose, 0)) == pytest.approx(RIM_HEIGHT)
    assert ball_height(at(loose, 10)) == pytest.approx(0.0)
    assert ball_height(at(loose, 30)) == pytest.approx(0.0)


def test_a_pass_travels_at_chest_height():
    pass_ = BallInFlight("home-1", "home-2", THREE, Point(20.0, 40.0), 0, 10)
    assert ball_height(at(pass_, 5)) == PASS_HEIGHT
