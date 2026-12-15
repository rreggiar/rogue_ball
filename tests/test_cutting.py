import random

import pytest

from rogue_ball.input import DEFAULT_KEYMAP, SendCut, action_to_command
from rogue_ball.sim.commands import Cut, Pass
from rogue_ball.sim.driving import CUT_STOP
from rogue_ball.sim.setup import five_out_vs_man
from rogue_ball.sim.state import Team
from rogue_ball.sim.step import step


def test_cutter_reaches_the_rim_then_returns_to_his_spot():
    state, rng = five_out_vs_man(), random.Random(0)
    start = state.player("home-4").position
    result = step(state, [Cut("home-4")], rng)
    assert [e.kind for e in result.events] == ["CutStarted"]
    state, closest = result.state, 99.0
    for _ in range(200):
        state = step(state, [], rng).state
        closest = min(closest, state.player("home-4").position.distance_to(state.basket))
    assert closest <= CUT_STOP + 0.2
    cutter = state.player("home-4")
    assert cutter.position.distance_to(start) < 0.2 and cutter.route == ()


def test_a_cutter_who_catches_it_finishes_at_the_rim_instead_of_heading_back_out():
    state, rng = five_out_vs_man(), random.Random(0)
    state = step(state, [Cut("home-4")], rng).state
    for _ in range(10):
        state = step(state, [], rng).state
    state = step(state, [Pass("home-1", "home-4")], rng).state
    for _ in range(80):
        state = step(state, [], rng).state
    cutter = state.player("home-4")
    assert cutter.route == ()
    assert cutter.position.distance_to(state.basket) <= CUT_STOP + 0.2


@pytest.mark.parametrize("cutter, reason", [("home-1", "ball-handler cannot cut"),
                                            ("away-2", "not on offense")])
def test_bad_cuts_are_rejected(cutter, reason):
    (event,) = step(five_out_vs_man(), [Cut(cutter)], random.Random(0)).events
    assert event.kind == "CommandRejected" and reason in event.reason


def test_cut_keys():
    state = five_out_vs_man()
    assert DEFAULT_KEYMAP["e"] == SendCut(3)
    assert action_to_command(state, DEFAULT_KEYMAP["e"], Team.HOME) == Cut("home-3")
    assert action_to_command(state, SendCut(1), Team.HOME) is None  # the holder
    assert action_to_command(five_out_vs_man(Team.AWAY), SendCut(3), Team.HOME) is None
