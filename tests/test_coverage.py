import random

import pytest

from rogue_ball.sim.commands import CallPlay, SetCoverage
from rogue_ball.sim.defense import DROP_DEPTH
from rogue_ball.sim.plays import load_playbook
from rogue_ball.sim.setup import five_out_vs_man
from rogue_ball.sim.state import Coverage, Team
from rogue_ball.sim.step import step

HIGH = load_playbook()["high pick and roll"]


def _screen_window(coverage):
    """Run the high PnR against `coverage`; yield each state while home-5's screen is set,
    with the events seen so far."""
    state, rng = five_out_vs_man(), random.Random(0)
    commands = [SetCoverage(Team.AWAY, coverage), CallPlay(Team.HOME, HIGH)]
    events = []
    for _ in range(120):
        result = step(state, commands, rng)
        state, commands = result.state, []
        events.extend(result.events)
        if state.player("home-5").screen_set:
            yield state, events


def test_drop_sinks_toward_the_rim_while_the_screen_is_set():
    window = [state for state, _ in _screen_window(Coverage.DROP)]
    depth = [st.player("away-5").position.distance_to(st.basket) for st in window]
    assert window[-1].player("away-5").assignment == "home-5"
    assert depth[-1] < depth[0] - 2.0
    assert window[-1].player("away-5").target.distance_to(window[-1].basket) <= DROP_DEPTH + 0.1


def test_hedge_steps_out_to_the_handler():
    window = [state for state, _ in _screen_window(Coverage.HEDGE)]
    closest = min(st.player("away-5").position.distance_to(st.player("home-1").position)
                  for st in window)
    depth = [st.player("away-5").position.distance_to(st.basket) for st in window]
    assert closest < 3.5
    assert min(depth) > 15.0


def test_switch_swaps_men_and_nobody_is_caught():
    *_, (state, events) = _screen_window(Coverage.SWITCH)
    (switch,) = [e for e in events if e.kind == "Switched"]
    assert (switch.defender, switch.other) == ("away-1", "away-5")
    assert state.player("away-1").assignment == "home-5"
    assert state.player("away-5").assignment == "home-1"
    assert not [e for e in events if e.kind == "Screened"]


@pytest.mark.parametrize("coverage", [Coverage.DROP, Coverage.HEDGE])
def test_drop_and_hedge_keep_men(coverage):
    *_, (state, events) = _screen_window(coverage)
    assert state.player("away-1").assignment == "home-1"
    assert any(e.kind == "Screened" and e.defender == "away-1" for e in events)


def test_coverage_call_event_and_default():
    state = five_out_vs_man()
    assert state.calls.coverage(Team.AWAY) is Coverage.DROP
    result = step(state, [SetCoverage(Team.AWAY, Coverage.SWITCH)], random.Random(0))
    (event,) = result.events
    assert (event.kind, event.coverage) == ("CoverageSet", "switch")
    assert result.state.calls.coverage(Team.AWAY) is Coverage.SWITCH
