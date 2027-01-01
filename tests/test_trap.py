import random
from collections import Counter
from concurrent.futures import ProcessPoolExecutor
from dataclasses import replace

import pytest

from rogue_ball.court import Point
from rogue_ball.sim.autopilot import Computer, OffensiveCoach
from rogue_ball.sim.commands import SetDouble
from rogue_ball.sim.defense import DROP_DEPTH, tag_spot
from rogue_ball.sim.driving import first_step
from rogue_ball.sim.load import load_the_roll
from rogue_ball.sim.onball import (
    TRAP_PICKUP,
    TRAP_STRIP,
    duel,
    duel_odds,
    hip_beat,
    trap_odds,
)
from rogue_ball.sim.plays import load_playbook
from rogue_ball.sim.setup import five_out_vs_man
from rogue_ball.sim.state import BallHeld, BallInFlight, Coverage, Team, Trapping
from rogue_ball.sim.step import step
from rogue_ball.sim.trap import BLITZ_FROM, TRAP_GAP, trap_the_ball

HZ = 20
BALL = Point(30.0, 25.0)  # home attacks the rim at x = 5.25


def _place(state, **spots):
    return replace(state, players=tuple(replace(p, position=spots[p.id.replace("-", "_")])
                                        if p.id.replace("-", "_") in spots else p
                                        for p in state.players))


def screen_for_the_ball(coverage=Coverage.BLITZ, screen_for="home-1"):
    """Home's 5 sets a screen beside the 1 at the top; away-5 guards the 5."""
    state = five_out_vs_man()
    state = replace(state, calls=state.calls.set_coverage(Team.AWAY, coverage))
    state = _place(state, home_1=BALL, away_1=Point(27.0, 25.0), home_5=Point(30.0, 29.0),
                   away_5=Point(27.0, 31.0))
    return replace(state, players=tuple(
        replace(p, screen_for=screen_for, screen_set=True) if p.id == "home-5" else p
        for p in state.players))


def run(state, ticks=20):
    """Load and trap logic only, in step's order, players standing where they are."""
    events = []
    for _ in range(ticks):
        state = replace(state, tick=state.tick + 1)
        state, loaded = load_the_roll(state)
        state, new = trap_the_ball(state, HZ)
        events += loaded + new
    return state, events


def test_a_blitz_sends_the_screeners_defender_to_trap_the_handler():
    state, events = run(screen_for_the_ball(), ticks=1)
    # the low man was loaded on the read: he is the rotator from the first tick
    assert state.trapping == Trapping("home-1", 1, "away-5", 1, rotator="away-3")
    assert [e.kind for e in events] == ["Loaded", "Trapped", "Rotated"]
    target = state.player("away-5").target
    assert target.distance_to(BALL) == pytest.approx(TRAP_GAP)
    assert target.y > BALL.y  # on the screen's side, where the 1 means to go


@pytest.mark.parametrize("coverage", [Coverage.DROP, Coverage.HEDGE, Coverage.SWITCH])
def test_the_other_coverages_do_not_trap(coverage):
    state, events = run(screen_for_the_ball(coverage), ticks=5)
    assert state.trapping is None and "Trapped" not in [e.kind for e in events]


def test_no_blitz_in_transition():
    """In transition `get_back` deals out the matchups (and may take the trapper's man
    away), so the blitz waits for the half court, as the double does."""
    state, events = run(replace(screen_for_the_ball(), transition=True), ticks=5)
    assert state.trapping is None and not events


def test_a_blitz_does_not_trap_off_the_ball():
    state, _ = run(screen_for_the_ball(screen_for="home-2"), ticks=5)
    assert state.trapping is None


def test_a_blitz_does_not_trap_a_handler_near_the_rim():
    near = Point(5.25 + BLITZ_FROM - 1.0, 25.0)
    state = _place(screen_for_the_ball(), home_1=near, home_5=Point(near.x, 29.0),
                   away_1=Point(near.x - 3.0, 25.0), away_5=Point(near.x - 3.0, 31.0))
    state, _ = run(state, ticks=5)
    assert state.trapping is None


def test_once_the_trap_is_on_another_tags_the_trappers_man():
    state, events = run(screen_for_the_ball(), ticks=20)
    (tag,) = [e for e in events if e.kind == "Rotated"]
    assert tag.man == "home-5" and state.trapping.rotator == tag.defender
    tagger = state.player(tag.defender)
    # he waits for the roll in the paint, on the roller's line, like a drop big
    assert tagger.target == tag_spot(state, tagger, state.player("home-5"))
    assert tagger.target.distance_to(state.basket) <= DROP_DEPTH + 1e-9


def test_the_trap_ends_when_the_ball_leaves():
    state, _ = run(screen_for_the_ball(), ticks=20)
    state = replace(state, ball=BallInFlight("home-1", "home-5", BALL, Point(30.0, 29.0),
                                             state.tick, state.tick + 5))
    state, _ = run(state, ticks=1)
    assert state.trapping is None


def test_trap_odds_add_both_defenders():
    """(2026-12-31, feature/split-and-first-step: the split is no roll; it is the hip
    getting past both trappers, `hip_beat`, so the trap duel prices no beat.)"""
    state = screen_for_the_ball()
    holder, other, trapper = (state.player(i) for i in ("home-1", "away-1", "away-5"))
    a, b = duel_odds(other, holder), duel_odds(trapper, holder)
    odds = trap_odds(other, trapper, holder)
    assert odds.strip == pytest.approx((a.strip + b.strip) * TRAP_STRIP)
    assert odds.beaten == 0.0
    assert odds.pickup == pytest.approx((a.pickup + b.pickup) * TRAP_PICKUP)
    assert odds.strip > a.strip


def trapped(picked_up=False):
    """The 1 standing 30 ft out, the trap on: away-1 and away-5 both within reach."""
    state = screen_for_the_ball()
    state = _place(state, away_5=Point(30.0, 27.0))
    state = replace(state, tick=100, trapping=Trapping("home-1", 90, "away-5", 90),
                    ball=BallHeld("home-1", picked_up=picked_up))
    return state


def outcomes(state, seeds=400):
    seen = Counter()
    for seed in range(seeds):
        after, events = duel(state, random.Random(seed))
        if any(e.kind == "KnockedLoose" for e in events):  # spec: a strip knocks it loose
            seen["strip"] += 1
        elif any(e.kind == "BeatenOnBall" for e in events):
            seen["split"] += 1
            assert all(after.player(d).held_until > state.tick for d in ("away-1", "away-5"))
        elif any(e.kind == "PickedUp" for e in events):
            seen["pickup"] += 1
            assert after.ball.picked_up
        else:
            seen["contained"] += 1  # spec change 2026-12-31, feature/stance-gait: the
            # two bodies are the trap; the dice set no contain pace. (2026-12-31,
            # feature/beat-hip-past: he notes who is in front of his hip, `hip_beat`.)
            holder = after.player("home-1")
            assert replace(after, players=tuple(
                replace(p, fronted_by=()) if p.id == holder.id else p
                for p in after.players)) == state
    return seen


def test_a_standing_handler_far_out_is_trapped_into_every_outcome():
    """Standing still, 25 ft from the rim: no ordinary duel would fire, the trap does, and
    it can make him pick up out there. (2026-12-31, feature/split-and-first-step: no split
    from the duel: a split is his hip getting past both, and standing he is past no one.)"""
    seen = outcomes(trapped())
    assert set(seen) == {"strip", "pickup", "contained"}


def _split_scene(trapper_y, lead=-1.0):
    """The trap at the top: away-1 3 ft in front of the 1, hips squared out at him, his
    lead foot `lead` (-1: the side to his left, toward away-5, is the one to attack);
    away-5 beside him `trapper_y` ft up the court's width."""
    state = _place(trapped(), away_1=Point(27.0, 25.0), away_5=Point(27.0, trapper_y))
    return replace(state, players=tuple(
        replace(p, hips=0.0, lead=lead if p.id == "away-1" else 0.0)
        if p.id in ("away-1", "away-5") else p for p in state.players))


def test_a_trap_too_tight_for_his_body_is_not_split_and_a_gap_is():
    """The split is a body fitting through: the first step to the side the race gives
    (away-5's) runs past away-5 when the line there clears his body, and goes the other
    way when away-5 stands on it. (2026-12-31, feature/split-and-first-step.)"""
    wide, tight = _split_scene(31.0), _split_scene(29.5)
    assert first_step(wide, wide.player("home-1")).y > 25.0  # between them
    assert first_step(tight, tight.player("home-1")).y < 25.0  # round away-1 instead


def test_past_both_trappers_hips_he_has_split_the_trap():
    """On the move with his hip past both trappers' hips, both are beaten and held for
    their reaction: the split, the same beat as by one man (`hip_beat`). Past only
    away-1, only away-1. (2026-12-31, feature/split-and-first-step.)"""
    state = _place(_split_scene(27.5), home_1=Point(25.0, 26.0))
    state = replace(state, players=tuple(
        replace(p, velocity=Point(-15.0, 0.0), fronted_by=("away-1", "away-5"))
        if p.id == "home-1" else p for p in state.players))
    after, events = hip_beat(state)
    assert {e.defender for e in events if e.kind == "BeatenOnBall"} == {"away-1", "away-5"}
    assert all(after.player(d).held_until > state.tick for d in ("away-1", "away-5"))
    one = _place(state, away_5=Point(24.0, 27.5))
    after, events = hip_beat(one)
    assert {e.defender for e in events if e.kind == "BeatenOnBall"} == {"away-1"}
    assert after.player("home-1").fronted_by == ("away-5",)


def test_with_his_dribble_picked_up_a_trapped_handler_can_only_be_stripped():
    seen = outcomes(trapped(picked_up=True))
    assert set(seen) == {"strip", "contained"}


def _blitzed_game(seed: int) -> tuple[Counter, int]:
    book = load_playbook()
    rng, state = random.Random(seed), five_out_vs_man()
    state = replace(state, calls=state.calls.set_coverage(Team.AWAY, Coverage.BLITZ))
    pnr = OffensiveCoach(Team.HOME, play_rate=1.0,
                         playbook={"high pick and roll": book["high pick and roll"]})
    home = Computer(Team.HOME, offense=pnr)
    away = Computer(Team.AWAY)
    away.defense.coverage_weights, away.defense.zone_rate = {Coverage.BLITZ: 1.0}, 0.0
    seen = Counter()
    for _ in range(6 * 60 * HZ):
        result = step(state, home.commands(state, rng) + away.commands(state, rng), rng)
        seen.update(e.kind for e in result.events
                    if e.kind != "DoubleSet" or e.team == "away")  # home's own reads are its own
        state = result.state
    return seen, state.possession


def test_a_blitzed_pick_and_roll_traps_and_tags_in_a_game():
    """Home runs high pick and roll at away's man blitz for six minutes, six games: the
    traps come (about 1.6 a game: the handler often passes before the screen), and the
    possessions keep ending. The tag behind a trap is tested on its own above. (Spec
    change, user, 2027-01-01, fix/loose-fit: > 20 -> >= 20. With the loose drive fit,
    seed 8's game ends on exactly 20 while the six games' mean rises 25.7 -> 26.5: one
    game's shift, not a stall; a full shot clock every trip would be 15.)"""
    with ProcessPoolExecutor() as pool:
        games = list(pool.map(_blitzed_game, range(3, 9)))
    assert sum(seen["Trapped"] for seen, _ in games) >= len(games)
    assert all(possessions >= 20 for _, possessions in games)


def double_on(slot=1):
    """Home's 1 has it at the top; away doubles home's `slot`. No screens."""
    state = _place(five_out_vs_man(), home_1=BALL, away_1=Point(27.0, 25.0))
    return replace(state, calls=state.calls.set_double(Team.AWAY, slot))


def test_a_double_sends_the_cheapest_defender_after_his_reaction():
    state, events = run(double_on(), ticks=1)
    assert state.trapping == Trapping("home-1", 1, double=True) and not events
    state, events = run(state, ticks=20)
    (trap,) = [e for e in events if e.kind == "Trapped"]
    assert trap.defender != "away-1" and state.trapping.trapper == trap.defender
    doubler = state.player(trap.defender)
    assert doubler.target.distance_to(BALL) == pytest.approx(TRAP_GAP)
    assert doubler.target.distance_to(doubler.position) < BALL.distance_to(doubler.position)


def test_a_double_waits_for_its_man_and_ends_when_called_off():
    state, _ = run(double_on(slot=2), ticks=10)
    assert state.trapping is None
    state, _ = run(double_on(), ticks=20)
    assert state.trapping.trapper is not None
    state = replace(state, calls=state.calls.set_double(Team.AWAY, None))
    state, _ = run(state, ticks=1)
    assert state.trapping is None


def test_no_double_in_transition():
    state, _ = run(replace(double_on(), transition=True), ticks=10)
    assert state.trapping is None


def _doubled_game(seed: int) -> tuple[Counter, int]:
    rng, state = random.Random(seed), five_out_vs_man()
    home, away = Computer(Team.HOME), Computer(Team.AWAY)
    away.defense.zone_rate = 0.0
    away.defense.patience = 10**6  # no reads: the double stays for the whole game
    home.defense.patience = 10**6  # nor a double of home's own to count
    state = step(state, [SetDouble(Team.AWAY, 1)], rng).state
    seen = Counter()
    for _ in range(6 * 60 * HZ):
        result = step(state, home.commands(state, rng) + away.commands(state, rng), rng)
        seen.update(e.kind for e in result.events)
        state = result.state
    return seen, state.possession


def test_a_doubled_man_is_trapped_through_a_game():
    """Away doubles home's 1 for six minutes, six games: the doubles come (five a game, on
    average), the duel and the tag run, and the possessions keep ending."""
    with ProcessPoolExecutor() as pool:
        games = list(pool.map(_doubled_game, range(3, 9)))
    assert sum(seen["Trapped"] for seen, _ in games) >= 5 * len(games)
    assert all(seen["DoubleSet"] == 0 and possessions > 20 for seen, possessions in games)
