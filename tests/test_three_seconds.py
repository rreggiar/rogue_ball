"""Offensive three seconds (sim/three_seconds.py)."""

import random
from dataclasses import replace

from rogue_ball.court import Point
from rogue_ball.sim.alignments import ALIGNMENTS
from rogue_ball.sim.autopilot import run_offense
from rogue_ball.sim.commands import Drive, Pass, Shoot
from rogue_ball.sim.events import ThreeSeconds
from rogue_ball.sim.setup import five_out_vs_man, spot_from_rim
from rogue_ball.sim.state import BallHeld, BallShot, Team
from rogue_ball.sim.step import TICK_HZ, step
from rogue_ball.sim.three_seconds import THREE_SECONDS, clear_after, in_lane


def _at(state, pid, at):
    return replace(state, players=tuple(replace(p, position=at, target=at, velocity=Point(0, 0))
                                        if p.id == pid else p for p in state.players))


def _run(state, ticks, rng):
    events = []
    for _ in range(ticks):
        result = step(state, [], rng)
        state = result.state
        events.extend(result.events)
    return state, events


def _in_the_lane(state):
    rim = state.basket
    return Point(rim.x + 6.0, rim.y + 3.0)


def test_a_man_holding_it_in_the_lane_is_called_at_three_seconds():
    state, rng = five_out_vs_man(), random.Random(0)
    state = _at(state, "home-1", _in_the_lane(state))
    limit = round(THREE_SECONDS * TICK_HZ)
    state, events = _run(state, limit, rng)  # his count starts on the first tick
    assert not [e for e in events if isinstance(e, ThreeSeconds)]
    state, events = _run(state, 1, rng)
    (called,) = [e for e in events if isinstance(e, ThreeSeconds)]
    assert (called.team, called.player) == ("home", "home-1")
    assert state.offense is Team.AWAY and state.score.home == 0


def test_no_call_on_a_man_gathering_his_shot():
    state, rng = five_out_vs_man(), random.Random(0)
    state = _at(state, "home-1", _in_the_lane(state))
    limit = round(THREE_SECONDS * TICK_HZ)
    state = replace(state, ball=BallHeld("home-1", caught=state.tick), players=tuple(
        replace(p, in_lane_since=state.tick - limit + 2) if p.id == "home-1" else p
        for p in state.players))  # just caught it: he has a gather
    state = step(state, [Shoot("home-1")], rng).state
    assert isinstance(state.ball, BallHeld) and state.ball.shot_at is not None
    state, events = _run(state, 5, rng)
    assert not [e for e in events if isinstance(e, ThreeSeconds)]


def test_the_count_starts_over_when_the_shot_goes_up():
    state, rng = five_out_vs_man(), random.Random(0)
    state = _at(state, "home-4", _in_the_lane(state))
    state, _ = _run(state, 5, rng)
    assert state.player("home-4").in_lane_since is not None
    state = step(state, [Shoot("home-1")], rng).state
    while not isinstance(state.ball, BallShot):
        state = step(state, [], rng).state
    assert all(p.in_lane_since is None for p in state.players)


def test_only_the_offense_is_counted_and_only_in_its_frontcourt():
    state, rng = five_out_vs_man(), random.Random(0)
    lane = _in_the_lane(state)
    state = _at(_at(state, "away-5", lane), "home-5", Point(lane.x, lane.y - 2.0))
    state, _ = _run(state, 2, rng)
    assert state.player("away-5").in_lane_since is None
    assert state.player("home-5").in_lane_since is not None
    far = five_out_vs_man()  # the offense's man under the other rim, the ball in front
    far = _at(far, "home-5", Point(94.0 - far.basket.x, far.basket.y))
    far, _ = _run(far, 2, rng)
    assert far.player("home-5").in_lane_since is None


def test_an_off_ball_man_steps_out_of_the_lane_before_his_three_seconds():
    state, rng = five_out_vs_man(), random.Random(0)
    state = _at(state, "home-4", Point(state.basket.x + 2.0, state.basket.y))
    state, events = _run(state, round(4 * TICK_HZ), rng)
    assert not [e for e in events if isinstance(e, ThreeSeconds)]
    assert state.offense is Team.HOME


def test_a_disciplined_man_acts_on_his_count_sooner():
    state = five_out_vs_man()
    p = state.player("home-4")
    careful = replace(p, profile=replace(p.profile, discipline=0.9))
    careless = replace(p, profile=replace(p.profile, discipline=0.1))
    assert clear_after(careful) < clear_after(p) < clear_after(careless) < THREE_SECONDS


def test_no_alignment_stands_a_man_in_the_lane():
    state = five_out_vs_man()
    for name, spots in ALIGNMENTS.items():
        for distance, angle in spots:
            assert not in_lane(state, spot_from_rim(state.basket, distance, angle)), name


def test_the_computer_moves_it_on_when_his_count_runs_long():
    state = five_out_vs_man()
    state = _at(state, "home-1", _in_the_lane(state))
    state = replace(state, tick=state.tick + 40 + (-state.tick % 4))  # on his pressed cadence
    since = state.tick - round(clear_after(state.player("home-1")) * TICK_HZ)
    state = replace(state, players=tuple(replace(p, in_lane_since=since) if p.id == "home-1" else p
                                         for p in state.players))
    picks = [c for seed in range(20) for c in run_offense(state, random.Random(seed), Team.HOME)]
    assert picks and all(isinstance(c, Shoot | Pass) for c in picks)
    assert not any(isinstance(c, Drive) for c in picks)
