import itertools
from dataclasses import replace

import pytest

from rogue_ball import court
from rogue_ball.court import Point
from rogue_ball.render.elevation import (
    PASS_HEIGHT,
    RELEASE_HEIGHT,
    RIM_HEIGHT,
    ball_floor,
    ball_height,
    free_throw_release,
    net_stretch,
)
from rogue_ball.render.motion import SET_SECONDS
from rogue_ball.sim.setup import five_out_vs_man
from rogue_ball.sim.state import (
    BallDead,
    BallFreeThrow,
    BallInFlight,
    BallLoose,
    BallOut,
    BallShot,
)
from rogue_ball.sim.step import TICK_HZ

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


def test_a_chest_pass_leaves_and_arrives_at_chest_height_and_rises_under_gravity_between():
    """Spec change (was: a pass travels at chest height throughout). A pass flies its
    type's arc (sim/pass_types.py): half a second in the air, it rises g t^2 / 8 ft."""
    pass_ = BallInFlight("home-1", "home-2", THREE, Point(20.0, 40.0), 0, 10)
    assert ball_height(at(pass_, 0)) == pytest.approx(PASS_HEIGHT)
    assert ball_height(at(pass_, 10)) == pytest.approx(PASS_HEIGHT)
    assert ball_height(at(pass_, 5)) == pytest.approx(PASS_HEIGHT + 32.2 * 0.5 ** 2 / 8)


DROPPED = BallDead(court.LEFT_RIM, court.LEFT_RIM, 0, 16, "away-4", "away-1", Point(-2.0, 34.0))


def test_a_make_drops_through_the_net_and_bounces_lower_each_time_until_it_lies_still():
    heights = [ball_height(at(DROPPED, t)) for t in range(120)]
    assert heights[0] == pytest.approx(RIM_HEIGHT)
    assert heights[16] == pytest.approx(0.0)
    peaks = [h for a, h, b in zip(heights, heights[1:], heights[2:], strict=False) if a < h > b]
    assert len(peaks) >= 2 and all(x > y for x, y in itertools.pairwise(peaks))
    assert peaks[0] < RIM_HEIGHT / 2
    assert heights[-1] == 0.0


def test_the_net_stretches_only_while_the_make_goes_through_it():
    assert net_stretch(at(DROPPED, 0), court.LEFT_RIM) == 0.0
    assert net_stretch(at(DROPPED, 5), court.LEFT_RIM) > 0.5
    assert net_stretch(at(DROPPED, 5), court.RIGHT_RIM) == 0.0
    assert net_stretch(at(DROPPED, 40), court.LEFT_RIM) == 0.0
    assert net_stretch(five_out_vs_man(), court.LEFT_RIM) == 0.0


def test_the_inbounder_carries_the_ball_at_chest_height():
    assert ball_height(at(BallOut("away-4", "away-1", Point(-2.0, 34.0), 0), 0)) == PASS_HEIGHT


def test_a_free_throw_waits_for_the_set_shot_then_still_reaches_the_rim_on_time():
    line = Point(court.LEFT_RIM.x + 14.25, court.LEFT_RIM.y)
    ft = BallFreeThrow("home-1", line, court.LEFT_RIM, 100, 118, 2)
    assert free_throw_release(ft) == 100 + SET_SECONDS * TICK_HZ
    held = at(ft, free_throw_release(ft))
    assert ball_floor(held) == line and ball_height(held) == RELEASE_HEIGHT
    rising = at(ft, free_throw_release(ft) + 2)
    assert ball_floor(rising).x < line.x and ball_height(rising) > RELEASE_HEIGHT
    arrived = at(ft, 118)
    assert ball_floor(arrived) == court.LEFT_RIM and ball_height(arrived) == pytest.approx(RIM_HEIGHT)
