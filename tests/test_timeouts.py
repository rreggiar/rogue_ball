"""Timeouts (NBA rule 5, section VI; sim/timeouts.py)."""

import random
from dataclasses import replace

import pytest

from rogue_ball import court
from rogue_ball.court import Point
from rogue_ball.sim.commands import CallTimeout
from rogue_ball.sim.events import CommandRejected, TimeoutCalled
from rogue_ball.sim.inbound import autopilot_throw, dead_ball
from rogue_ball.sim.periods import start_game
from rogue_ball.sim.setup import five_out_vs_man
from rogue_ball.sim.shot_clock import remaining
from rogue_ball.sim.state import BallDead, BallHeld, BallInFlight, BallOut, Team
from rogue_ball.sim.step import TICK_HZ, step
from rogue_ball.sim.timeouts import apply_timeout_call, can_advance, can_call, timeouts_left


def _at(state, pid, at):
    return replace(state, players=tuple(replace(p, position=at, target=at, velocity=Point(0, 0))
                                        if p.id == pid else p for p in state.players))


def game(period=1, seconds=100.0):
    """Home holds the ball (home-1), attacking the left rim, `seconds` left in `period`,
    the clock running."""
    state = start_game(five_out_vs_man(), TICK_HZ)
    clock = replace(state.game, period=period, left=round(seconds * TICK_HZ), running=True)
    return step(replace(state, game=clock), [], random.Random(0)).state


def charge(state, team, n):
    for _ in range(n):
        state, event = apply_timeout_call(state, CallTimeout(team), TICK_HZ)
        assert isinstance(event, TimeoutCalled)
    return state


def test_seven_in_regulation():
    state = charge(game(1), Team.HOME, 7)
    assert timeouts_left(state, Team.HOME, TICK_HZ) == 0
    assert timeouts_left(state, Team.AWAY, TICK_HZ) == 7
    _, event = apply_timeout_call(state, CallTimeout(Team.HOME), TICK_HZ)
    assert isinstance(event, CommandRejected)


def test_four_in_the_fourth_and_no_more_than_two_after_the_three_minute_mark():
    """Rule 5-VI.1, the 3:00 mark scaled to the quarter (`periods.late_seconds`): 0:30 of
    a two-minute quarter. Spec change: the whole 4th was past an unscaled 3:00."""
    state = game(4, 100.0)
    assert timeouts_left(state, Team.HOME, TICK_HZ) == 4
    state = charge(state, Team.HOME, 1)
    late = replace(state, game=replace(state.game, left=25 * TICK_HZ))
    assert timeouts_left(late, Team.HOME, TICK_HZ) == 2  # one used before the mark
    assert timeouts_left(charge(late, Team.HOME, 1), Team.HOME, TICK_HZ) == 1


def test_fewer_left_from_the_first_three_quarters_is_fewer_in_the_fourth():
    state = charge(game(1), Team.HOME, 6)
    state = replace(state, game=replace(state.game, period=4))
    assert timeouts_left(state, Team.HOME, TICK_HZ) == 1


def test_two_in_each_overtime_whatever_was_left():
    state = charge(game(5), Team.HOME, 2)
    assert timeouts_left(state, Team.HOME, TICK_HZ) == 0
    state = replace(state, game=replace(state.game, period=6))
    assert timeouts_left(state, Team.HOME, TICK_HZ) == 2


def test_no_timeouts_without_a_game_clock():
    assert not can_call(five_out_vs_man(), Team.HOME, TICK_HZ)


def test_only_the_team_with_the_ball_may_call_one_in_live_play():
    state = game()
    assert isinstance(state.ball, BallHeld)
    assert can_call(state, Team.HOME, TICK_HZ) and not can_call(state, Team.AWAY, TICK_HZ)
    flying = replace(state, ball=BallInFlight("home-1", "home-2", Point(40, 25), Point(30, 30),
                                              state.tick, state.tick + 10))
    assert not can_call(flying, Team.HOME, TICK_HZ)


def test_either_team_may_call_one_with_the_ball_dead():
    state = dead_ball(game(), TICK_HZ)
    assert can_call(state, Team.HOME, TICK_HZ) and can_call(state, Team.AWAY, TICK_HZ)


def test_a_timeout_stops_the_clock_and_puts_it_out_on_the_nearest_sideline():
    state = _at(game(), "home-1", Point(30.0, 40.0))
    clock = remaining(state, TICK_HZ)
    result = step(state, [CallTimeout(Team.HOME)], random.Random(0))
    (called,) = [e for e in result.events if isinstance(e, TimeoutCalled)]
    after = result.state
    assert called.team == "home" and not after.game.running
    assert isinstance(after.ball, BallDead) and after.ball.handed and after.offense is Team.HOME
    assert after.ball.spot.y > court.WIDTH and after.ball.spot.x == pytest.approx(30.0)
    assert after.shot_clock_next == pytest.approx(clock, abs=0.1)  # 5-VI.7: as it was
    assert after.possession == state.possession


def _throw_it_in(state, rng, until=BallHeld):
    """Step with the autopilot inbounder until the ball is `until` (15 s at most)."""
    for _ in range(15 * TICK_HZ):
        throw = autopilot_throw(state, TICK_HZ) if isinstance(state.ball, BallOut) else None
        state = step(state, [] if throw is None else [throw], rng).state
        if isinstance(state.ball, until):
            return state
    raise AssertionError(f"no {until.__name__}")


def test_the_clock_stays_stopped_until_the_throw_in_is_caught():
    state = step(game(), [CallTimeout(Team.HOME)], random.Random(0)).state
    left, rng = state.game.left, random.Random(0)
    state = _throw_it_in(state, rng, BallInFlight)
    assert state.game.left == left
    state = _throw_it_in(state, rng)
    assert state.offense is Team.HOME and state.game.running


def backcourt(period, seconds=100.0):
    """home-1 holding it in home's backcourt, not yet advanced (a rebound, a steal)."""
    return replace(_at(game(period, seconds), "home-1", Point(70.0, 10.0)), frontcourt=None)


def test_late_in_the_game_a_team_in_its_backcourt_may_advance_to_the_hash():
    state = backcourt(4, 15.0)
    assert can_advance(state, Team.HOME, TICK_HZ) and not can_advance(state, Team.AWAY, TICK_HZ)
    state, event = apply_timeout_call(state, CallTimeout(Team.HOME, advance=True), TICK_HZ)
    assert event.advance
    assert state.ball.spot.x == pytest.approx(28.0) and state.ball.spot.y < 0.0


def test_no_advance_before_the_last_two_minutes_or_once_it_is_advanced():
    assert not can_advance(backcourt(3), Team.HOME, TICK_HZ)
    assert not can_advance(backcourt(4, 25.0), Team.HOME, TICK_HZ)  # 0:20 of a 2:00 quarter
    assert not can_advance(_at(game(4, 15.0), "home-1", Point(30.0, 10.0)), Team.HOME, TICK_HZ)
    brought_back = replace(backcourt(4, 15.0), frontcourt=game(4).possession)
    assert not can_advance(brought_back, Team.HOME, TICK_HZ)


def test_asked_for_out_of_its_window_the_advance_is_not_given_but_the_timeout_is():
    state = backcourt(3)
    state, event = apply_timeout_call(state, CallTimeout(Team.HOME, advance=True), TICK_HZ)
    assert isinstance(event, TimeoutCalled) and not event.advance
    assert state.ball.spot.x == pytest.approx(70.0)


def test_after_a_make_late_the_team_may_advance_the_baseline_throw_in():
    state = dead_ball(game(4, 15.0), TICK_HZ)  # away to throw it in under the left rim
    assert state.offense is Team.AWAY and can_advance(state, Team.AWAY, TICK_HZ)
    state, _ = apply_timeout_call(state, CallTimeout(Team.AWAY, advance=True), TICK_HZ)
    assert state.ball.spot.x == pytest.approx(court.LENGTH - 28.0)


def test_from_the_hash_the_throw_in_may_go_anywhere():
    """Rule 8-III.5: in the last two minutes the throw-in has no frontcourt restriction."""
    state = backcourt(4, 15.0)
    state = step(state, [CallTimeout(Team.HOME, advance=True)], random.Random(0)).state
    state = _throw_it_in(state, random.Random(0), BallOut)
    state = step(state, [], random.Random(0)).state
    assert state.frontcourt != state.possession
