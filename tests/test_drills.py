import random
from dataclasses import fields, replace

import pytest

from rogue_ball.drills import (
    BIG_LEVELS,
    COMPUTER,
    DEFENDING,
    DEFENSES,
    DRILL_ALIGNMENT,
    DRILLS,
    RESET_SECONDS,
    USER,
    Drills,
    big_at,
    drill_computer,
    drill_label,
    drill_state,
    drills_for,
)
from rogue_ball.sim.alignments import ALIGNMENTS
from rogue_ball.sim.autopilot import Computer
from rogue_ball.sim.events import PossessionStarted, ShootingFoul, ShotMade, ShotTaken
from rogue_ball.sim.possession import slot_spot
from rogue_ball.sim.profile import Profile
from rogue_ball.sim.setup import five_out_vs_man, with_sampled_bodies, with_sampled_profiles
from rogue_ball.sim.state import (
    AlignmentCalls,
    Coverage,
    Help,
    Pressure,
    Scheme,
)
from rogue_ball.sim.step import TICK_HZ, step

BIG = f"{COMPUTER}-5"


def _opening(seed: int = 3):
    rng = random.Random(seed)
    return with_sampled_bodies(with_sampled_profiles(five_out_vs_man(USER), rng), rng)


def test_thirty_three_drills_defense_major():
    assert len(DRILLS) == 33
    assert [(str(d.defense), d.big.name) for d in DRILLS[:4]] == [
        ("drop", "bad"), ("drop", "medium"), ("drop", "great"), ("hedge", "bad")]
    assert {d.defense.coverage for d in DRILLS if d.defense.scheme is Scheme.MAN} == {
        Coverage.DROP, Coverage.HEDGE, Coverage.BLITZ, Coverage.SWITCH, Coverage.ICE}
    assert {d.defense.scheme for d in DRILLS} == {Scheme.MAN, Scheme.ZONE_2_3}
    assert {d.defense.help for d in DRILLS} == {Help.NORMAL, Help.LOAD}
    assert drill_label(DRILLS, 3) == "drill 4/33 - hedge - bad big"
    assert drill_label(DRILLS, 20) == "drill 21/33 - load up - great big"
    loaded = {d.defense.coverage for d in DRILLS if d.defense.help is Help.LOAD}
    assert loaded == {Coverage.DROP, Coverage.HEDGE, Coverage.BLITZ, Coverage.SWITCH, Coverage.ICE}


def test_a_subset_of_defenses_by_name():
    drills = drills_for(["blitz", "hedge"])
    assert [(str(d.defense), d.big.name) for d in drills] == [
        (n, b.name) for n in ("hedge", "blitz") for b in BIG_LEVELS]  # in DEFENSES order
    assert Drills(drills).label == "drill 1/6 - hedge - bad big"
    assert len(Drills(drills).tallies) == 6
    with pytest.raises(ValueError):
        drills_for(["press"])
    assert {d.name for d in DEFENSES} >= {"drop", "hedge", "blitz", "switch", "2-3 zone"}


def test_next_drill_after_possession_ends_and_loops():
    drills, state = Drills(), drill_state(_opening(), DRILLS[0])
    drills.start(state)
    assert not drills.watch(replace(state, tick=state.tick + 100), [])  # still his ball
    over = replace(state, tick=10, possession=state.possession + 1)
    made = ShotMade(10, f"{USER}-1", 3, 3, 0)
    taken = ShotTaken(5, f"{USER}-1", "three", 24.0, 9.0, 0.0, 0.4, True, 10)
    assert not drills.watch(over, [taken, made, PossessionStarted(10, str(COMPUTER), 2)])
    assert drills.tallies[0].runs == 1 and drills.tallies[0].points == 3
    assert drills.tallies[0].open == 1
    wait = round(RESET_SECONDS * TICK_HZ)
    assert not drills.watch(replace(over, tick=10 + wait - 1), [])
    assert drills.watch(replace(over, tick=10 + wait), [])
    seen = []
    for _ in range(len(DRILLS)):
        drills.advance()
        seen.append(drills.index)
    assert seen == [*range(1, len(DRILLS)), 0]  # after the last, back to the first


def test_computer_shots_and_later_events_do_not_count():
    drills, state = Drills(), drill_state(_opening(), DRILLS[0])
    drills.start(state)
    theirs = ShotMade(3, f"{COMPUTER}-2", 2, 0, 2)
    drills.watch(replace(state, possession=state.possession + 1), [theirs])
    drills.watch(state, [ShotMade(9, f"{USER}-2", 2, 2, 2)])  # after the drill ended
    assert drills.tallies[0].points == 0


def test_a_shooting_foul_ends_the_drill_without_free_throws():
    drills, state = Drills(), drill_state(_opening(), DRILLS[0])
    drills.start(state)
    drills.watch(state, [ShotMade(5, f"{USER}-1", 2, 2, 0), ShootingFoul(5, f"{USER}-1", f"{COMPUTER}-1")])
    assert drills.tallies[0].fouls == 1 and drills.tallies[0].points == 2  # the and-one counts
    assert drills.tallies[0].runs == 1
    wait = round(RESET_SECONDS * TICK_HZ)
    assert drills.watch(replace(state, tick=state.tick + wait), [])


@pytest.mark.parametrize("level", BIG_LEVELS, ids=lambda b: b.name)
def test_big_levels(level):
    opening = _opening()
    sampled = opening.player(BIG)
    big = big_at(sampled, level)
    expected = {"bad": 0.2525, "medium": 0.5, "great": 0.7475}[level.name]
    for name in DEFENDING:
        assert getattr(big.profile, name) == pytest.approx(expected)
    for f in fields(Profile):
        if f.name not in DEFENDING:
            assert getattr(big.profile, f.name) == getattr(sampled.profile, f.name)
    speed, accel, span = {"bad": (13.543, 15.624, 85.525), "medium": (14.5, 18.0, 88.0),
                          "great": (15.457, 20.376, 90.475)}[level.name]
    assert big.max_speed == pytest.approx(speed)
    assert big.acceleration == pytest.approx(accel)
    assert big.body.wingspan_in == pytest.approx(span)
    assert (big.body.height_in, big.body.weight_lb) == (83.5, 252.0)  # always a big


def test_only_the_big_changes_between_drills():
    opening = _opening()
    states = [drill_state(opening, d) for d in DRILLS]
    for s, d in zip(states, DRILLS):
        assert s.calls.coverage(COMPUTER) is d.defense.coverage
        assert s.calls[COMPUTER] is d.defense.scheme
        assert s.offense is USER and s.ball.holder == f"{USER}-1"
        others = [p for p in s.players if p.id != BIG]
        assert others == [p for p in states[0].players if p.id != BIG]  # same spots too
        assert [(p.profile, p.body) for p in others] == [
            (p.profile, p.body) for p in opening.players if p.id != BIG]
    assert len({s.player(BIG).profile.awareness for s in states}) == 3
    assert len({s.calls for s in states}) == len(DEFENSES)


def test_next_drill_keeps_the_users_calls_and_count():
    opening = _opening()
    played = replace(drill_state(opening, DRILLS[0]), tick=900, possession=4,
                     alignment=AlignmentCalls(home="four out one in"))
    nxt = drill_state(opening, DRILLS[1], played)
    assert (nxt.tick, nxt.possession) == (900, 5)
    assert nxt.alignment[USER] == "four out one in"
    assert "four out one in" in ALIGNMENTS
    for p in nxt.team(USER):
        assert p.position == slot_spot(nxt, USER, int(p.id[-1]))


def _held(state, drill):
    calls = state.calls
    return (calls[COMPUTER], calls.pressure(COMPUTER), calls.coverage(COMPUTER),
            calls.help(COMPUTER), calls.double(COMPUTER), calls.deny(COMPUTER)) == (
        drill.defense.scheme, Pressure.NORMAL, drill.defense.coverage, drill.defense.help,
        None, None)


@pytest.mark.parametrize("drill", DRILLS, ids=lambda d: f"{d.defense}-{d.big.name}")
def test_coach_holds_the_drill_through_possessions(drill):
    """The user's side is played by the normal computer (it calls ball screens and reads
    like the computer does); the drill's defense never leaves its calls."""
    opening, rng = _opening(), random.Random(7)
    state = drill_state(opening, drill)
    for _ in range(3):
        computer, user = drill_computer(drill), Computer(USER)
        start, ticks = state.possession, 0
        while state.possession == start:
            assert _held(state, drill), state.calls
            state = step(state, computer.commands(state, rng) + user.commands(state, rng),
                         rng).state
            ticks += 1
            assert ticks < 40 * TICK_HZ  # the shot clock ends every trip
        state = drill_state(opening, drill, state)


def test_first_drill_opens_in_mid_screen_left():
    state = drill_state(_opening(), DRILLS[0])
    assert state.alignment[USER] == DRILL_ALIGNMENT == "mid screen left"
    five = state.player(f"{USER}-5")
    assert five.position.distance_to(slot_spot(state, USER, 5)) < 1e-6
