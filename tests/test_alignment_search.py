import random

from rogue_ball.alignment_search import AlignmentSearch, press, search_panel
from rogue_ball.command_menu import OpenMenu, calls_menu
from rogue_ball.command_menu import press as menu_press
from rogue_ball.input import DEFAULT_KEYMAP, CallAlignment, SearchAlignments, action_to_command
from rogue_ball.options import calls_options, command_label
from rogue_ball.sim.alignments import ALIGNMENTS, DEFAULT_ALIGNMENT
from rogue_ball.sim.commands import SetAlignment
from rogue_ball.sim.setup import five_out_vs_man
from rogue_ball.sim.state import Team
from rogue_ball.sim.step import step

NAMES = list(ALIGNMENTS)


def typed(text: str) -> AlignmentSearch:
    search = AlignmentSearch()
    for ch in text:
        search = press(search, ch, ch, NAMES).search
    return search


def test_the_calls_menu_opens_the_alignment_search():
    state = five_out_vs_man()
    pressed = menu_press(OpenMenu("calls", ("o",)), calls_menu(state, Team.HOME), "a")
    assert pressed.menu is None and pressed.action == SearchAlignments()


def test_typing_narrows_and_enter_takes_the_top_match():
    search = typed("hor")
    picked = press(search, "return", "\r", NAMES)
    assert picked == press(search, "tab", "\t", NAMES)
    assert picked.search is None and picked.call == CallAlignment("horns")


def test_a_name_containing_the_text_matches_after_those_starting_with_it():
    title, rows = search_panel(typed("four"), NAMES, DEFAULT_ALIGNMENT)
    labels = [r.label for r in rows]
    assert labels[:3] == ["four out one in", "one four high", "one four low"]  # no twins
    assert title == "alignment: four_"


def test_backspace_escape_and_no_match():
    search = typed("one")
    assert press(search, "backspace", "", NAMES).search == AlignmentSearch("on")
    assert press(search, "escape", "", NAMES).search is None
    nothing = typed("zzz")
    assert press(nothing, "return", "\r", NAMES).call is None
    _, rows = search_panel(nothing, NAMES, DEFAULT_ALIGNMENT)
    assert rows[0].label == "no alignment matches"


def test_the_current_alignment_is_marked_in_the_panel_and_the_options():
    state = five_out_vs_man(Team.HOME)
    _, rows = search_panel(typed("five"), NAMES, DEFAULT_ALIGNMENT)
    assert rows[0].label == "five out (current)"
    labels = [o.label for o in calls_options(state, DEFAULT_KEYMAP, Team.HOME)]
    assert "alignment: five out" in labels


def test_a_picked_alignment_becomes_a_standing_call_on_offense_or_defense():
    state = five_out_vs_man(Team.HOME)
    for team in (Team.HOME, Team.AWAY):
        cmd = action_to_command(state, CallAlignment("horns"), team)
        assert cmd == SetAlignment(team, "horns")
        assert command_label(cmd) == "alignment: horns"
        state = step(state, [cmd], random.Random(0)).state
        assert state.alignment[team] == "horns"


def test_the_menu_lists_the_sets_numbered_and_a_number_takes_that_row():
    title, rows = search_panel(AlignmentSearch(), NAMES, DEFAULT_ALIGNMENT)
    assert title == "alignment: _"
    assert [(r.key, r.label) for r in rows[:2]] == [("1", "five out (current)"),
                                                    ("2", "four out one in")]
    assert not any(r.label.endswith(" left") for r in rows)
    assert press(AlignmentSearch(), "4", "4", NAMES).call == CallAlignment("double stack")
    assert press(typed("hor"), "1", "1", NAMES).call == CallAlignment("horns")
    assert press(AlignmentSearch(), "0", "0", NAMES).search == AlignmentSearch()  # no row 0


def test_a_set_with_a_left_twin_asks_for_the_side_next():
    side = press(typed("over"), "return", "\r", NAMES)
    assert side.call is None and side.search == AlignmentSearch(base="overload")
    title, rows = search_panel(side.search, NAMES, "overload left")
    assert title == "overload: which side?"
    assert [(r.key, r.label) for r in rows[:2]] == [("1", "right"), ("2", "left (current)")]
    for key in ("1", "r", "return"):
        assert press(side.search, key, key, NAMES).call == CallAlignment("overload")
    for key in ("2", "l"):
        assert press(side.search, key, key, NAMES).call == CallAlignment("overload left")
    assert press(side.search, "backspace", "", NAMES).search == AlignmentSearch()
    assert press(side.search, "escape", "", NAMES).search is None
