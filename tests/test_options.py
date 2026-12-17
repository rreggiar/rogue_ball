import random
from dataclasses import replace

from rogue_ball.court import Point
from rogue_ball.input import (
    DEFAULT_KEYMAP,
    DEFAULT_PLAYBOOK,
    CycleHelp,
    PassTo,
    TogglePause,
    action_to_command,
)
from rogue_ball.options import (
    command_label,
    defense_options,
    hint_line,
    inbounder_options,
    on_ball_options,
    play_options,
)
from rogue_ball.sim.commands import (
    CallPlay,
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
from rogue_ball.sim.setup import five_out_vs_man
from rogue_ball.sim.state import BallHeld, BallOut, Coverage, Help, Pressure, Scheme, Team
from rogue_ball.sim.step import step


def test_start_of_possession_lists_shoot_drive_and_four_passes():
    options = on_ball_options(five_out_vs_man(), DEFAULT_KEYMAP, Team.HOME)
    assert [o.key for o in options] == ["s", "k", "j", "2", "3", "4", "5", "w/e/r/t"]
    assert options[0].label.startswith("shoot: three ")
    assert options[0].label.endswith("%")
    assert options[1].label == "drive at 1: beat 10%, strip 0.4%"
    assert options[2].label == "pull back"
    assert options[3].label.startswith("pass to 2: defender ")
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
    assert hint_line(DEFAULT_KEYMAP) == "SPACE pause   ` callouts   = box score   ESCAPE quit"
    keymap = {k: a for k, a in DEFAULT_KEYMAP.items() if a != TogglePause()} | {"p": TogglePause()}
    assert hint_line(keymap) == "P pause   ` callouts   = box score   ESCAPE quit"


def test_command_labels():
    assert command_label(Pass("home-1", "home-3")) == "pass to 3"
    assert command_label(Shoot("home-1")) == "shoot"
    assert command_label(Drive("home-1")) == "drive"
    assert command_label(PullBack("home-1")) == "pull back"
    assert command_label(Cut("home-3")) == "cut 3"


def test_defense_panel_only_on_defense_and_marks_the_call():
    assert defense_options(five_out_vs_man(Team.HOME), DEFAULT_KEYMAP, Team.HOME) == []
    state = five_out_vs_man(Team.AWAY)
    labels = [(o.key, o.label) for o in defense_options(state, DEFAULT_KEYMAP, Team.HOME)]
    assert labels == [("m", "man (current)"), ("z", "2-3 zone"), ("l", "pack the paint"),
                      ("n", "normal pressure (current)"), ("p", "press shooters"),
                      ("b", "drop screens (current)"), ("h", "hedge screens"),
                      ("x", "switch screens"), ("d", "blitz screens"),
                      ("u", "break: normal transition (current)"),
                      ("y", "break: get back"), ("o", "break: full-court press"),
                      (".", "help: normal help (cycle)"), (":", "defense menu (double: none, deny: none)")]
    calls = [SetDefense(Team.HOME, Scheme.ZONE_2_3), SetPressure(Team.HOME, Pressure.PRESS),
             SetCoverage(Team.HOME, Coverage.SWITCH)]
    zoned = step(state, calls, random.Random(0)).state
    labels = [o.label for o in defense_options(zoned, DEFAULT_KEYMAP, Team.HOME)]
    assert labels == ["man", "2-3 zone (current)", "pack the paint", "normal pressure",
                      "press shooters (current)", "drop screens", "hedge screens",
                      "switch screens (current)", "blitz screens",
                      "break: normal transition (current)",
                      "break: get back", "break: full-court press", "help: normal help (cycle)",
                      "defense menu (double: none, deny: none)"]
    assert command_label(SetPressure(Team.HOME, Pressure.PACK)) == "pressure: pack the paint"
    assert command_label(SetDefense(Team.HOME, Scheme.ZONE_2_3)) == "defense: 2-3 zone"


def test_the_help_key_cycles_the_help_call():
    state = five_out_vs_man(Team.AWAY)
    seen = []
    for _ in range(3):
        cmd = action_to_command(state, CycleHelp(), Team.HOME)
        state = step(state, [cmd], random.Random(0)).state
        seen.append(state.calls.help(Team.HOME))
    assert seen == [Help.LOAD, Help.STAY_HOME, Help.NORMAL]
    assert command_label(SetHelp(Team.HOME, Help.LOAD)) == "help: load up"


def test_play_panel_on_offense_marks_the_running_play():
    state = five_out_vs_man(Team.HOME)
    labels = [(o.key, o.label) for o in play_options(state, DEFAULT_KEYMAP, Team.HOME)]
    assert labels == [("/", "call a play")]
    assert play_options(five_out_vs_man(Team.AWAY), DEFAULT_KEYMAP, Team.HOME) == []
    running = step(state, [CallPlay(Team.HOME, DEFAULT_PLAYBOOK["spain pick and roll"])],
                   random.Random(0)).state
    labels = [o.label for o in play_options(running, DEFAULT_KEYMAP, Team.HOME)]
    assert labels == ["call a play (running: spain pick and roll)"]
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


def test_the_drive_line_is_a_post_up_near_the_rim():
    state = five_out_vs_man()
    rim, holder = state.basket, state.player("home-1")
    state = replace(state, players=tuple(
        replace(p, position=Point(rim.x + 9.0, rim.y)) if p.id == holder.id else p
        for p in state.players))
    assert on_ball_options(state, DEFAULT_KEYMAP, Team.HOME)[1].label.startswith("post up at ")


def test_inbounder_option_names_the_current_choice():
    state = five_out_vs_man()
    assert [o.label for o in inbounder_options(state, DEFAULT_KEYMAP, Team.HOME)] \
        == ["inbounder: default (cycle)"]
    state = replace(state, inbound=state.inbound.set(Team.HOME, 4))
    assert [(o.key, o.label) for o in inbounder_options(state, DEFAULT_KEYMAP, Team.HOME)] \
        == [("i", "inbounder: 4 (cycle)")]
