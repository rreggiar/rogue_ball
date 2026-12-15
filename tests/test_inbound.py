import math
import random
from dataclasses import replace

from rogue_ball import court
from rogue_ball.court import Point
from rogue_ball.sim.commands import Drive, Pass, SetInbounder, Shoot
from rogue_ball.sim.events import CommandRejected, Inbounded, PassCaught
from rogue_ball.sim.inbound import (
    REACH_SECONDS,
    dead_ball,
    inbound_targets,
    meet_spot,
    resolve_inbound,
)
from rogue_ball.sim.possession import spot_for
from rogue_ball.sim.setup import five_out_vs_man
from rogue_ball.sim.state import BallDead, BallHeld, BallOut, Team
from rogue_ball.sim.step import TICK_HZ, step

RIM = court.LEFT_RIM  # home scores here; away throws it in from behind this baseline


def made_basket():
    """Home has just scored; away-4 is nearest the rim (away-1, the point guard, is not
    a candidate to inbound)."""
    state = five_out_vs_man()
    spots = {"away-4": Point(8.0, 22.0), "away-1": Point(7.0, 27.0)}
    players = tuple(replace(p, position=spots.get(p.id, p.position)) for p in state.players)
    return dead_ball(replace(state, players=players), TICK_HZ)


def test_a_make_goes_dead_under_the_rim_for_the_other_team():
    state = made_basket()
    ball = state.ball
    assert state.offense is Team.AWAY and state.transition
    assert isinstance(ball, BallDead) and ball.start == ball.end == RIM
    assert (ball.inbounder, ball.receiver) == ("away-4", "away-1")
    assert ball.spot.x < 0.0  # out of bounds, behind the baseline


def test_a_dead_ball_cannot_be_shot_passed_or_driven():
    state = made_basket()
    cmds = [Shoot("away-4"), Pass("away-4", "away-1"), Drive("away-4")]
    events = step(state, cmds, random.Random(0)).events
    assert sum(isinstance(e, CommandRejected) for e in events) == 3


def test_the_inbounder_takes_it_out_of_the_net_once_it_is_in_reach():
    state = made_basket()
    state = replace(state, players=tuple(replace(p, position=RIM) if p.id == "away-4" else p
                                         for p in state.players))
    reach = state.ball.launch_tick + math.ceil(REACH_SECONDS * TICK_HZ)
    early, _ = resolve_inbound(replace(state, tick=reach - 1), TICK_HZ)
    caught, _ = resolve_inbound(replace(state, tick=reach), TICK_HZ)
    assert isinstance(early.ball, BallDead) and isinstance(caught.ball, BallOut)
    assert reach < state.ball.arrival_tick  # before it reaches the floor


def test_the_point_guard_comes_back_to_meet_the_ball():
    state = inbound_targets(made_basket())
    assert state.player("away-1").target == meet_spot(state.ball.spot)
    assert state.player("away-4").target == state.ball.end


def test_the_inbounder_steps_out_and_throws_it_in_to_the_point_guard():
    state, rng, thrown_from = made_basket(), random.Random(0), None
    for _ in range(8 * TICK_HZ):
        prev = state
        result = step(state, [], rng)
        state = result.state
        if any(isinstance(e, Inbounded) for e in result.events):
            thrown_from = prev.player("away-4").position
        if any(isinstance(e, PassCaught) for e in result.events):
            break
    assert thrown_from is not None and thrown_from.x < 0.0
    assert state.ball == BallHeld("away-1")
    assert state.player("away-1").target == spot_for(state.player("away-1"))


def chosen(slot):
    """Away sets its inbounder to `slot`, then home scores."""
    state = step(five_out_vs_man(), [SetInbounder(Team.AWAY, slot)], random.Random(0)).state
    return dead_ball(state, TICK_HZ).ball


def test_a_team_can_choose_its_inbounder_and_the_1_receives():
    ball = chosen(5)
    assert (ball.inbounder, ball.receiver) == ("away-5", "away-1")


def test_when_the_1_inbounds_the_2_receives():
    ball = chosen(1)
    assert (ball.inbounder, ball.receiver) == ("away-1", "away-2")


def test_no_choice_means_the_player_nearest_the_rim():
    state = step(made_basket(), [SetInbounder(Team.AWAY, None)], random.Random(0)).state
    assert state.inbound[Team.AWAY] is None
    assert (state.ball.inbounder, state.ball.receiver) == ("away-4", "away-1")


def test_an_inbounder_outside_slots_1_to_5_is_rejected():
    events = step(five_out_vs_man(), [SetInbounder(Team.AWAY, 6)], random.Random(0)).events
    assert any(isinstance(e, CommandRejected) for e in events)
