import random
from dataclasses import replace

import pytest

from rogue_ball.sim.events import ShotClockViolation
from rogue_ball.sim.inbound import autopilot_throw
from rogue_ball.sim.setup import five_out_vs_man
from rogue_ball.sim.shot_clock import OREB_SECONDS, SHOT_CLOCK_SECONDS, remaining, run_shot_clock
from rogue_ball.sim.state import BallDead, BallHeld, BallLoose, BallOut, BallShot, Team
from rogue_ball.sim.step import TICK_HZ, step


def held_by_the_1(state, ticks):
    """Step `ticks` with the home 1 just holding the ball where he stands."""
    rng = random.Random(0)
    events = []
    for _ in range(ticks):
        result = step(state, [], rng)
        state = result.state
        events.extend(result.events)
    return state, events


def test_the_clock_starts_full_once_the_ball_is_live():
    state = step(five_out_vs_man(), [], random.Random(0)).state
    assert remaining(state, TICK_HZ) == pytest.approx(SHOT_CLOCK_SECONDS)


def test_holding_it_out_is_a_violation_and_the_other_team_takes_it_out():
    start = five_out_vs_man()
    state, events = held_by_the_1(start, int(SHOT_CLOCK_SECONDS * TICK_HZ) + 2)
    (violation,) = [e for e in events if isinstance(e, ShotClockViolation)]
    assert violation.team == "home"
    assert state.offense is Team.AWAY
    assert isinstance(state.ball, BallDead)
    assert state.ball.end == start.player("home-1").position  # dead where he held it
    assert state.ball.inbounder.startswith("away-")
    assert remaining(state, TICK_HZ) is None  # off until the ball is live again


def test_the_other_team_gets_a_full_clock_once_it_throws_it_in():
    state, _ = held_by_the_1(five_out_vs_man(), int(SHOT_CLOCK_SECONDS * TICK_HZ) + 2)
    rng = random.Random(0)
    for _ in range(15 * TICK_HZ):
        throw = autopilot_throw(state, TICK_HZ) if isinstance(state.ball, BallOut) else None
        state = step(state, [] if throw is None else [throw], rng).state
        if isinstance(state.ball, BallHeld):
            break
    assert state.offense is Team.AWAY and isinstance(state.ball, BallHeld)
    assert remaining(state, TICK_HZ) > SHOT_CLOCK_SECONDS - 3.0  # started at the throw


def test_an_offensive_rebound_resets_a_low_clock_to_the_oreb_seconds():
    state = five_out_vs_man()
    loose = BallLoose(state.basket, state.basket, 0, 1)
    before = replace(state, ball=loose, shot_clock_ends=None)
    after = replace(state, tick=500, ball=BallHeld("home-4"), shot_clock_ends=None)
    clocked, events = run_shot_clock(before, after, TICK_HZ)
    assert events == []
    assert remaining(clocked, TICK_HZ) == pytest.approx(OREB_SECONDS)


def test_a_shot_in_the_air_when_time_runs_out_is_no_violation():
    state = five_out_vs_man()
    shot = BallShot("home-1", state.player("home-1").position, state.basket, 490, 510, False, 3)
    before = replace(state, tick=499, ball=shot, shot_clock_ends=500)
    after = replace(before, tick=500)
    clocked, events = run_shot_clock(before, after, TICK_HZ)
    assert events == [] and clocked.offense is Team.HOME


def test_a_miss_turns_the_clock_off():
    state = five_out_vs_man()
    loose = BallLoose(state.basket, state.basket, 499, 510)
    before = replace(state, tick=499, shot_clock_ends=700)
    after = replace(before, tick=500, ball=loose)
    clocked, _ = run_shot_clock(before, after, TICK_HZ)
    assert remaining(clocked, TICK_HZ) is None
