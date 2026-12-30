import math
import random
from dataclasses import replace

from rogue_ball.sim.commands import Pass
from rogue_ball.sim.lanes import (
    REACH,
    REACTION_TICKS,
    STEAL_CHANCE,
    reaction_ticks,
    read_lane,
    steal_chance,
    travel_ticks,
)
from rogue_ball.sim.passing import launch_pass
from rogue_ball.sim.setup import five_out_vs_man
from rogue_ball.sim.state import BallInFlight, Body, Team
from rogue_ball.sim.step import TICK_HZ, step


def launched(state, receiver):
    state, _ = launch_pass(state, Pass("home-1", receiver), TICK_HZ)
    return state


def test_travel_ticks_matches_steering_profile():
    p = five_out_vs_man().player("away-1")
    assert travel_ticks(0.0, p, TICK_HZ) == 0.0
    # long run: reaches top speed v under acceleration a -> d/v + v/a
    v, a = p.max_speed, p.acceleration
    assert math.isclose(travel_ticks(32.0, p, TICK_HZ), (32.0 / v + v / a) * TICK_HZ)


def test_skip_pass_over_a_sagging_wing_is_read():
    state = launched(five_out_vs_man(), "home-4")
    read = read_lane(state, state.ball, TICK_HZ)
    assert read is not None and read.defender == "away-2"
    assert state.ball.launch_tick + REACTION_TICKS <= read.tick < state.ball.arrival_tick


def test_swing_pass_to_the_wing_is_safe():
    state = launched(five_out_vs_man(), "home-2")
    assert read_lane(state, state.ball, TICK_HZ) is None


def test_defenders_who_cannot_see_the_passer_never_read():
    state = five_out_vs_man()
    passer = state.player("home-1").position
    blind = replace(state, players=tuple(
        replace(p, heading=p.position.angle_to(passer) + math.pi) if p.team is Team.AWAY else p
        for p in state.players))
    state = launched(blind, "home-4")
    assert read_lane(state, state.ball, TICK_HZ) is None


def lazy_skip(state, passing=0.2):
    """home-1 a weak passer (passing 0.2) of average build: his skip is slow enough for
    away-2 to jump it from most placements. An average passer's 40 ft/s skip gets by
    untouched on one seed in 20 (PASS_SPEED, 2026-12-28). (His own 192-lb build throws it
    2% slower still, sim/passing.py STRENGTH_K: hanging a second, it sails over away-2.)"""
    return replace(state, players=tuple(
        replace(p, profile=replace(p.profile, passing=passing), body=Body())
        if p.id == "home-1" else p for p in state.players))


def play_out_skip(seed):
    state, rng = lazy_skip(five_out_vs_man()), random.Random(seed)
    kinds = []
    result = step(state, [Pass("home-1", "home-4")], rng)
    for _ in range(40):
        kinds += [e.kind for e in result.events]
        if {"PassCaught", "PassStolen", "PassMissed"} & set(kinds):
            return kinds, result.state
        result = step(result.state, [], rng)
    raise AssertionError(kinds)


def test_jumped_skip_pass_is_stolen_or_gets_through():
    """Spec change (was: jumped from every placement). The skip is an overhead pass
    (sim/pass_types.py), higher and harder than the chest pass it was: 19 placements in 20
    are jumped. Spec change (fix/deeper-arc-spots, 2026-12-29): from the deeper top and
    corner (26 and 23.5 ft) the skip is a foot longer and flies a tick longer, so away-2
    jumps 15 placements in 20; both outcomes still occur."""
    outcomes, jumped = {}, 0
    for seed in range(20):
        kinds, state = play_out_skip(seed)
        if kinds[:2] != ["PassStarted", "LaneJumped"]:
            continue
        jumped += 1
        if "PassStolen" in kinds:
            assert kinds[-1] == "PossessionStarted" and state.offense is Team.AWAY
            outcomes["stolen"] = True
        else:
            assert "StealMissed" in kinds and isinstance(state.ball, BallInFlight) is False
            assert state.ball.holder == "home-4"
            outcomes["missed"] = True
    assert jumped >= 15
    assert outcomes == {"stolen": True, "missed": True}


def test_jumper_gets_within_reach_when_the_ball_arrives():
    state, rng = five_out_vs_man(), random.Random(0)
    state = step(state, [Pass("home-1", "home-4")], rng).state
    read = state.ball.read
    while state.tick < read.tick - 1:
        state = step(state, [], rng).state
    ball_at_read = read.point
    assert state.player(read.defender).position.distance_to(ball_at_read) <= REACH + 1.0


def _rated(state, team, **ratings):
    return replace(state, players=tuple(
        replace(p, profile=replace(p.profile, **ratings)) if p.team is team else p
        for p in state.players))


def test_an_aware_defender_reacts_sooner_and_reads_the_skip_earlier():
    p = five_out_vs_man().player("away-2")
    assert reaction_ticks(p) == REACTION_TICKS
    sharp = replace(p, profile=replace(p.profile, awareness=1.0))
    asleep = replace(p, profile=replace(p.profile, awareness=0.0))
    assert reaction_ticks(sharp) < REACTION_TICKS < reaction_ticks(asleep)
    # Spec change (fix/deeper-arc-spots, 2026-12-29; was: passing 0.0, both read it). From
    # the deeper top and corner a passing-0.0 skip flies 20 ticks and goes up overhead, and
    # neither reads it; the lazy skip (passing 0.2) is read at tick 8 by a sharp wing and
    # never by a sleeping one, on main 9ca0533 as on the branch. Never is the latest read.
    reads = []
    for awareness in (0.0, 1.0):
        rated = _rated(lazy_skip(five_out_vs_man()), Team.AWAY, awareness=awareness)
        state = launched(rated, "home-4")
        read = read_lane(state, state.ball, TICK_HZ)
        reads.append(read.tick if read else math.inf)
    assert reads[1] < reads[0]


def test_steal_odds_are_hands_against_passing_and_length_against_length():
    state = five_out_vs_man()
    wing, passer = state.player("away-2"), state.player("home-2")
    assert math.isclose(steal_chance(wing, passer), STEAL_CHANCE)
    hands = replace(wing, profile=replace(wing.profile, hands=0.9))
    sharp = replace(passer, profile=replace(passer.profile, passing=0.9))
    assert steal_chance(hands, passer) > STEAL_CHANCE > steal_chance(wing, sharp)
    assert steal_chance(state.player("away-5"), passer) > STEAL_CHANCE
