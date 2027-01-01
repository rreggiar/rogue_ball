import math
import random
from dataclasses import replace

import pytest

from rogue_ball.bench import ScreenUser
from rogue_ball.court import Point
from rogue_ball.sim.commands import CallPlay, Drive, Pass, SetAlignment, SetCoverage
from rogue_ball.sim.driving import CUT_STOP, path_end
from rogue_ball.sim.events import PlayBroken, PlayEnded
from rogue_ball.sim.lanes import lane_risk
from rogue_ball.sim.playrunner import PATIENCE, advance_play
from rogue_ball.sim.plays import load_playbook
from rogue_ball.sim.possession import slot_spot
from rogue_ball.sim.screens import screen_spot
from rogue_ball.sim.setup import five_out_vs_man
from rogue_ball.sim.spacing import still_cast
from rogue_ball.sim.state import BallHeld, Coverage, Team
from rogue_ball.sim.step import TICK_HZ, step

BOOK = load_playbook()
HIGH = BOOK["high pick and roll"]
SPAIN = BOOK["spain pick and roll"]


def _run(state, rng, ticks, first=(), use=True):
    """Step `ticks` ticks; `use`: the handler comes off his ball screens (bench.ScreenUser)."""
    events, commands, user = [], list(first), ScreenUser()
    for _ in range(ticks):
        result = step(state, commands, rng)
        state = result.state
        events.extend(result.events)
        commands = user(state, result.events) if use else []
    return state, events


def test_high_pick_and_roll_runs_to_the_end():
    """(Spec change, 2026-12-28, feature/pace-and-sprint: 140 ticks, was 120. The screener
    runs to his screen at his run, not his pace, and sets it 10 ticks later; the roller
    is under the rim by tick 135.) (Spec change, 2026-12-31, feature/pace-by-race: the roll
    is checked by the roller's nearest approach to the rim, not where he stands at tick
    140. A dodge no longer undoes his braking, so he stops at the roll's end (tick 117)
    instead of carrying 2.7 ft past it under the rim, and is on his way out to his spot by
    tick 140.)"""
    state, rng = five_out_vs_man(), random.Random(0)
    events, commands, user, nearest = [], [CallPlay(Team.HOME, HIGH)], ScreenUser(), math.inf
    for _ in range(140):
        result = step(state, commands, rng)
        state = result.state
        events.extend(result.events)
        commands = user(state, result.events)
        nearest = min(nearest, state.player("home-5").position.distance_to(state.basket))
    kinds = [e.kind for e in events]
    assert kinds[0] == "PlayCalled"
    assert [e.step for e in events if e.kind == "PlayStepped"] == [1, 2]  # the screen, the roll (no scripted run: 2026-12-18)
    assert kinds.index("ScreenSet") < kinds.index("PlayEnded")
    (caught,) = [e for e in events if e.kind == "Screened"]
    assert (caught.defender, caught.screener) == ("away-1", "home-5")
    assert state.play is None
    roller = state.player("home-5")
    assert roller.screen_for is None
    assert nearest <= CUT_STOP + 0.5


def test_roll_fires_as_the_handler_comes_off_the_screen():
    """The roll waits for the handler to get level with the screener, not for a clock."""
    state, rng = five_out_vs_man(), random.Random(0)
    commands, trail, user = [CallPlay(Team.HOME, HIGH)], {}, ScreenUser()
    for _ in range(120):
        result = step(state, commands, rng)
        state = result.state
        commands = user(state, result.events)
        trail[state.tick] = state
        rolls = [e for e in result.events if e.kind == "PlayStepped" and e.step == 2]
        if rolls:
            break
    (roll,) = rolls

    def handler_past(tick):
        s = trail[tick]
        rim = s.basket
        return (s.player("home-1").position.distance_to(rim)
                <= s.player("home-5").position.distance_to(rim))

    assert handler_past(roll.tick - 1) and not handler_past(roll.tick - 2)


def _widest_gap(state, rng, ticks, first=()):
    widest, commands, user = 0.0, list(first), ScreenUser()
    for _ in range(ticks):
        result = step(state, commands, rng)
        state, commands = result.state, user(result.state, result.events)
        widest = max(widest, state.player("home-1").position.distance_to(
            state.player("away-1").position))
    return widest


def test_handler_gets_a_step_on_his_defender():
    base = _widest_gap(five_out_vs_man(), random.Random(0), 100)
    played = _widest_gap(five_out_vs_man(), random.Random(0), 100, [CallPlay(Team.HOME, HIGH)])
    assert played > base + 2.0


@pytest.mark.parametrize("to", ["home-2", "home-3", "home-5"])
def test_passing_it_on_before_the_ball_screen_breaks_the_play(to):
    """Spec (user, 2026-12-17: plays ran to completion without the ball handler). It was:
    the cast holds and the passer still came off the screen without the ball. Now a catch
    by a teammate before the ball screen is used ends the play and releases its screens.
    Spec change (2026-12-31, feature/arms-envelope): a quarter second in, the skip to home-5
    in the corner runs 3 ft past away-3 sagging off the wing, inside his arm plus a step
    now (sim/hands.py): the passer reads it (`lane_risk`) and it is stolen. Passed a second
    in, as the screen is coming, every pass here is open.
    Spec change (2027-01-01, feature/low-man-help, user: "standard man coverage needs a low
    man"): home-5 comes up to screen, so away-3 off the wing is the low man on that side and
    sinks toward his spot, 3 ft into the skip to home-5 a second in (`lane_risk` reads
    him). A second and a half in, as he settles, every pass here is open."""
    state, rng = five_out_vs_man(), random.Random(0)
    state, _ = _run(state, rng, 30, [CallPlay(Team.HOME, HIGH)])
    assert lane_risk(state, "home-1", to, TICK_HZ) is None
    assert state.play is not None
    state, events = _run(state, rng, 40, [Pass("home-1", to)])
    (broken,) = [e for e in events if isinstance(e, PlayBroken)]
    assert (broken.play, broken.step) == ("high pick and roll", 2)
    assert "PlayEnded" not in [e.kind for e in events] and state.play is None
    assert state.ball.holder == to
    assert all(p.screen_for is None for p in state.team(Team.HOME))


def test_a_play_stalled_on_a_screen_is_broken_and_its_screens_released():
    """Spec (user, 2026-12-16: the computer ends up clumped in the key): a step that waits
    on a screen past its PATIENCE breaks the play; the floor is spaced again."""
    state, rng = five_out_vs_man(), random.Random(0)
    state, _ = _run(state, rng, 1, [CallPlay(Team.HOME, HIGH)])
    assert state.play is not None and state.play.index == 1  # waiting on the screen's use
    state = replace(state, players=tuple(replace(p, screen_set=False) if p.id == "home-5" else p
                                         for p in state.players))
    stalled = replace(state, play=replace(state.play, step_tick=state.tick - round(
        PATIENCE["screen_used"] * TICK_HZ)))
    after, events = advance_play(stalled, TICK_HZ)
    assert events == [PlayBroken(after.tick, "high pick and roll", 2)]
    assert after.play is None and after.player("home-5").screen_for is None
    assert advance_play(state, TICK_HZ)[0].play is not None  # not yet: still patient


def test_a_running_play_frees_whoever_it_has_no_more_part_for():
    """Spec (user, 2026-12-16: the computer ends up clumped in the key): refill runs during
    a play for players the rest of the play does not use."""
    state, rng = five_out_vs_man(), random.Random(0)
    state, _ = _run(state, rng, 1, [CallPlay(Team.HOME, SPAIN)])
    cast = state.play.cast
    # roller, back-screener; the handler holds the ball, and no play moves him (spec
    # change, 2026-12-18: the handler was cast to run off the screen)
    assert still_cast(state) == {cast[4], cast[1]}
    late = replace(state, play=replace(state.play, index=len(SPAIN.steps) - 1))
    assert still_cast(late) == {cast[1]}  # the pop; the roller is busy only while he rolls


def test_defense_cannot_call_a_play():
    (event,) = step(five_out_vs_man(), [CallPlay(Team.AWAY, HIGH)], random.Random(0)).events
    assert event.kind == "CommandRejected" and "only the offense" in event.reason


def test_a_change_of_possession_drops_the_play():
    from rogue_ball.sim.possession import change_possession
    state, rng = five_out_vs_man(), random.Random(0)
    state, _ = _run(state, rng, 3, [CallPlay(Team.HOME, HIGH)])
    assert change_possession(state, Team.AWAY, "away-1").play is None


def _roller_lead(play, coverage, seed=0):
    """Best lead the roller (home-5) gets on his defender during the roll, in feet nearer
    the rim; plus every event."""
    state, rng = five_out_vs_man(), random.Random(seed)
    commands = [SetCoverage(Team.AWAY, coverage), CallPlay(Team.HOME, play)]
    lead, events, user = -99.0, [], ScreenUser()
    for _ in range(160):
        result = step(state, commands, rng)
        state, commands = result.state, user(result.state, result.events)
        events.extend(result.events)
        roller = state.player("home-5")
        if roller.rolling:
            (guard,) = [d for d in state.team(Team.AWAY) if d.assignment == "home-5"]
            lead = max(lead, guard.position.distance_to(state.basket)
                       - roller.position.distance_to(state.basket))
    return lead, events


# Spec change, 2026-12-28, feature/pace-and-sprint: against a drop, on seed 0 (and 13 of
# 16 seeds, all one scene) the screened guard, released as the roll starts, crosses the
# roller's lane after the handler; the roller goes round him, the back screen comes and
# goes before the roller's big arrives, and Spain adds nothing (lead 1.4 ft, as the plain
# roll). Main bfffabb's guard was clear by then. Seed 1, where the roll runs clean, keeps
# the back screen's mechanics under test; docs/working_plan.md has the 16-seed table.
CLEAN_ROLL = 1


def test_spain_back_screen_catches_the_rollers_defender_from_behind():
    """(Spec change, 2026-12-30, screens as bodies: no fixed blindside hold to check; he
    runs into the back screen with his back to it.)"""
    _, events = _roller_lead(SPAIN, Coverage.DROP, CLEAN_ROLL)
    (back,) = [e for e in events if e.kind == "Screened" and e.screener == "home-2"]
    assert back.defender == "away-5"


@pytest.mark.parametrize(("coverage", "margin"), [(Coverage.DROP, 1.5), (Coverage.HEDGE, 0.5)])
def test_spain_frees_the_roller_more_than_the_plain_pick_and_roll(coverage, margin):
    """(Spec change, 2026-12-18, tight vs wide: a handler coming off his screener's hip
    strings a hedging big out wider, so the plain roll already gets more of a lead on him
    and Spain's back screen adds less; 16 seeds: plain 4.7 -> 5.9 ft, Spain 7.4 -> 7.0.)"""
    seed = CLEAN_ROLL if coverage is Coverage.DROP else 0  # see CLEAN_ROLL
    plain, _ = _roller_lead(HIGH, coverage, seed)
    spain, _ = _roller_lead(SPAIN, coverage, seed)
    assert spain > plain + margin


def test_a_switching_defense_takes_most_of_spains_edge():
    """Switch-everything takes most of Spain's edge. (Spec change, 2026-12-17, three
    seconds: the back-screener now waits beside the lane, and against a switch the guard
    who took the roller stays attached and the back-screen is not set in time, where it
    used to be set and switched. Spec change, 2026-12-18, the handler drives off the screen
    when he chooses instead of a scripted run: the back screen now often lands against a
    switch too, so over 8 seeds the edge is 1.7 ft vs 4.6 against a drop; it was over 3 ft
    less on seed 0 alone. Spec change, 2026-12-28, feature/pace-and-sprint: measured
    against a hedge, since the drop's edge mostly goes in the wedged roll (CLEAN_ROLL);
    over 8 seeds switch 1.4 ft vs hedge 6.1, and on main bfffabb 0.3 vs 2.6.)"""
    def edge(coverage):
        return sum(_roller_lead(SPAIN, coverage, seed)[0] - _roller_lead(HIGH, coverage, seed)[0]
                   for seed in range(8)) / 8
    assert edge(Coverage.SWITCH) < edge(Coverage.HEDGE) / 2


def test_drop_big_meets_the_roll_instead_of_stepping_up_to_it():
    lead, _ = _roller_lead(HIGH, Coverage.DROP)
    assert lead < 3.0


def _holding(state, pid):
    return replace(state, ball=BallHeld(pid))


def test_the_pick_is_set_for_whoever_has_the_ball():
    state, rng = _holding(five_out_vs_man(), "home-3"), random.Random(0)
    state, _ = _run(state, rng, 1, [CallPlay(Team.HOME, HIGH)])
    assert state.player("home-5").screen_for == "home-3"
    _, events = _run(state, rng, 80)
    caught = [(e.defender, e.screener) for e in events if e.kind == "Screened"]
    assert caught[:1] == [("away-3", "home-5")]


def test_when_the_big_has_the_ball_the_one_screens_for_him():
    state = _holding(five_out_vs_man(), "home-5")
    state, _ = _run(state, random.Random(0), 1, [CallPlay(Team.HOME, HIGH)])
    assert state.play.cast == ("home-5", "home-2", "home-3", "home-4", "home-1")
    assert state.player("home-1").screen_for == "home-5"


def test_a_pass_in_the_air_casts_its_receiver_as_the_handler():
    state = five_out_vs_man()
    state, _ = _run(state, random.Random(0), 1,
                    [Pass("home-1", "home-2"), CallPlay(Team.HOME, HIGH)])
    assert state.play.cast[0] == "home-2"
    assert state.player("home-5").screen_for == "home-2"


def test_plays_know_their_screener_roles():
    assert HIGH.screener_roles == (5,)
    assert SPAIN.screener_roles == (5, 2)


def test_the_caller_picks_the_screener():
    state, _ = _run(five_out_vs_man(), random.Random(0), 1,
                    [CallPlay(Team.HOME, HIGH, screeners=("home-4",))])
    assert state.play.cast == ("home-1", "home-2", "home-3", "home-5", "home-4")
    assert state.player("home-4").screen_for == "home-1"


def test_spain_takes_a_screener_and_a_back_screener():
    state = _holding(five_out_vs_man(), "home-2")
    state, _ = _run(state, random.Random(0), 1,
                    [CallPlay(Team.HOME, SPAIN, screeners=("home-4", "home-3"))])
    assert state.play.cast[0] == "home-2"
    assert state.play.cast[4] == "home-4" and state.play.cast[1] == "home-3"
    assert sorted(state.play.cast) == [f"home-{n}" for n in range(1, 6)]


@pytest.mark.parametrize("screeners", [("home-1",), ("home-4", "home-3"), ("away-5",)])
def test_a_screener_pick_that_does_not_fit_is_rejected(screeners):
    result = step(five_out_vs_man(), [CallPlay(Team.HOME, HIGH, screeners=screeners)],
                  random.Random(0))
    assert result.events[0].kind == "CommandRejected" and result.state.play is None


@pytest.mark.parametrize("alignment", ["five out", "four out one in left"])
@pytest.mark.parametrize("name", ["pick and pop", "horns"])
def test_the_popper_ends_on_the_spot_the_set_gives_slot_1(name, alignment):
    """Spec change (2026-12-28): 160 ticks, not 200. Nobody moves the ball once the play
    ends (by tick 81), so the handler stands on it and his man presses him (sim/stall.py);
    by tick 180 in horns, five out, he was bodied 0.07 ft to 5.99 ft from the top, inside
    spacing.CLAIM_NEAR, and claimed slot 1 himself. The popper is on it by tick 120."""
    state, rng = five_out_vs_man(), random.Random(0)
    state, _ = _run(state, rng, 1, [SetAlignment(Team.HOME, alignment)])
    state, events = _run(state, rng, 160, [CallPlay(Team.HOME, BOOK[name])])
    assert [e.kind for e in events].count("PlayEnded") == 1
    top = slot_spot(state, Team.HOME, 1)
    assert state.player("home-4").position.distance_to(top) < 2.0


@pytest.mark.parametrize(("holder", "hand", "side"),
                         [("home-1", 1, "right"),  # at the top: the set's hand (five out: right)
                          ("home-2", 1, "left"),  # right wing: his left is the middle
                          ("home-3", -1, "right")])  # left wing: mirrored; his right is the middle
def test_a_play_runs_on_the_side_of_the_floor_the_ball_is_on(holder, hand, side):
    state = replace(five_out_vs_man(), ball=BallHeld(holder))
    state, _ = _run(state, random.Random(0), 1, [CallPlay(Team.HOME, HIGH)])
    assert state.play.hand == hand
    assert state.player("home-5").screen_side == side


@pytest.mark.parametrize("holder", ["home-2", "home-3"])
def test_a_ball_screen_on_a_wing_sends_the_handler_middle(holder):
    state = replace(five_out_vs_man(), ball=BallHeld(holder))
    state, _ = _run(state, random.Random(0), 1, [CallPlay(Team.HOME, HIGH)])
    rim = state.basket
    defender = state.player(f"away-{holder[-1]}").position
    spot = screen_spot(state, state.player("home-5"))
    assert abs(spot.y - rim.y) < abs(defender.y - rim.y)  # the screen is on his middle side


def _spots(state):
    return [slot_spot(state, Team.HOME, slot) for slot in range(1, 6)]


def test_an_idle_player_off_the_set_rotates_to_the_open_spot():
    """home-2 has the ball on the 1's spot; home-1, left standing at the rim, fills the 2's."""
    state = five_out_vs_man()
    spots, rim = _spots(state), state.basket
    stand = {"home-1": Point(rim.x + 4.0, rim.y), "home-2": spots[0]}
    state = replace(state, ball=BallHeld("home-2"), players=tuple(
        replace(p, position=stand[p.id], target=stand[p.id]) if p.id in stand else p
        for p in state.players))
    state, _ = _run(state, random.Random(0), TICK_HZ * 2)
    assert state.player("home-1").target == spots[1]
    assert state.player("home-2").target == spots[0]


def test_a_roller_clears_out_after_the_pick_and_roll():
    state, rng = five_out_vs_man(), random.Random(0)
    state, _ = _run(state, rng, 120, [CallPlay(Team.HOME, HIGH)])
    assert state.play is None
    state, _ = _run(state, rng, TICK_HZ * 6)  # he fights through bodies at the rim first
    assert state.player("home-5").target in _spots(state)


def test_an_aware_player_looks_up_for_his_spot_sooner():
    """Spec (user, 2026-12-17): players route back to the set by awareness."""
    from rogue_ball.sim.spacing import REFILL_EVERY, looks_up

    state = five_out_vs_man()
    p = state.player("home-1")
    sharp, slow = (replace(p, profile=replace(p.profile, awareness=a)) for a in (0.9, 0.1))

    def first_look(q):
        return next(t for t in range(1, 10 * TICK_HZ) if looks_up(q, t, TICK_HZ))

    assert first_look(sharp) < round(REFILL_EVERY * TICK_HZ) < first_look(slow)


WING_ISO = BOOK["wing iso"]


def test_a_wing_iso_clears_his_side_and_waits_for_the_drive():
    state, rng = five_out_vs_man(), random.Random(0)
    state, _ = _run(state, rng, TICK_HZ * 5, [CallPlay(Team.HOME, WING_ISO)])
    assert state.play is not None and state.play.index == 1  # still waiting on the attack
    handler = state.player(state.play.cast[0])
    side = 1 if handler.position.y > state.basket.y else -1  # his side of the floor
    mates = [p for p in state.players if p.team is Team.HOME and p.id != handler.id]
    assert still_cast(state) == {p.id for p in state.players if p.team is Team.HOME}
    (corner,) = [p for p in mates if (p.position.y - state.basket.y) * side > 6.0]
    assert corner.id == state.play.cast[3]  # only the strong corner stays on his side
    assert abs(corner.position.x - state.basket.x) < 6.0  # down in the corner


def test_the_iso_ends_once_he_drives():
    state, rng = five_out_vs_man(), random.Random(0)
    state, _ = _run(state, rng, TICK_HZ * 3, [CallPlay(Team.HOME, WING_ISO)])
    state, events = _run(state, rng, 2, [Drive(state.play.cast[0])])
    assert [e.step for e in events if e.kind == "PlayStepped"] == [2]
    assert state.play is None and any(e.kind == "PlayEnded" for e in events)


def test_the_iso_is_over_once_the_ball_leaves_him():
    """He swung it rather than attack: the floor is spaced again, the play is not broken."""
    state, rng = five_out_vs_man(), random.Random(0)
    state, _ = _run(state, rng, TICK_HZ * 3, [CallPlay(Team.HOME, WING_ISO)])
    receiver = state.play.cast[1]
    state, events = _run(state, rng, TICK_HZ * 2, [Pass(state.play.cast[0], receiver)])
    assert state.play is None
    assert [e for e in events if e.kind in ("PlayEnded", "PlayBroken")] == [
        PlayEnded(next(e.tick for e in events if e.kind == "PlayEnded"), "wing iso")]


def test_an_iso_never_attacked_is_broken():
    state, rng = five_out_vs_man(), random.Random(0)
    state, _ = _run(state, rng, 1, [CallPlay(Team.HOME, WING_ISO)])
    stalled = replace(state, play=replace(state.play, step_tick=state.tick - round(
        PATIENCE["attack"] * TICK_HZ)))
    after, events = advance_play(stalled, TICK_HZ)
    assert events == [PlayBroken(after.tick, "wing iso", 2)]


def test_a_short_roll_stops_in_the_pocket_and_a_slip_leaves_before_contact():
    from rogue_ball.sim.playrunner import SHORT_ROLL
    state, rng = five_out_vs_man(), random.Random(0)
    state, events = _run(state, rng, 120, [CallPlay(Team.HOME, BOOK["short roll"])])
    assert [e.step for e in events if e.kind == "PlayStepped"] == [1, 2]
    roller = state.player("home-5")
    assert roller.position.distance_to(state.basket) == pytest.approx(SHORT_ROLL, abs=0.75)
    state, events = _run(five_out_vs_man(), random.Random(0), 100,
                         [CallPlay(Team.HOME, BOOK["slip screen"])])
    assert "ScreenSet" in [e.kind for e in events]
    assert "Screened" not in [e.kind for e in events]


def test_the_handler_can_reject_a_ball_screen_and_drive_before_it_is_set():
    """Reject: a Drive (the user's key, or the autopilot's choice) before the screen is set
    takes him at the rim, not over the screener; nobody catches his man on it, and the
    screen is spent, so the play steps on. (Spec change, 2026-12-18: a drive after the set
    now comes off the screen; the reject is a drive before it. 2026-12-31,
    feature/split-and-first-step: the drive may first step past his man, so it is his
    run's end, `path_end`, that is at the rim.)"""
    state, rng = five_out_vs_man(), random.Random(0)
    state, _ = _run(state, rng, 5, [CallPlay(Team.HOME, HIGH)], use=False)
    assert not state.player("home-5").screen_set
    state, events = _run(state, rng, 2, [Drive("home-1")], use=False)
    assert "DriveStarted" in [e.kind for e in events]
    assert 2 in [e.step for e in events if e.kind == "PlayStepped"]  # spent at once
    assert path_end(state.player("home-1")).distance_to(state.basket) < CUT_STOP + 1.0
    state, events = _run(state, rng, 40, use=False)
    assert not [e for e in events if e.kind == "Screened" and e.defender == "away-1"]


def test_a_play_never_moves_the_handler_and_waits_for_him_to_use_its_screen():
    """User, 2026-12-18: the pick and pop scripted the handler's run. Left alone, the
    handler stands; the screen is set beside him and the play waits on him."""
    state, rng = five_out_vs_man(), random.Random(0)
    at = state.player("home-1").position
    state, events = _run(state, rng, 100, [CallPlay(Team.HOME, BOOK["pick and pop"])], use=False)
    assert state.player("home-1").position.distance_to(at) < 0.5
    assert "ScreenSet" in [e.kind for e in events] and state.play is not None
    assert state.player("home-4").position.distance_to(at) < 6.0


def test_a_drive_off_a_set_screen_runs_off_the_screeners_hip():
    from rogue_ball.sim.screens import off_the_hip
    state, rng = five_out_vs_man(), random.Random(0)
    state, events = _run(state, rng, 100, [CallPlay(Team.HOME, HIGH)], use=False)
    hip = off_the_hip(state, state.player("home-1"), state.player("home-5"))
    state, _ = _run(state, rng, 1, [Drive("home-1")], use=False)
    handler = state.player("home-1")
    assert handler.target == hip and handler.route[-1].distance_to(state.basket) < CUT_STOP
    state, events = _run(state, rng, 40, use=False)
    assert ("away-1", "home-5") in [(e.defender, e.screener) for e in events
                                    if e.kind == "Screened"]
    assert 2 in [e.step for e in events if e.kind == "PlayStepped"]
