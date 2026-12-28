from dataclasses import replace

import pytest

from rogue_ball.command_menu import (
    Menu,
    OpenMenu,
    calls_menu,
    handler_slot,
    panel,
    plays_menu,
    press,
)
from rogue_ball.court import Point
from rogue_ball.input import (
    DEFAULT_KEYMAP,
    DEFAULT_PLAYBOOK,
    AttackRim,
    CallBreakDefense,
    CallCoverage,
    CallDefense,
    CallDeny,
    CallFoul,
    CallDouble,
    CallGlass,
    CallHandlers,
    CallHelp,
    CallInbounder,
    CallMatchup,
    CallPickup,
    CallPressure,
    OpenCalls,
    OpenPlays,
    PostUpMate,
    PullOut,
    RunPlay,
    SearchAlignments,
    TakeTimeout,
    ToggleBoxScore,
    ToggleCallouts,
    TogglePace,
    ToggleRatings,
    action_to_command,
)
from rogue_ball.sim.commands import SetHandlers, SetInbounder
from rogue_ball.sim.periods import start_game
from rogue_ball.sim.setup import five_out_vs_man
from rogue_ball.sim.state import (
    BallHeld,
    BreakDefense,
    Coverage,
    Glass,
    Help,
    Pickup,
    Pressure,
    Scheme,
    Team,
)
from rogue_ball.sim.step import TICK_HZ
from rogue_ball.steering import STEER_KEYS

SLOTS = range(1, 6)


def keys(menu: OpenMenu, root: Menu, typed: str):
    """Press each character of `typed` in turn; return the last result."""
    pressed = None
    for key in typed:
        pressed = press(menu, root, key)
        if pressed.menu is None:
            return pressed
        menu = pressed.menu
    return pressed


def leaves(menu: Menu) -> list:
    """Every call the tree can make."""
    found = []
    for entry in menu.entries:
        found += leaves(entry.then) if isinstance(entry.then, Menu) else [entry.then]
    return found


def levels(menu: Menu) -> list[Menu]:
    found = [menu]
    for entry in menu.entries:
        if isinstance(entry.then, Menu):
            found += levels(entry.then)
    return found


def test_the_keymap_opens_the_menus_and_leaves_the_steering_keys_free():
    """Spec change (user, 2026-12-22: "going all in on steering"): h/j/k/l and the arrows
    always steer, so k and j no longer drive and pull back; d and a do."""
    assert DEFAULT_KEYMAP["/"] == OpenCalls()
    assert DEFAULT_KEYMAP["p"] == OpenPlays()
    assert DEFAULT_KEYMAP["d"] == AttackRim() and DEFAULT_KEYMAP["a"] == PullOut()
    for key in STEER_KEYS:
        assert key not in DEFAULT_KEYMAP


def test_every_standing_call_is_in_the_calls_menu():
    found = set(leaves(calls_menu(five_out_vs_man(), Team.HOME)))
    wanted = ({CallDefense(s) for s in Scheme} | {CallPressure(p) for p in Pressure}
              | {CallCoverage(c) for c in Coverage} | {CallBreakDefense(b) for b in BreakDefense}
              | {CallHelp(h) for h in Help} | {CallGlass(g) for g in Glass}
              | {CallDouble(s) for s in (None, *SLOTS)} | {CallDeny(s) for s in (None, *SLOTS)}
              | {CallInbounder(s) for s in (None, *SLOTS)}
              | {CallMatchup(d, m) for d in SLOTS for m in (None, *SLOTS)}
              | {CallPickup(m, p) for m in SLOTS for p in Pickup}
              | {CallFoul(True, s) for s in (None, *SLOTS)} | {CallFoul(False)}
              | {CallHandlers(a, b) for a in SLOTS for b in SLOTS if a != b}
              | {TogglePace(), SearchAlignments(), ToggleRatings(), ToggleCallouts(),
                 ToggleBoxScore(), TakeTimeout()})
    assert wanted <= found


def test_keys_are_unique_at_every_level():
    state = five_out_vs_man()
    for root in (calls_menu(state, Team.HOME), plays_menu(state, Team.HOME, DEFAULT_PLAYBOOK)):
        for level in levels(root):
            ks = [e.key for e in level.entries]
            assert len(ks) == len(set(ks)), level.title


@pytest.mark.parametrize("typed, call", [
    ("dsz", CallDefense(Scheme.ZONE_2_3)),
    ("dpp", CallPressure(Pressure.PACK)),
    ("dch", CallCoverage(Coverage.HEDGE)),
    ("dcb", CallCoverage(Coverage.BLITZ)),
    ("dhl", CallHelp(Help.LOAD)),
    ("dtg", CallBreakDefense(BreakDefense.GET_BACK)),
    ("dd3", CallDouble(3)),
    ("dnn", CallDeny(None)),
    ("dm25", CallMatchup(2, 5)),
    ("dm4n", CallMatchup(4, None)),
    ("du2h", CallPickup(2, Pickup.HIGH)),
    ("du5f", CallPickup(5, Pickup.HALF)),
    ("df3", CallFoul(True, 3)),
    ("dfa", CallFoul(True)),
    ("dfo", CallFoul(False)),
    ("ogc", CallGlass(Glass.CRASH)),
    ("op", TogglePace()),
    ("oh31", CallHandlers(3, 1)),
    ("oid", CallInbounder(None)),
    ("vb", ToggleBoxScore()),
    ("t", TakeTimeout()),
])
def test_a_key_path_makes_the_call_and_closes(typed, call):
    pressed = keys(OpenMenu("calls"), calls_menu(five_out_vs_man(), Team.HOME), typed)
    assert pressed.menu is None and pressed.action == call


def test_backspace_and_escape_back_out_a_level_then_close():
    root = calls_menu(five_out_vs_man(), Team.HOME)
    deep = OpenMenu("calls", ("d", "c"))
    assert press(deep, root, "backspace") == press(deep, root, "escape")
    assert press(deep, root, "escape").menu == OpenMenu("calls", ("d",))
    assert press(OpenMenu("calls"), root, "escape").menu is None


def test_an_unknown_key_changes_nothing():
    root = calls_menu(five_out_vs_man(), Team.HOME)
    assert press(OpenMenu("calls", ("d",)), root, "z").menu == OpenMenu("calls", ("d",))


def test_the_secondary_handler_cannot_be_the_primary():
    root = calls_menu(five_out_vs_man(), Team.HOME)
    assert press(OpenMenu("calls", ("o", "h", "3")), root, "3").menu == \
        OpenMenu("calls", ("o", "h", "3"))


def test_the_panel_lists_this_level_and_marks_the_current_call():
    """Spec change (timeouts): the top level lists the timeout, with how many are left
    (none without a game clock)."""
    root = calls_menu(five_out_vs_man(), Team.HOME)
    title, rows = panel(OpenMenu("calls"), root)
    assert title == "calls"
    assert [(r.key, r.label) for r in rows] == [("o", "offense"), ("d", "defense"),
                                                ("t", "timeout (0 left; not now)"),
                                                ("v", "view"), ("esc", "close")]
    title, rows = panel(OpenMenu("calls", ("d", "s")), root)
    assert title == "calls > defense > scheme"
    assert [(r.key, r.label) for r in rows] == [("m", "man (current)"), ("z", "2-3 zone"),
                                                ("esc", "back")]
    _, rows = panel(OpenMenu("calls", ("d",)), root)
    assert rows[2].label == "screens (drop)"


def test_plays_are_grouped_and_an_empty_category_says_so():
    state = five_out_vs_man()
    root = plays_menu(state, Team.HOME, DEFAULT_PLAYBOOK)
    assert [(e.key, e.label) for e in root.entries] == [("p", "pnr"), ("o", "off ball"),
                                                        ("i", "iso"), ("b", "post")]
    _, rows = panel(OpenMenu("plays", ("p",)), root)
    pnr = [p.name for p in DEFAULT_PLAYBOOK.values() if p.category == "pnr"]
    assert [r.label for r in rows] == pnr + ["back"]
    _, rows = panel(OpenMenu("plays", ("b",)), root)
    assert [r.label for r in rows] == ["post entry", "post a man up", "back"]
    _, rows = panel(OpenMenu("plays", ("o",)), root)
    assert [r.label for r in rows] == ["pin down", "floppy", "stagger", "back"]
    _, rows = panel(OpenMenu("plays", ("i",)), root)
    assert [r.label for r in rows] == ["wing iso", "top iso", "elbow iso", "back"]
    calls = leaves(root)
    assert {c.name for c in calls if isinstance(c, RunPlay)} == set(DEFAULT_PLAYBOOK)
    assert {c.slot for c in calls if isinstance(c, PostUpMate)} == {2, 3, 4, 5}  # not the handler


def test_an_iso_is_called_with_no_screener_to_pick():
    root = plays_menu(five_out_vs_man(), Team.HOME, DEFAULT_PLAYBOOK)
    assert keys(OpenMenu("plays"), root, "i1").action == RunPlay("wing iso", ())


def test_a_play_then_its_screeners_calls_it_and_the_handler_cannot_screen():
    state = five_out_vs_man()
    root = plays_menu(state, Team.HOME, DEFAULT_PLAYBOOK)
    pressed = keys(OpenMenu("plays"), root, "p14")
    assert pressed.menu is None and pressed.action == RunPlay("high pick and roll", (4,))
    assert press(OpenMenu("plays", ("p", "1")), root, "1").menu == \
        OpenMenu("plays", ("p", "1"))  # the handler
    pressed = keys(OpenMenu("plays"), root, "p243")
    assert pressed.action == RunPlay("spain pick and roll", (4, 3))
    assert press(OpenMenu("plays", ("p", "2", "4")), root, "4").action is None  # no repeat
    title, rows = panel(OpenMenu("plays", ("p", "2", "4")), root)
    assert title == "plays > pnr > spain pick and roll > 4 screens"
    assert [(r.key, r.label) for r in rows] == [("2", "sets screen 2 of 2"),
                                                ("3", "sets screen 2 of 2"),
                                                ("5", "sets screen 2 of 2"), ("esc", "back")]


def test_the_running_play_is_marked():
    state = five_out_vs_man()
    called = action_to_command(state, RunPlay("horns", (5,)), Team.HOME)
    from rogue_ball.sim.playrunner import RunningPlay
    state = replace(state, play=RunningPlay(called.play, 0, state.tick, ()))
    _, rows = panel(OpenMenu("plays", ("p",)), plays_menu(state, Team.HOME, DEFAULT_PLAYBOOK))
    assert "horns (current)" in [r.label for r in rows]


def test_menu_calls_become_the_user_s_commands():
    state = five_out_vs_man()
    assert action_to_command(state, CallHandlers(3, 1), Team.HOME) == SetHandlers(Team.HOME, 3, 1)
    assert action_to_command(state, CallInbounder(4), Team.HOME) == SetInbounder(Team.HOME, 4)
    assert action_to_command(state, CallInbounder(None), Team.HOME) == \
        SetInbounder(Team.HOME, None)


def test_handler_slot_is_the_user_s_holder_only():
    state = five_out_vs_man()
    assert handler_slot(state, Team.HOME) == 1
    assert handler_slot(replace(state, ball=BallHeld("away-2")), Team.HOME) is None


def test_late_from_the_backcourt_the_timeout_offers_the_advance():
    """Rule 5-VI.7 (sim/timeouts.py): a timeout late in the game with the ball in the
    backcourt may move the throw-in up to the 28-ft hash."""
    state = start_game(five_out_vs_man(), TICK_HZ)
    state = replace(state, game=replace(state.game, period=4, left=30 * TICK_HZ))
    holder = state.ball.holder
    state = replace(state, frontcourt=None, players=tuple(
        replace(p, position=Point(70.0, 10.0)) if p.id == holder else p for p in state.players))
    root = calls_menu(state, Team.HOME)
    assert keys(OpenMenu("calls"), root, "ta").action == TakeTimeout(advance=True)
    assert keys(OpenMenu("calls"), root, "th").action == TakeTimeout()
