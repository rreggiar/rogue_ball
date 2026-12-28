"""Out of bounds and the backcourt (sim/bounds.py)."""

import random
from dataclasses import replace

import pytest

from rogue_ball import court
from rogue_ball.court import Point
from rogue_ball.sim.bounds import call_the_lines, has_frontcourt
from rogue_ball.sim.commands import Pass
from rogue_ball.sim.events import Backcourt, OutOfBounds, PossessionStarted
from rogue_ball.sim.inbound import COUNT_SECONDS
from rogue_ball.sim.setup import five_out_vs_man
from rogue_ball.sim.state import (
    BallDead,
    BallHeld,
    BallInFlight,
    BallLoose,
    BallOut,
    GameClock,
    Team,
)
from rogue_ball.sim.step import TICK_HZ, step


def _at(state, pid, at):
    return replace(state, players=tuple(replace(p, position=at, target=at, velocity=Point(0, 0))
                                        if p.id == pid else p for p in state.players))


def _run(state, ticks, rng, commands=()):
    events = []
    for i in range(ticks):
        result = step(state, list(commands) if i == 0 else [], rng)
        state = result.state
        events.extend(result.events)
    return state, events


@pytest.mark.parametrize("at", [Point(30.0, court.FOOT), Point(30.0, -0.5),
                                Point(0.3, 30.0)])
def test_a_holder_with_a_foot_on_a_line_turns_it_over(at):
    state = _at(five_out_vs_man(), "home-1", at)
    state, events = call_the_lines(state, TICK_HZ)
    called, started = events
    assert isinstance(called, OutOfBounds) and (called.team, called.player) == ("home", "home-1")
    assert isinstance(started, PossessionStarted) and state.offense is Team.AWAY
    assert isinstance(state.ball, BallDead) and state.ball.end == at


def test_a_holder_just_inside_the_lines_plays_on():
    state = _at(five_out_vs_man(), "home-1", Point(30.0, court.FOOT + 0.1))
    after, events = call_the_lines(state, TICK_HZ)
    assert events == [] and after.offense is Team.HOME


def test_off_ball_men_over_a_line_are_no_call():
    state = _at(five_out_vs_man(), "home-4", Point(30.0, court.WIDTH + 0.5))
    assert call_the_lines(state, TICK_HZ)[1] == []


def test_the_step_calls_a_holder_pushed_out():
    state, rng = five_out_vs_man(), random.Random(0)
    state = _at(state, "home-1", Point(-0.4, 25.0))
    state, events = _run(state, 1, rng)
    assert [e for e in events if isinstance(e, OutOfBounds)]
    assert state.offense is Team.AWAY


def _brought_up(state):
    """home-1 with the ball, both feet in his frontcourt (home attacks the left rim)."""
    state = _at(state, "home-1", Point(court.HALF_LENGTH - 3.0, 25.0))
    return call_the_lines(state, TICK_HZ)[0]


def test_frontcourt_status_needs_both_feet_past_half_court():
    state = _at(five_out_vs_man(), "home-1", Point(court.HALF_LENGTH - court.FOOT, 25.0))
    assert not has_frontcourt(call_the_lines(state, TICK_HZ)[0])
    assert has_frontcourt(_brought_up(five_out_vs_man()))


def test_dribbling_back_over_half_court_is_backcourt():
    state = _at(_brought_up(five_out_vs_man()), "home-1", Point(court.HALF_LENGTH - 0.3, 25.0))
    state, events = call_the_lines(state, TICK_HZ)
    assert isinstance(events[0], Backcourt) and events[0].player == "home-1"
    assert state.offense is Team.AWAY and not has_frontcourt(state)


def test_in_the_backcourt_before_crossing_is_no_call():
    state = _at(five_out_vs_man(), "home-1", Point(court.HALF_LENGTH + 10.0, 25.0))
    after, events = call_the_lines(state, TICK_HZ)
    assert events == [] and not has_frontcourt(after)


def test_a_pass_caught_in_the_backcourt_is_backcourt():
    state, rng = _brought_up(five_out_vs_man()), random.Random(0)
    back = Point(court.HALF_LENGTH + 8.0, 25.0)
    state = _at(state, "home-2", back)
    state = replace(state, players=tuple(replace(p, position=Point(80.0, 5.0), target=Point(80.0, 5.0))
                                         if p.team is Team.AWAY else p for p in state.players))
    state, events = _run(state, 60, rng, [Pass("home-1", "home-2")])
    (called,) = [e for e in events if isinstance(e, Backcourt)]
    assert called.player == "home-2"


def test_status_holds_through_a_pass_and_ends_with_a_loose_ball():
    state = _brought_up(five_out_vs_man())
    flying = replace(state, ball=BallInFlight("home-1", "home-2", Point(40, 25), Point(30, 30),
                                              state.tick, state.tick + 10))
    assert has_frontcourt(call_the_lines(flying, TICK_HZ)[0])
    loose = replace(state, ball=BallLoose(Point(40, 25), Point(42, 25), state.tick, state.tick + 5))
    assert not has_frontcourt(call_the_lines(loose, TICK_HZ)[0])


def test_status_does_not_carry_into_the_next_possession():
    state = _brought_up(five_out_vs_man())
    state = replace(state, possession=state.possession + 1,
                    ball=BallHeld("home-1"))
    state = _at(state, "home-1", Point(court.HALF_LENGTH + 5.0, 25.0))
    assert call_the_lines(state, TICK_HZ)[1] == []


def test_after_a_violation_the_five_second_count_starts_at_the_inbounder_s_spot():
    state, rng = _brought_up(five_out_vs_man()), random.Random(0)
    state = _at(state, "home-1", Point(court.HALF_LENGTH + 0.3, 25.0))  # back over half court
    out, called = None, None
    for _ in range(round(4 * COUNT_SECONDS * TICK_HZ)):
        result = step(state, [], rng)
        state = result.state
        if out is None and isinstance(state.ball, BallOut) and state.ball.out is not None:
            out = state.ball.out
        called = next((e.tick for e in result.events if e.kind == "FiveSeconds"), called)
        if called is not None:
            break
    assert out is not None and called - out == round(COUNT_SECONDS * TICK_HZ)


# Where the other team throws it in (rules 10-I, 10-IX, 8-III.5; sim/inbound.py).


def test_out_over_a_sideline_is_thrown_in_from_that_sideline_level_with_it():
    state, _ = call_the_lines(_at(five_out_vs_man(), "home-1", Point(30.0, -0.3)), TICK_HZ)
    spot = state.ball.spot
    assert spot.y < 0.0 and spot.x == pytest.approx(30.0)


def test_out_over_a_baseline_wide_of_the_lane_is_thrown_in_from_the_baseline_there():
    state, _ = call_the_lines(_at(five_out_vs_man(), "home-1", Point(0.3, 40.0)), TICK_HZ)
    spot = state.ball.spot
    assert spot.x < 0.0 and spot.y == pytest.approx(40.0)


def test_a_backcourt_violation_is_thrown_in_at_midcourt_and_must_go_forward():
    state, rng = _brought_up(five_out_vs_man()), random.Random(0)
    state = _at(state, "home-1", Point(court.HALF_LENGTH + 3.0, 40.0))
    state, events = call_the_lines(state, TICK_HZ)
    assert any(isinstance(e, Backcourt) for e in events)
    assert state.ball.spot.x == pytest.approx(court.HALF_LENGTH) and state.ball.spot.y > court.WIDTH
    for _ in range(4 * TICK_HZ):  # away takes it out at the midcourt line
        state = step(state, [], rng).state
        if isinstance(state.ball, BallOut):
            break
    state, _ = call_the_lines(state, TICK_HZ)
    assert has_frontcourt(state)  # 8-III.5: it may not be thrown into the backcourt


def test_in_the_last_two_minutes_a_midcourt_throw_in_may_go_anywhere():
    """The NBA's last 2:00, scaled to the quarter (`periods.late_seconds`): 0:20 of two
    minutes. Spec change: was 60 s left."""
    state = _brought_up(five_out_vs_man())
    state = replace(state, game=GameClock(4, 15 * TICK_HZ, Team.HOME))
    state = _at(state, "home-1", Point(court.HALF_LENGTH + 3.0, 40.0))
    state, _ = call_the_lines(state, TICK_HZ)
    ball = state.ball
    state = replace(state, ball=BallOut(ball.inbounder, ball.receiver, ball.spot, state.tick))
    assert not has_frontcourt(call_the_lines(state, TICK_HZ)[0])
