import math
import random
from dataclasses import replace

import pytest

from rogue_ball.court import Point
from rogue_ball.input import DEFAULT_KEYMAP, DoubleTap, SendCut, action_to_command
from rogue_ball.sim.commands import Cut, Pass
from rogue_ball.sim.driving import CUT_STOP
from rogue_ball.sim.lanes import lane_risk
from rogue_ball.sim.possession import slot_spot, spot_for
from rogue_ball.sim.setup import five_out_vs_man
from rogue_ball.sim.spacing import ON_SPOT
from rogue_ball.sim.state import AlignmentCalls, BallOut, Help, Team
from rogue_ball.sim.step import TICK_HZ, step


def test_cutter_reaches_the_rim_then_returns_to_his_spot():
    """Spec 2026-12-26: the defense stays home. A tag holds its low man's reaction time
    past the cut's end (sim/load.py), and here that ran the low man deep enough to be
    called for three seconds, ending the possession before the cutter got home."""
    state, rng = five_out_vs_man(), random.Random(0)
    state = replace(state, calls=state.calls.set_help(Team.AWAY, Help.STAY_HOME))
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
    """Seed 6: a catch in stride. Seed 0's draw of placement error put a 40 ft/s ball a
    foot behind him (PASS_SPEED, 2026-12-28): reached back for, his run is over.
    Spec change (2026-12-31, feature/arms-envelope): a defender's lane reach is now his
    arm plus a step (sim/hands.py), and half a second into any cut the pass to him runs past
    a help man sagging in the lane: the passer reads it (`lane_risk`) and on seed 6 away-4
    steals it. The scenario is now an open cut: home-2's, passed a second in, unread."""
    state, rng = five_out_vs_man(), random.Random(3)
    state = step(state, [Cut("home-2")], rng).state
    for _ in range(20):
        state = step(state, [], rng).state
    assert lane_risk(state, "home-1", "home-2", TICK_HZ) is None  # open: nobody reads it
    state = step(state, [Pass("home-1", "home-2")], rng).state
    for _ in range(40):  # 2 s: then his three seconds in the lane run out
        state = step(state, [], rng).state
    cutter = state.player("home-2")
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


def _run(state, commands, ticks):
    rng = random.Random(0)
    result = step(state, commands, rng)
    state, closest = result.state, {}
    for _ in range(ticks):
        state = step(state, [], rng).state
        for p in state.players:
            closest[p.id] = min(closest.get(p.id, 99.0), p.position.distance_to(state.basket))
    return result, state, closest


def test_a_cutter_who_drifted_returns_to_his_alignment_spot_not_where_he_was():
    state = five_out_vs_man()
    spot = spot_for(state, state.player("home-4"))
    drifted = Point(spot.x - 4.0, spot.y)
    state = replace(state, players=tuple(replace(p, position=drifted, target=drifted)
                                         if p.id == "home-4" else p for p in state.players))
    state = step(state, [Cut("home-4")], random.Random(0)).state
    assert state.player("home-4").route == (spot,)


def test_cutting_through_the_wing_fills_the_far_corner_and_rotates_the_outs():
    start = five_out_vs_man()  # 1 top (ball), 2 right wing, 3 left wing, 4 right corner, 5 left
    spots = {p.id: spot_for(start, p) for p in start.team(Team.HOME)}
    result, state, closest = _run(start, [Cut("home-2", through=True)], 300)
    assert [(e.kind, e.through) for e in result.events] == [("CutStarted", True)]
    assert closest["home-2"] <= CUT_STOP + 0.2
    ends = {"home-1": "home-1", "home-2": "home-5", "home-3": "home-2", "home-4": "home-4",
            "home-5": "home-3"}  # player -> whose spot he ends on
    for pid, owner in ends.items():
        assert state.player(pid).position.distance_to(spots[owner]) < ON_SPOT, pid


def test_an_inside_cutter_cuts_and_comes_back_instead_of_shifting_the_outs():
    state = five_out_vs_man()
    state = replace(state, alignment=AlignmentCalls(home="four out one in"))
    block = slot_spot(state, Team.HOME, 5)
    state = replace(state, players=tuple(replace(p, position=block, target=block)
                                         if p.id == "home-5" else p for p in state.players))
    through = step(state, [Cut("home-5", through=True)], random.Random(0)).state
    plain = step(state, [Cut("home-5")], random.Random(0)).state
    assert through.player("home-5").route == (block,)
    assert through.players == plain.players


def test_tapping_a_cut_key_twice_quickly_cuts_through():
    taps = DoubleTap()
    assert taps.read(SendCut(2), 0.0) == SendCut(2)
    assert taps.read(SendCut(2), 0.2) == SendCut(2, through=True)
    assert taps.read(SendCut(2), 0.3) == SendCut(2)  # a third tap starts over
    assert taps.read(SendCut(3), 0.4) == SendCut(3)  # another teammate
    assert taps.read(SendCut(3), 2.0) == SendCut(3)  # too slow
    state = five_out_vs_man()
    assert action_to_command(state, SendCut(2, through=True), Team.HOME) == Cut("home-2", through=True)


def test_a_cut_through_runs_under_the_rim_without_stopping():
    """He runs through his stop under the rim onto the next leg, and on out. (Spec change,
    2026-12-28, feature/pace-and-sprint: the speed floor holds up to the turn onto the
    next leg, not after it; with the defense at its run, the big under the rim now meets
    him head-on just past it, a body in the way, and contact slows him to 0.9 ft/s; main
    bfffabb's glancing meeting already took him to 6.3.)"""
    state, rng = five_out_vs_man(), random.Random(0)
    state = step(state, [Cut("home-2", through=True)], rng).state
    speeds = []
    while state.player("home-2").position.distance_to(state.basket) > CUT_STOP + 3:
        state = step(state, [], rng).state
    while state.player("home-2").route:
        state = step(state, [], rng).state
        v = state.player("home-2").velocity
        speeds.append(math.hypot(v.x, v.y))
    assert min(speeds) > 6.0
    for _ in range(2 * TICK_HZ):
        state = step(state, [], rng).state
    assert state.player("home-2").position.distance_to(state.basket) > CUT_STOP + 3


def test_cutting_through_during_an_inbound_leaves_the_inbounder_be():
    start = five_out_vs_man()
    inbounder = start.player("home-4")
    state = replace(start, ball=BallOut("home-4", "home-1", inbounder.position, start.tick))
    result = step(state, [Cut("home-2", through=True)], random.Random(0))
    assert [(e.kind, e.through) for e in result.events] == [("CutStarted", True)]
    assert result.state.player("home-4").target == inbounder.target


def test_a_cutter_whose_spot_a_teammate_holds_comes_back_to_the_empty_one():
    """Coordinator, 2026-12-21: the corners empty last. The 2 has drifted down beside the
    4, who holds the right corner; the 2's nearest spot is that corner. He cuts and comes
    back to the empty wing, so the 4 is not moved off his corner."""
    state = five_out_vs_man()
    corner, wing = slot_spot(state, Team.HOME, 4), slot_spot(state, Team.HOME, 2)
    beside = Point(corner.x + 3.0, corner.y - 2.0)
    state = replace(state, players=tuple(replace(p, position=beside, target=beside)
                                         if p.id == "home-2" else p for p in state.players))
    state = step(state, [Cut("home-2")], random.Random(0)).state
    assert state.player("home-2").route == (wing,)
    assert state.player("home-4").target == corner
