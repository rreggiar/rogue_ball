import random
from dataclasses import replace

import pytest

from rogue_ball.court import Point
from rogue_ball.sim.breaks import outlet_spot, wants_outlet
from rogue_ball.sim.commands import SetHandlers, SetInbounder
from rogue_ball.sim.events import CommandRejected, HandlersSet
from rogue_ball.sim.inbound import dead_ball, five_seconds
from rogue_ball.sim.possession import change_possession
from rogue_ball.sim.setup import five_out_vs_man
from rogue_ball.sim.shot_clock import violation
from rogue_ball.sim.state import BallOut, Team
from rogue_ball.sim.step import TICK_HZ, step


def handled(team, primary, secondary, state=None):
    """`team` calls `primary` and `secondary` as its handlers."""
    state = state or five_out_vs_man()
    return step(state, [SetHandlers(team, primary, secondary)], random.Random(0)).state


def test_the_handlers_call_is_set_and_reported():
    result = step(five_out_vs_man(), [SetHandlers(Team.AWAY, 3, 1)], random.Random(0))
    assert result.state.handlers[Team.AWAY] == (3, 1)
    assert result.state.handlers[Team.HOME] == (1, 2)
    assert HandlersSet(1, "away", 3, 1) in result.events


@pytest.mark.parametrize("primary,secondary", [(0, 1), (1, 6), (2, 2)])
def test_handlers_must_be_two_different_slots(primary, secondary):
    events = step(five_out_vs_man(), [SetHandlers(Team.AWAY, primary, secondary)],
                  random.Random(0)).events
    assert any(isinstance(e, CommandRejected) for e in events)


def test_the_primary_handler_receives_the_throw_in_after_a_make():
    ball = dead_ball(handled(Team.AWAY, 3, 1), TICK_HZ).ball
    assert ball.receiver == "away-3" and ball.inbounder != "away-3"


def test_the_secondary_receives_when_the_primary_takes_it_out():
    state = handled(Team.AWAY, 3, 1)
    state = step(state, [SetInbounder(Team.AWAY, 3)], random.Random(0)).state
    ball = dead_ball(state, TICK_HZ).ball
    assert (ball.inbounder, ball.receiver) == ("away-3", "away-1")


def test_a_five_second_turnover_is_thrown_in_to_the_other_team_s_primary():
    state = handled(Team.AWAY, 4, 2, handled(Team.HOME, 2, 1))
    state = dead_ball(state, TICK_HZ)  # away throws it in: home takes the count's turnover
    spot = Point(-2.0, 20.0)
    state = replace(state, ball=BallOut("away-4", "away-2", spot, state.tick))
    state, _ = five_seconds(state)
    assert state.offense is Team.HOME and state.ball.receiver == "home-2"


def test_a_shot_clock_violation_is_thrown_in_to_the_other_team_s_primary():
    state = handled(Team.AWAY, 5, 3)
    state, _ = violation(state)  # home held it too long
    assert state.offense is Team.AWAY and state.ball.receiver == "away-5"


def test_the_primary_handler_is_the_outlet_man():
    state = handled(Team.AWAY, 3, 1, five_out_vs_man(Team.HOME))
    state = change_possession(state, Team.AWAY, "away-5")  # away-5 takes the defensive board
    assert wants_outlet(state)
    state = step(state, [], random.Random(0)).state
    assert state.player("away-3").target == outlet_spot(state, state.player("away-5").position.y)


def test_no_outlet_when_the_primary_handler_has_the_board():
    state = handled(Team.AWAY, 3, 1, five_out_vs_man(Team.HOME))
    assert not wants_outlet(change_possession(state, Team.AWAY, "away-3"))
    assert wants_outlet(change_possession(state, Team.AWAY, "away-1"))
