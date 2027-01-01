import math
import random
from dataclasses import replace

from rogue_ball.court import Point
from rogue_ball.sim.commands import Pass
from rogue_ball.sim.hands import hand_reach
from rogue_ball.sim.lanes import (
    CATCH,
    JUMP_BAR,
    REACTION_TICKS,
    jump_bar,
    reaction_ticks,
    read_lane,
    steal_chance,
    travel_ticks,
)
from rogue_ball.sim.passing import launch_pass
from rogue_ball.sim.setup import five_out_vs_man
from rogue_ball.sim.state import BallInFlight, BallLoose, Body, LaneRead, Team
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


def play_out_skip(seed, discipline=0.5):
    state = _rated(lazy_skip(five_out_vs_man()), Team.AWAY, discipline=discipline)
    rng = random.Random(seed)
    kinds = []
    result = step(state, [Pass("home-1", "home-4")], rng)
    for _ in range(40):
        kinds += [e.kind for e in result.events]
        if {"PassCaught", "PassStolen", "PassMissed", "PassDeflected"} & set(kinds):
            return kinds, result.state
        result = step(result.state, [], rng)
    raise AssertionError(kinds)


def test_jumped_skip_pass_is_stolen_or_gets_through():
    """Spec change (was: jumped from every placement). The skip is an overhead pass
    (sim/pass_types.py), higher and harder than the chest pass it was: 19 placements in 20
    are jumped. Spec change (fix/deeper-arc-spots, 2026-12-29): from the deeper top and
    corner (26 and 23.5 ft) the skip is a foot longer and flies a tick longer, so away-2
    jumps 15 placements in 20; both outcomes still occur. Spec change (2026-12-31,
    feature/arms-envelope: reach is now his hand's, sim/hands.py, so the lanes he reads, and
    the pass thrown around them, change): a pass he gets no hand to goes on to home-4, who
    catches it or it comes down off its placement (PassMissed: his aim, not the lane); one
    he gets a hand to but cannot hold is tipped loose (PassDeflected). Spec change
    (2027-01-01, discipline picks the gamble: sim/lanes.py `jump_bar`): the overhead skip
    rarely comes deep into an average wing's reach, so he jumps 8 placements in 20; a
    gambler (discipline 0.0), who jumps for odds as low as 0.11, jumps 17."""
    outcomes, jumped = {}, 0
    for seed in range(20):
        kinds, state = play_out_skip(seed, discipline=0.0)
        if kinds[:2] != ["PassStarted", "LaneJumped"]:
            continue
        jumped += 1
        if "PassStolen" in kinds:
            assert kinds[-1] == "PossessionStarted" and state.offense is Team.AWAY
            outcomes["stolen"] = True
        elif "PassDeflected" in kinds:
            assert isinstance(state.ball, BallLoose) and state.ball.stripped_by is not None
        else:
            assert "StealMissed" in kinds and isinstance(state.ball, BallInFlight) is False
            assert "PassMissed" in kinds or state.ball.holder == "home-4"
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
    defender = state.player(read.defender)
    assert defender.position.distance_to(ball_at_read) <= hand_reach(defender) + 1.0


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
    # Spec change (2027-01-01, discipline picks the gamble): the lazy skip never comes 0.3
    # deep into an average wing's reach, so neither jumps it at the average bar; gamblers
    # (discipline 0.0, bar 0.11) still show the read: tick 8 for the sharp one, never asleep.
    reads = []
    for awareness in (0.0, 1.0):
        rated = _rated(lazy_skip(five_out_vs_man()), Team.AWAY, awareness=awareness,
                       discipline=0.0)
        state = launched(rated, "home-4")
        read = read_lane(state, state.ball, TICK_HZ)
        reads.append(read.tick if read else math.inf)
    assert reads[1] < reads[0]


def test_a_gambler_jumps_the_lanes_a_disciplined_man_lets_go():
    """Discipline picks the gamble (user, 2027-01-01): the bar on the odds of a hand on the
    ball falls with discipline, so the same skip is jumped from more placements by a
    gambler (17 of 20 at 0.0) than by a disciplined wing (3 at 0.8, none at 1.0)."""
    p = five_out_vs_man().player("away-2")
    assert jump_bar(p) == JUMP_BAR
    assert jump_bar(replace(p, profile=replace(p.profile, discipline=0.0))) < JUMP_BAR
    jumped = {dis: sum(play_out_skip(seed, discipline=dis)[0][:2] == ["PassStarted", "LaneJumped"]
                       for seed in range(20)) for dis in (0.0, 1.0)}
    assert jumped[0.0] > 2 * jumped[1.0]


def test_steal_odds_are_hands_against_passing_and_a_slower_ball():
    """(2026-12-31, feature/arms-envelope: was hands vs passing and wingspan ratio squared;
    length is now in the geometry, sim/hands.py, so the odds of holding a pass he has a hand
    on are hands vs passing and how fast it comes.)"""
    state = five_out_vs_man()
    wing, passer = state.player("away-2"), state.player("home-2")
    assert math.isclose(steal_chance(wing, passer), CATCH)
    hands = replace(wing, profile=replace(wing.profile, hands=0.9))
    sharp = replace(passer, profile=replace(passer.profile, passing=0.9))
    assert steal_chance(hands, passer) > CATCH > steal_chance(wing, sharp)
    assert steal_chance(wing, passer, 20.0) > CATCH > steal_chance(wing, passer, 60.0)


def test_a_pass_he_gets_a_hand_to_but_cannot_hold_is_tipped_loose():
    """(2026-12-31, feature/arms-envelope) A hand on the ball he does not hold knocks it
    loose off his hand (sim/carom.py `tipped`): a race for it, the defense's a steal."""
    from rogue_ball.sim.lanes import resolve_steal

    state = launched(five_out_vs_man(), "home-4")
    ball = state.ball
    defender = state.player("away-2")
    hands = replace(defender, profile=replace(defender.profile, hands=0.0))
    tip_at = ball.launch_tick + (ball.arrival_tick - ball.launch_tick) // 2
    at = Point((ball.start.x + ball.end.x) / 2, (ball.start.y + ball.end.y) / 2)
    state = replace(state, tick=tip_at, ball=replace(ball, read=LaneRead("away-2", at, tip_at)),
                    players=tuple(replace(hands, position=at) if p.id == "away-2" else p
                                  for p in state.players))
    kinds = set()
    for seed in range(40):
        after, events = resolve_steal(state, random.Random(seed), TICK_HZ)
        kinds |= {e.kind for e in events}
        if any(e.kind == "PassDeflected" for e in events):
            assert isinstance(after.ball, BallLoose) and after.ball.stripped_by == "away-2"
            assert after.ball.stripped_from == "home-1" and after.ball.race
    assert {"PassStolen", "PassDeflected"} <= kinds
