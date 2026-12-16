import random

from rogue_ball.defense_search import DefenseSearch, press, search_panel
from rogue_ball.input import (
    DEFAULT_KEYMAP,
    CallCoverage,
    CallDefense,
    CallDeny,
    CallDouble,
    CallHelp,
    SearchDefense,
    action_to_command,
)
from rogue_ball.sim.commands import SetDouble, SetHelp
from rogue_ball.sim.setup import five_out_vs_man
from rogue_ball.sim.state import Coverage, DefenseCalls, Help, Scheme, Team
from rogue_ball.sim.step import step

CALLS = DefenseCalls()


def keys(*pressed: str, calls: DefenseCalls = CALLS):
    """Press each key in turn from a fresh menu; the last result."""
    search, picked = DefenseSearch(), None
    for k in pressed:
        picked = press(search, k, k if len(k) == 1 else "", calls, Team.HOME)
        search = picked.search
    return picked


def test_colon_is_bound_to_the_defense_menu():
    assert DEFAULT_KEYMAP[":"] == SearchDefense()


def test_the_menu_lists_the_groups_and_numbers_go_down_a_level():
    title, rows = search_panel(DefenseSearch(), CALLS, Team.HOME)
    assert title == "defense: _"
    assert [(o.key, o.label) for o in rows][:6] == [
        ("1", "scheme"), ("2", "pressure"), ("3", "screens"), ("4", "break"), ("5", "help"),
        ("6", "double")]
    assert keys("3", "4").call == CallCoverage(Coverage.BLITZ)
    assert keys("1", "2").call == CallDefense(Scheme.ZONE_2_3)
    assert keys("3", "backspace").search == DefenseSearch()


def test_typing_searches_every_call_and_enter_takes_the_top():
    assert keys("b", "l", "i", "return").call == CallCoverage(Coverage.BLITZ)
    assert keys("l", "o", "a", "d", "return").call == CallHelp(Help.LOAD)
    picked = keys("z", "z", "z")
    assert search_panel(picked.search, CALLS, Team.HOME)[1][0].label == "no call matches"
    assert keys("b", "l", "escape").search is None


def test_double_asks_whom_and_no_double_clears_it():
    asking = keys("6", "1")
    assert asking.search.asking == "double a man" and asking.call is None
    assert search_panel(asking.search, CALLS, Team.HOME)[0] == "double whom?"
    assert keys("6", "1", "3").call == CallDouble(3)
    assert keys("d", "o", "u", "return", "5").call == CallDouble(5)
    assert keys("6", "1", "backspace").search == DefenseSearch(group="double")
    assert keys("6", "2").call == CallDouble(None)


def test_deny_asks_whom_and_no_deny_clears_it():
    asking = keys("7", "1")
    assert search_panel(asking.search, CALLS, Team.HOME)[0] == "deny whom?"
    assert keys("7", "1", "2").call == CallDeny(2)
    assert keys("d", "e", "n", "return", "4").call == CallDeny(4)
    assert keys("7", "2").call == CallDeny(None)
    calls = CALLS.set_deny(Team.HOME, 2)
    _, rows = search_panel(DefenseSearch(asking="deny a man"), calls, Team.HOME)
    assert "their 2 (current)" in [o.label for o in rows]


def test_the_current_calls_are_marked():
    calls = CALLS.set_double(Team.HOME, 4).set_coverage(Team.HOME, Coverage.HEDGE)
    _, rows = search_panel(DefenseSearch(group="screens"), calls, Team.HOME)
    assert "hedge screens (current)" in [o.label for o in rows]
    _, rows = search_panel(DefenseSearch(asking="double a man"), calls, Team.HOME)
    assert "their 4 (current)" in [o.label for o in rows]


def test_a_double_and_a_help_call_from_the_menu_become_standing_calls():
    state = five_out_vs_man()
    cmds = [action_to_command(state, CallDouble(2), Team.AWAY),
            action_to_command(state, CallHelp(Help.STAY_HOME), Team.AWAY)]
    assert cmds == [SetDouble(Team.AWAY, 2), SetHelp(Team.AWAY, Help.STAY_HOME)]
    after = step(state, cmds, random.Random(0)).state
    assert after.calls.double(Team.AWAY) == 2 and after.calls.help(Team.AWAY) is Help.STAY_HOME
