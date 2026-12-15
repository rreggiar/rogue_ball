import math
from dataclasses import replace

import pytest

from rogue_ball.court import Point
from rogue_ball.sim.facing import target_heading
from rogue_ball.sim.setup import five_out_vs_man
from rogue_ball.sim.state import Team
from rogue_ball.sim.vision import VISION_HALF_ANGLE, pistols_heading, sees


def looking_east():
    state = five_out_vs_man()
    return replace(state.player("away-1"), position=Point(40, 25), heading=0.0)


@pytest.mark.parametrize("deg, seen", [(0, True), (74, True), (76, False), (180, False)])
def test_vision_cone(deg, seen):
    p = looking_east()
    a = math.radians(deg)
    assert sees(p, Point(40 + 10 * math.cos(a), 25 + 10 * math.sin(a))) is seen


def test_pistols_splits_ball_and_man_when_they_fit():
    h = pistols_heading(Point(0, 0), ball=Point(10, 0), man=Point(0, 10))  # 90 deg apart
    assert h == pytest.approx(math.radians(45))


def test_pistols_gives_up_when_too_far_apart():
    assert pistols_heading(Point(0, 0), ball=Point(10, 0), man=Point(-10, 1)) is None
    assert 2 * VISION_HALF_ANGLE < math.pi  # the case above is beyond the cone


def test_defender_facing_policy():
    state = five_out_vs_man()
    on_ball = state.player("away-1")
    man = state.player("home-1").position
    assert target_heading(state, on_ball) == pytest.approx(on_ball.position.angle_to(man))
    helper = state.player("away-4")  # corner defender: sees both ball and man
    th = target_heading(state, helper)
    ball = state.player("home-1").position
    for point in (ball, state.player("home-4").position):
        assert sees(replace(helper, heading=th), point)
    # a man behind the defender, opposite the ball: the defender watches the ball
    behind = replace(state, players=tuple(
        replace(p, position=Point(helper.position.x - 6, helper.position.y + 1))
        if p.id == "home-4" else p for p in state.players))
    assert target_heading(behind, behind.player("away-4")) == pytest.approx(
        helper.position.angle_to(ball))
    assert state.calls[Team.AWAY].value == "man"
