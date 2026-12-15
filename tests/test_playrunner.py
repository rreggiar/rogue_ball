import random

from rogue_ball.sim.commands import CallPlay, Pass
from rogue_ball.sim.driving import CUT_STOP
from rogue_ball.sim.plays import load_playbook
from rogue_ball.sim.setup import five_out_vs_man
from rogue_ball.sim.state import Team
from rogue_ball.sim.step import step

BOOK = load_playbook()
HIGH = BOOK["high pick and roll"]


def _run(state, rng, ticks, first=()):
    events, commands = [], list(first)
    for _ in range(ticks):
        result = step(state, commands, rng)
        state, commands = result.state, []
        events.extend(result.events)
    return state, events


def test_high_pick_and_roll_runs_to_the_end():
    state, rng = five_out_vs_man(), random.Random(0)
    state, events = _run(state, rng, 120, [CallPlay(Team.HOME, HIGH)])
    kinds = [e.kind for e in events]
    assert kinds[0] == "PlayCalled"
    assert [e.step for e in events if e.kind == "PlayStepped"] == [1, 2, 3]
    assert kinds.index("ScreenSet") < kinds.index("PlayEnded")
    (caught,) = [e for e in events if e.kind == "Screened"]
    assert (caught.defender, caught.screener) == ("away-1", "home-5")
    assert state.play is None
    roller = state.player("home-5")
    assert roller.screen_for is None
    assert roller.position.distance_to(state.basket) <= CUT_STOP + 0.5


def _widest_gap(state, rng, ticks, first=()):
    widest, commands = 0.0, list(first)
    for _ in range(ticks):
        state, commands = step(state, commands, rng).state, []
        widest = max(widest, state.player("home-1").position.distance_to(
            state.player("away-1").position))
    return widest


def test_handler_gets_a_step_on_his_defender():
    base = _widest_gap(five_out_vs_man(), random.Random(0), 100)
    played = _widest_gap(five_out_vs_man(), random.Random(0), 100, [CallPlay(Team.HOME, HIGH)])
    assert played > base + 2.0


def test_pass_mid_play_is_accepted_and_the_play_goes_on():
    state, rng = five_out_vs_man(), random.Random(0)
    state, _ = _run(state, rng, 5, [CallPlay(Team.HOME, HIGH)])
    assert state.play is not None
    result = step(state, [Pass("home-1", "home-3")], rng)
    assert result.events[0].kind == "PassStarted"
    state, events = _run(result.state, rng, 80)
    assert "PlayEnded" in [e.kind for e in events]


def test_defense_cannot_call_a_play():
    (event,) = step(five_out_vs_man(), [CallPlay(Team.AWAY, HIGH)], random.Random(0)).events
    assert event.kind == "CommandRejected" and "only the offense" in event.reason


def test_new_possession_drops_the_play():
    from rogue_ball.sim.setup import new_possession
    state, rng = five_out_vs_man(), random.Random(0)
    state, _ = _run(state, rng, 3, [CallPlay(Team.HOME, HIGH)])
    assert new_possession(state, Team.AWAY).play is None
