import random
from dataclasses import replace

import pytest

from rogue_ball.sim.commands import Pass
from rogue_ball.sim.events import CommandRejected, PassCaught, PassStarted
from rogue_ball.sim.passing import flight_ticks
from rogue_ball.sim.setup import five_out_vs_man
from rogue_ball.sim.state import BallHeld, BallInFlight
from rogue_ball.sim.step import TICK_HZ, step


def run_until_caught(state, rng, limit=100):
    events = []
    for _ in range(limit):
        result = step(state, [], rng)
        state = result.state
        events.extend(result.events)
        if isinstance(state.ball, BallHeld):
            return state, events
    raise AssertionError("pass never arrived")


def test_pass_completes_at_expected_tick():
    state, rng = five_out_vs_man(), random.Random(0)
    passer, receiver = state.player("home-1"), state.player("home-2")
    result = step(state, [Pass("home-1", "home-2")], rng)
    (started,) = result.events
    assert isinstance(started, PassStarted)
    assert isinstance(result.state.ball, BallInFlight)
    expected = flight_ticks(passer.position.distance_to(receiver.position), TICK_HZ)
    assert started.arrival_tick == result.state.tick + expected

    state, events = run_until_caught(result.state, rng)
    assert state.ball == BallHeld("home-2")
    assert state.tick == started.arrival_tick
    assert [type(e) for e in events] == [PassCaught]


@pytest.mark.parametrize("cmd, reason", [
    (Pass("home-2", "home-3"), "passer does not hold the ball"),
    (Pass("home-1", "home-1"), "cannot pass to self"),
    (Pass("home-1", "away-2"), "receiver is not a teammate"),
    (Pass("home-1", "nobody"), "unknown player"),
])
def test_invalid_pass_rejected(cmd, reason):
    state = five_out_vs_man()
    result = step(state, [cmd], random.Random(0))
    (event,) = result.events
    assert isinstance(event, CommandRejected) and event.reason == reason
    assert result.state.ball == state.ball


def test_second_pass_same_tick_rejected():
    result = step(five_out_vs_man(), [Pass("home-1", "home-2"), Pass("home-1", "home-3")],
                  random.Random(0))
    assert [type(e) for e in result.events] == [PassStarted, CommandRejected]


def test_flight_ticks_minimum_one():
    assert flight_ticks(0.0, TICK_HZ) == 1


def test_a_better_passer_throws_a_crisper_ball():
    from rogue_ball.sim.passing import PASS_SPEED, pass_speed

    passer = five_out_vs_man().player("home-1")
    assert pass_speed(passer) == PASS_SPEED
    sharp = replace(passer, profile=replace(passer.profile, passing=1.0))
    assert pass_speed(sharp) > PASS_SPEED
    assert flight_ticks(30.0, TICK_HZ, pass_speed(sharp)) < flight_ticks(30.0, TICK_HZ)
