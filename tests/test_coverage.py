import math
import random
from dataclasses import replace

import pytest

from rogue_ball.bench import ScreenUser
from rogue_ball.court import Point
from rogue_ball.input import DEFAULT_KEYMAP, action_to_command
from rogue_ball.options import on_ball_options
from rogue_ball.sim.autopilot import IceRead, Scout
from rogue_ball.sim.commands import CallPlay, Drive, FlipScreen, SetCoverage
from rogue_ball.sim.defense import (
    DROP_DEPTH,
    GUARD_DISTANCE,
    ICE_FORCE,
    SWITCH_SHOW,
    drop_spot,
    goal_side,
    screen_coverage_target,
    screen_side_angle,
)
from rogue_ball.sim.plays import load_playbook
from rogue_ball.sim.reaction import reaction_ticks
from rogue_ball.sim.screens import FLIPPED_SIDE, iced
from rogue_ball.sim.setup import five_out_vs_man
from rogue_ball.sim.state import BallHeld, Coverage, Team
from rogue_ball.sim.step import TICK_HZ, step

HIGH = load_playbook()["high pick and roll"]


def _screen_window(coverage):
    """Run the high PnR against `coverage`, the handler driving off it as the user would;
    yield each state while home-5's screen is set, with the events seen so far."""
    state, rng = five_out_vs_man(), random.Random(0)
    commands = [SetCoverage(Team.AWAY, coverage), CallPlay(Team.HOME, HIGH)]
    events, user = [], ScreenUser()
    for _ in range(120):
        result = step(state, commands, rng)
        state, commands = result.state, user(result.state, result.events)
        events.extend(result.events)
        if state.player("home-5").screen_set:
            yield state, events


def test_drop_sits_deep_instead_of_guarding_the_screener():
    window = [state for state, _ in _screen_window(Coverage.DROP)]
    for st in window:
        big, screener = st.player("away-5"), st.player("home-5")
        assert big.assignment == "home-5"
        guarding_depth = screener.position.distance_to(st.basket) - GUARD_DISTANCE
        assert big.position.distance_to(st.basket) < guarding_depth - 2.0
        assert big.target.distance_to(st.basket) <= DROP_DEPTH + 0.1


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


def test_switch_shows_where_the_ball_comes_off_the_screen():
    """A screen set beside the handler: the screener's defender steps past the screener on
    the far side from the ball (the handler's route runs over the screener's spot), not to
    the screener's goal side, where the screener walls him off once they swap."""
    state = step(five_out_vs_man(), [SetCoverage(Team.AWAY, Coverage.SWITCH)],
                 random.Random(0)).state
    ball, at = Point(30.0, 25.0), Point(30.0, 30.0)
    moved = {"home-1": replace(state.player("home-1"), position=ball),
             "home-5": replace(state.player("home-5"), position=at, screen_for="home-1",
                               screen_set=True)}
    state = replace(state, players=tuple(moved.get(p.id, p) for p in state.players))
    target = screen_coverage_target(state, state.player("home-5"))
    exit_spot = Point(at.x, at.y + SWITCH_SHOW)
    guard_spot = goal_side(at, state.basket, GUARD_DISTANCE)  # where he stood before
    assert target.distance_to(exit_spot) < 2.0 < target.distance_to(guard_spot)


def test_coverage_call_event_and_default():
    state = five_out_vs_man()
    assert state.calls.coverage(Team.AWAY) is Coverage.DROP
    result = step(state, [SetCoverage(Team.AWAY, Coverage.SWITCH)], random.Random(0))
    (event,) = result.events
    assert (event.kind, event.coverage) == ("CoverageSet", "switch")
    assert result.state.calls.coverage(Team.AWAY) is Coverage.SWITCH


def test_contain_roll_never_steps_back_out():
    from dataclasses import replace

    from rogue_ball.court import LEFT_RIM, Point
    from rogue_ball.sim.defense import contain_roll
    big = replace(five_out_vs_man().player("away-5"), position=Point(LEFT_RIM.x + 12, LEFT_RIM.y))
    roller = Point(LEFT_RIM.x + 22, LEFT_RIM.y)
    spot = contain_roll(big, roller, LEFT_RIM)
    assert spot.distance_to(LEFT_RIM) == pytest.approx(12.0)  # stays down, on the roll line
    near = Point(LEFT_RIM.x + 8, LEFT_RIM.y)
    assert contain_roll(big, near, LEFT_RIM).distance_to(LEFT_RIM) == pytest.approx(8 - GUARD_DISTANCE)


def test_a_crossed_pair_switches_a_screen_under_drop():
    """The guard is on the screener and the big on the handler: the screen is their chance
    to get back to their own men, so they switch it though the call is drop."""
    state, rng = five_out_vs_man(), random.Random(0)
    men = {"away-1": "home-5", "away-5": "home-1"}
    state = replace(state, players=tuple(replace(p, assignment=men.get(p.id, p.assignment))
                                         for p in state.players))
    commands, events = [SetCoverage(Team.AWAY, Coverage.DROP), CallPlay(Team.HOME, HIGH)], []
    for _ in range(120):
        result = step(state, commands, rng)
        state, commands = result.state, []
        events.extend(result.events)
    assert [(e.defender, e.other) for e in events if e.kind == "Switched"] == [("away-5", "away-1")]
    assert state.player("away-1").assignment == "home-1"
    assert state.player("away-5").assignment == "home-5"


def _with_big(state, awareness):
    """away-5, home-5's defender, with `awareness`."""
    big = state.player("away-5")
    big = replace(big, profile=replace(big.profile, awareness=awareness))
    return replace(state, players=tuple(big if p.id == big.id else p for p in state.players))


def _coming_screen(state, apart):
    """home-5 coming to screen for home-1 (who has the ball), `apart` feet from him."""
    ball = state.player("home-1").position
    moved = replace(state.player("home-5"), position=Point(ball.x, ball.y + apart),
                    screen_for="home-1", screen_set=False)
    return replace(state, players=tuple(moved if p.id == moved.id else p for p in state.players))


@pytest.mark.parametrize("coverage", [Coverage.DROP, Coverage.HEDGE])
def test_an_aware_big_reads_the_screen_coming_sooner(coverage):
    """Ten feet out an average big still guards the screener; an aware one is already in
    his coverage, an unaware one not even at seven feet."""
    state = step(five_out_vs_man(), [SetCoverage(Team.AWAY, coverage)], random.Random(0)).state
    def reads(awareness, apart):
        st = _coming_screen(_with_big(state, awareness), apart)
        return screen_coverage_target(st, st.player("home-5")) is not None

    reads = {a: [reads(a, apart) for apart in (10.0, 7.0)] for a in (0.2, 0.5, 0.9)}
    assert reads == {0.2: [False, False], 0.5: [False, True], 0.9: [True, True]}


def test_drop_reads_the_roll_ahead_or_behind_by_awareness():
    """A big dropping against a roll reads the roller where he is going (aware) or where he
    was (unaware): the aware big sits nearer the rim, in front of the roll; the unaware
    one farther out, where the roller has already run past."""
    state = step(five_out_vs_man(), [], random.Random(0)).state
    ball = state.player("home-1").position
    rolling = replace(state.player("home-5"), position=Point(16.0, 25.0),
                      velocity=Point(-15.0, 0.0), rolling=True, screen_for=None)
    state = replace(state, players=tuple(rolling if p.id == rolling.id else p
                                         for p in state.players))
    depth = {a: screen_coverage_target(_with_big(state, a), rolling).distance_to(state.basket)
             for a in (0.2, 0.5, 0.9)}
    assert depth[0.9] < depth[0.5] < depth[0.2]
    assert ball.distance_to(state.basket) > DROP_DEPTH


def test_ice_jumps_the_screen_and_drops_the_big_away_from_it():
    """Under ice the handler's man stands top side, on the screen side of the ball, so the
    screen walls nobody; the big drops to the side away from it."""
    (state, events), *_ = _screen_window(Coverage.ICE)
    handler, screener = state.player("home-1"), state.player("home-5")
    guard, big = state.player("away-1"), state.player("away-5")
    side = screener.position.y - handler.position.y  # the screen is set across the floor
    assert (guard.position.y - handler.position.y) * side > 1.0
    assert (big.target.y - handler.position.y) * side < -1.0
    assert not [e for e in events if e.kind == "Screened"]


def test_an_iced_handler_drives_away_from_the_screen():
    """Iced, the drive does not go over the screen (off his screener's hip): his man is in
    the way. It goes downhill, away from it, at the dropped big."""
    (state, _), *_ = _screen_window(Coverage.ICE)
    screener = state.player("home-5")
    below = replace(screener, position=Point(screener.position.x - 3.0, screener.position.y))
    state = replace(state, players=tuple(below if p.id == below.id else p for p in state.players))
    driven = step(state, [Drive("home-1")], random.Random(0)).state
    handler = driven.player("home-1")
    assert handler.route == ()
    assert handler.target.distance_to(state.basket) < 10.0


def _iced_then(flip):
    """The high PnR against ice, the handler driving off a set screen as the user would;
    `flip`, the screener flips it the tick his screen is first iced. The events."""
    state, rng = five_out_vs_man(), random.Random(0)
    commands = [SetCoverage(Team.AWAY, Coverage.ICE), CallPlay(Team.HOME, HIGH)]
    events, user = [], ScreenUser()
    for _ in range(120):
        result = step(state, commands, rng)
        state, commands = result.state, user(result.state, result.events)
        events.extend(result.events)
        screener, handler = state.player("home-5"), state.player("home-1")
        if flip and screener.screen_for and not screener.screen_flipped \
                and iced(state, handler, screener):
            commands = [*commands, FlipScreen("home-5")]
    return events


def test_a_flipped_screen_catches_the_man_who_iced_it():
    """Flipped, the screen is set on the side the handler's man has left: he drives off it
    and his man is caught on it. Iced and not flipped, nobody is caught."""
    caught = {flip: [e.defender for e in _iced_then(flip) if e.kind == "Screened"]
              for flip in (False, True)}
    assert caught == {False: [], True: ["away-1"]}


def test_a_screen_flips_once():
    state = five_out_vs_man()
    screener = replace(state.player("home-5"), screen_for="home-1", screen_side="right")
    state = replace(state, players=tuple(screener if p.id == screener.id else p
                                         for p in state.players))
    flipped = step(state, [FlipScreen("home-5")], random.Random(0))
    again = step(flipped.state, [FlipScreen("home-5")], random.Random(0))
    assert flipped.state.player("home-5").screen_side == "left"
    assert [e.kind for e in flipped.events if e.kind in ("ScreenFlipped", "CommandRejected")] \
        == ["ScreenFlipped"]
    assert [e.reason for e in again.events if e.kind == "CommandRejected"] \
        == ["he has flipped this screen"]


def test_the_computer_screener_flips_the_ice_after_his_reaction_time():
    """The computer's screener reads the ice no faster than his awareness lets him: the
    flip comes his reaction time after his screen was first iced, and not before."""
    (state, _), *_ = _screen_window(Coverage.ICE)
    assert iced(state, state.player("home-1"), state.player("home-5"))
    read, wait = IceRead(Team.HOME), reaction_ticks(state.player("home-5"), TICK_HZ)
    calls = [read.command(replace(state, tick=state.tick + t)) for t in range(wait + 1)]
    assert calls == [[]] * wait + [[FlipScreen("home-5")]]


def test_the_user_flips_his_ball_screen_with_a_key():
    """The user has the computer's lever: his flip key flips the screen set for his
    handler, and the on-ball panel offers it until it is used. The key is F, shift-f (the
    user's call, 2026-12-26; it was o)."""
    (state, _), *_ = _screen_window(Coverage.ICE)
    command = action_to_command(state, DEFAULT_KEYMAP["F"], Team.HOME)
    assert command == FlipScreen("home-5")
    assert ("F", "5 flips the screen") in [(o.key, o.label) for o in
                                           on_ball_options(state, DEFAULT_KEYMAP, Team.HOME)]
    flipped = step(state, [command], random.Random(0)).state
    assert flipped.player("home-5").screen_flipped
    assert "5 flips the screen" not in [o.label for o in
                                        on_ball_options(flipped, DEFAULT_KEYMAP, Team.HOME)]


def _on_the_way(coverage):
    """The high PnR's first states with home-5 on his way to screen for home-1, not set."""
    state, rng = five_out_vs_man(), random.Random(0)
    commands = [SetCoverage(Team.AWAY, coverage), CallPlay(Team.HOME, HIGH)]
    for _ in range(120):
        state, commands = step(state, commands, rng).state, []
        screener = state.player("home-5")
        if screener.screen_set:
            return
        if screener.screen_for == "home-1":
            yield state


def test_the_user_flips_the_screen_during_the_play_before_it_sets():
    """No side to pick when the play is called: Shift-F while the screener is on his way
    sends him to the handler's other side, where he sets it (the user's call, 2026-12-26)."""
    state = next(_on_the_way(Coverage.DROP))
    side = state.player("home-5").screen_side
    assert ("F", "5 flips the screen") in [(o.key, o.label) for o in
                                           on_ball_options(state, DEFAULT_KEYMAP, Team.HOME)]
    command = action_to_command(state, DEFAULT_KEYMAP["F"], Team.HOME)
    assert command == FlipScreen("home-5")
    rng, commands = random.Random(0), [command]
    for _ in range(80):
        state, commands = step(state, commands, rng).state, []
        if state.player("home-5").screen_set:
            break
    assert state.player("home-5").screen_set
    assert state.player("home-5").screen_side == FLIPPED_SIDE[side]


def test_the_computer_screener_reads_no_ice_before_his_screen_sets():
    """Playing the computer, 2026-12-26: its screeners flipped 285 of 348 screens, mostly
    before they set, as a guard trailing top side read as ice. The screen must be up."""
    way = list(_on_the_way(Coverage.ICE))
    assert any(iced(st, st.player("home-1"), st.player("home-5")) for st in way)
    read = IceRead(Team.HOME)
    assert [read.command(st) for st in way] == [[]] * len(way)


def test_the_coach_s_early_flip_sends_the_trip_s_first_ball_screen_to_the_other_side():
    state = next(_on_the_way(Coverage.DROP))
    read = IceRead(Team.HOME)
    assert read.command(state, early=True) == [FlipScreen("home-5")]
    assert read.command(replace(state, tick=state.tick + 1), early=True) == []


def test_the_scout_files_the_screen_side_by_flips_before_the_set():
    """SIDE is True for a ball screen flipped before it set, False for one set as the play
    had it, and a flip of a set screen (a read of the defense) leaves it False."""
    way = next(_on_the_way(Coverage.DROP))
    flip = [FlipScreen("home-5")]

    def filed(state, commands):
        scout, rng = Scout(Team.HOME), random.Random(0)
        for _ in range(80):
            scout.watch(state)
            state, commands = step(state, commands, rng).state, []
            if state.player("home-5").screen_set:
                scout.watch(state)
                return scout.flipped_early
        return "never set"

    assert filed(way, flip) is True
    assert filed(way, []) is False
    (set_state, _), *_ = _screen_window(Coverage.ICE)
    scout = Scout(Team.HOME)
    scout.watch(set_state)
    scout.watch(step(set_state, flip, random.Random(0)).state)
    assert scout.flipped_early is not True


def _put(state, pid, **changes):
    p = replace(state.player(pid), **changes)
    return replace(state, players=tuple(p if q.id == pid else q for q in state.players))


def _side_screen(across, big=(14.5, 18.0), handler=(17.5, 28.0)):
    """Ice called; home-1 dribbling 20 ft up the floor and `across` feet to the side of the
    rim, at rest; home-5's screen set 3 ft inside him (his middle side); away-5, home-5's
    man, with (top speed, acceleration) `big`, home-1 with `handler`."""
    state = step(five_out_vs_man(), [SetCoverage(Team.AWAY, Coverage.ICE)],
                 random.Random(0)).state
    rim = state.basket
    ball = Point(rim.x + 20.0, rim.y + across)
    inside = -3.0 if across > 0 else 3.0
    state = _put(state, "home-1", position=ball, velocity=Point(0.0, 0.0),
                 max_speed=handler[0], acceleration=handler[1])
    state = replace(state, ball=BallHeld("home-1", dribbled=True))
    state = _put(state, "home-5", position=Point(ball.x + 1.0, ball.y + inside),
                 screen_for="home-1", screen_side="left", screen_set=True)
    return _put(state, "away-5", position=Point(rim.x + 12.0, rim.y + 5.0),
                max_speed=big[0], acceleration=big[1])


def test_side_ice_puts_the_big_below_the_screen_on_the_baseline_side():
    """On a side screen the ice big takes the baseline away (user, 2027-01-01): below the
    screen, between the handler and the baseline, not back on his line to the rim."""
    state = _side_screen(16.0)
    rim, ball = state.basket, state.player("home-1").position
    screener = state.player("home-5").position
    spot = screen_coverage_target(state, state.player("home-5"))
    assert rim.x < spot.x < screener.x  # below the screen, above the rim's level
    assert abs(spot.y - ball.y) < abs(screener.y - ball.y) + 0.01  # no farther in than the screen
    on_rim_line = ball.y + (rim.y - ball.y) * (ball.x - spot.x) / (ball.x - rim.x)
    assert abs(spot.y - rim.y) > abs(on_rim_line - rim.y)  # baseline side of his rim line


def test_a_slower_big_contains_the_side_ice_from_deeper():
    """How deep the ice big sits is his speed against the handler's: a slower big (or a
    quicker handler) needs more ground to slide across the baseline drive in time."""
    def depth(**kw):
        state = _side_screen(16.0, **kw)
        return state.player("home-1").position.x \
            - screen_coverage_target(state, state.player("home-5")).x

    assert depth(big=(16.5, 24.0)) < depth() < depth(big=(11.0, 9.0))
    assert depth(handler=(14.5, 18.0)) < depth()


def test_top_of_key_ice_still_drops_the_big_away_from_the_screen():
    """Ice at the top has no baseline to take away: the big plays the drop spot read
    ICE_FORCE off to the side away from the screen, as before."""
    state = _side_screen(2.0)
    handler = state.player("home-1")
    a = screen_side_angle(state, handler, "left") + math.pi
    shift = Point(ICE_FORCE * math.cos(a), ICE_FORCE * math.sin(a))
    assert screen_coverage_target(state, state.player("home-5")) \
        == drop_spot(state, state.player("away-5"), state.player("home-5"), shift=shift)
