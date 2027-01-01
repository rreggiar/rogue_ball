import random
from dataclasses import replace

from rogue_ball.court import Point
from rogue_ball.input import (
    DEFAULT_KEYMAP,
    DEFAULT_PLAYBOOK,
    CallHelp,
    PassTo,
    TogglePause,
    action_to_command,
)
from rogue_ball.options import (
    calls_options,
    command_label,
    hint_line,
    on_ball_options,
    play_options,
)
from rogue_ball.sim.commands import (
    CallPlay,
    CallTimeout,
    Cut,
    Drive,
    Pass,
    PullBack,
    SetCoverage,
    SetDefense,
    SetHelp,
    SetPressure,
    Shoot,
)
from rogue_ball.sim.periods import start_game
from rogue_ball.sim.setup import five_out_vs_man
from rogue_ball.sim.state import BallHeld, BallOut, Coverage, Help, Pressure, Scheme, Team
from rogue_ball.sim.step import TICK_HZ, step


def test_start_of_possession_lists_shoot_drive_and_four_passes():
    options = on_ball_options(five_out_vs_man(), DEFAULT_KEYMAP, Team.HOME)
    # spec change (user, 2026-12-27): a set man can bite, so the fake is on the menu
    assert [o.key for o in options] == ["s", "d", "a", "S", "2", "3", "4", "5", "w/e/r/t"]  # h/j/k/l steer
    assert options[0].label.startswith("shoot: three ")
    assert options[0].label.endswith("%")
    # spec change (strip refit, feature/ball-bounce): the odds are of knocking it loose, about
    # a third of which the defense comes up with, so they rose to keep the steals; spec change
    # (strip refit to drives, 2026-12-29): refit 0.0165 -> 0.0145 once the drives were back;
    # spec change (2026-12-31, refactor/onball-as-bodies): 0.0145 -> 0.0100 once the strip went
    # with where the ball is (`ball_in_reach`), for the same 1.6 steals per 100 trips
    # spec change (2026-12-31, feature/beat-hip-past): the beat shown is the drive's share
    # (onball `drive_beat`), not one duel's roll
    # spec change (user, 2027-01-01, fix/price-truth): DRIVE_BEAT fit to the sim's beats,
    # 0.19 -> 0.21
    assert options[1].label == "drive at 1: beat 21%, strip 1.0%"
    assert options[2].label == "pull back"
    # spec change (2026-12-31, feature/fake-timing): the set man's odds are his read of the
    # shot he would jump with (sim/fake.py), not SET_BITE x BASE_BITE: 6% -> 10%
    assert options[3].label == "shot fake: 1 bites 10%"
    assert options[4].label.startswith("pass to 2: defender ")
    assert options[-1].label == "back-cut 2/3/4/5 (twice: through)"


def test_lane_risk_marks_skips_over_a_sagging_wing_not_swings():
    labels = {o.key: o.label for o in on_ball_options(five_out_vs_man(), DEFAULT_KEYMAP, Team.HOME)}
    assert labels["4"].endswith(", lane risk") and labels["5"].endswith(", lane risk")
    assert "lane risk" not in labels["2"] and "lane risk" not in labels["3"]


def test_rebinding_changes_the_panel():
    keymap = {k: a for k, a in DEFAULT_KEYMAP.items() if a != PassTo(4)} | {"q": PassTo(4)}
    keys = [o.key for o in on_ball_options(five_out_vs_man(), keymap, Team.HOME)]
    assert "q" in keys and "4" not in keys


def test_no_options_without_our_ball():
    state = five_out_vs_man()
    assert on_ball_options(replace(state, ball=BallHeld("away-1")), DEFAULT_KEYMAP, Team.HOME) == []
    in_flight = step(state, [Pass("home-1", "home-2")], random.Random(0)).state
    assert on_ball_options(in_flight, DEFAULT_KEYMAP, Team.HOME) == []


def test_hint_line_follows_the_keymap():
    assert hint_line(DEFAULT_KEYMAP) == "SPACE pause   ESCAPE quit"
    keymap = {k: a for k, a in DEFAULT_KEYMAP.items() if a != TogglePause()} | {"p": TogglePause()}
    assert hint_line(keymap) == "P pause   ESCAPE quit"


def test_command_labels():
    assert command_label(Pass("home-1", "home-3")) == "pass to 3"
    assert command_label(Shoot("home-1")) == "shoot"
    assert command_label(Drive("home-1")) == "drive"
    assert command_label(PullBack("home-1")) == "pull back"
    assert command_label(Cut("home-3")) == "cut 3"


def test_the_calls_line_then_the_standing_calls_for_this_end():
    """Spec change (timeouts): the calls line lists t timeout, and the timeouts left end
    the list at both ends (none without a game clock)."""
    state = five_out_vs_man(Team.AWAY)  # home on defense
    labels = [(o.key, o.label) for o in calls_options(state, DEFAULT_KEYMAP, Team.HOME)]
    assert labels == [("/", "calls: o offense, d defense, t timeout, v view"),
                      ("", "scheme: man"),
                      ("", "pressure: normal pressure"), ("", "screens: drop"),
                      ("", "help: normal help"), ("", "transition: normal transition"),
                      ("", "double: none"), ("", "deny: none"), ("", "matchups: natural"),
                      ("", "pick up: at the arc"), ("", "foul: off"), ("", "timeouts: 0 left")]
    calls = [SetDefense(Team.HOME, Scheme.ZONE_2_3), SetPressure(Team.HOME, Pressure.PRESS),
             SetCoverage(Team.HOME, Coverage.SWITCH)]
    zoned = step(state, calls, random.Random(0)).state
    labels = [o.label for o in calls_options(zoned, DEFAULT_KEYMAP, Team.HOME)]
    assert labels[1:4] == ["scheme: 2-3 zone", "pressure: press shooters", "screens: switch"]
    labels = [o.label for o in calls_options(five_out_vs_man(Team.HOME), DEFAULT_KEYMAP, Team.HOME)]
    assert labels == ["calls: o offense, d defense, t timeout, v view", "alignment: five out",
                      "pace: pull", "glass: balance the floor", "handlers: 1, 2",
                      "inbounder: default", "timeouts: 0 left"]
    timed = start_game(five_out_vs_man(Team.HOME), TICK_HZ)
    assert calls_options(timed, DEFAULT_KEYMAP, Team.HOME)[-1].label == "timeouts: 7 left"
    assert command_label(CallTimeout(Team.HOME, advance=True)) == "timeout, advance to the 28"
    assert command_label(SetPressure(Team.HOME, Pressure.PACK)) == "pressure: pack the paint"
    assert command_label(SetDefense(Team.HOME, Scheme.ZONE_2_3)) == "defense: 2-3 zone"


def test_a_help_call_sets_the_help():
    state = five_out_vs_man(Team.AWAY)
    cmd = action_to_command(state, CallHelp(Help.LOAD), Team.HOME)
    assert step(state, [cmd], random.Random(0)).state.calls.help(Team.HOME) is Help.LOAD
    assert command_label(SetHelp(Team.HOME, Help.LOAD)) == "help: load up"


def test_play_panel_on_offense_marks_the_running_play():
    state = five_out_vs_man(Team.HOME)
    labels = [(o.key, o.label) for o in play_options(state, DEFAULT_KEYMAP, Team.HOME)]
    assert labels == [("p", "plays")]
    assert play_options(five_out_vs_man(Team.AWAY), DEFAULT_KEYMAP, Team.HOME) == []
    running = step(state, [CallPlay(Team.HOME, DEFAULT_PLAYBOOK["spain pick and roll"])],
                   random.Random(0)).state
    labels = [o.label for o in play_options(running, DEFAULT_KEYMAP, Team.HOME)]
    assert labels == ["plays (running: spain pick and roll)"]
    assert command_label(CallPlay(Team.HOME, DEFAULT_PLAYBOOK["high pick and roll"])) \
        == "play: high pick and roll"
    assert command_label(CallPlay(Team.HOME, DEFAULT_PLAYBOOK["spain pick and roll"],
                                  ("home-4", "home-3"))) \
        == "play: spain pick and roll (screens: 4, 3)"
    assert command_label(SetCoverage(Team.HOME, Coverage.HEDGE)) == "coverage: hedge"


def test_inbounding_lists_only_the_throw_ins():
    state = replace(five_out_vs_man(), ball=BallOut("home-4", "home-1", Point(-2.0, 34.0), 0))
    count, *options = on_ball_options(state, DEFAULT_KEYMAP, Team.HOME)
    assert (count.key, count.label) == ("", "count: 5.0 s left")
    assert [o.key for o in options] == ["1", "2", "3", "5"]
    assert options[0].label.startswith("inbound to 1: defender ")
    assert on_ball_options(state, DEFAULT_KEYMAP, Team.AWAY) == []


def test_the_drive_line_shows_a_mismatch():
    """A slow big switched onto the handler: the drive line's beat odds go up."""
    state = five_out_vs_man()
    big, guard = state.player("away-5"), state.player("away-1")
    state = replace(state, players=tuple(
        replace(big, position=guard.position) if p.id == "away-5" else
        replace(guard, position=big.position) if p.id == "away-1" else p
        for p in state.players))
    drive = on_ball_options(state, DEFAULT_KEYMAP, Team.HOME)[1].label
    assert drive.startswith("drive at 5: beat ")
    assert int(drive.split("beat ")[1].split("%")[0]) > 10


def test_the_drive_line_is_a_drive_near_the_rim_too():
    """Spec change 2027-01-01, fix/computer-levers: it read "post up at" inside 14 ft, with
    the duel's post beat, which no duel rolls: a drive from there is the hips' race like
    any other; a back-down is the posting holder's line."""
    state = five_out_vs_man()
    rim, holder = state.basket, state.player("home-1")
    state = replace(state, players=tuple(
        replace(p, position=Point(rim.x + 9.0, rim.y)) if p.id == holder.id else p
        for p in state.players))
    assert on_ball_options(state, DEFAULT_KEYMAP, Team.HOME)[1].label.startswith("drive at ")
