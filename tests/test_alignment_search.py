import random

from rogue_ball.alignment_search import AlignmentSearch, press, search_panel
from rogue_ball.input import DEFAULT_KEYMAP, CallAlignment, SearchAlignments, action_to_command
from rogue_ball.options import alignment_options, command_label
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


def test_a_is_bound_to_the_alignment_search():
    assert DEFAULT_KEYMAP["a"] == SearchAlignments()


def test_typing_narrows_and_enter_takes_the_top_match():
    search = typed("hor")
    picked = press(search, "return", "\r", NAMES)
    assert picked == press(search, "tab", "\t", NAMES)
    assert picked.search is None and picked.call == CallAlignment("horns")


def test_a_name_containing_the_text_matches_after_those_starting_with_it():
    title, rows = search_panel(typed("four"), NAMES, DEFAULT_ALIGNMENT)
    labels = [r.label for r in rows]
    assert labels[:3] == ["four out one in", "four out one in left", "one four high"]
    assert title == "alignment: four_"


def test_number_keys_backspace_escape_and_no_match():
    search = typed("one")
    assert press(search, "1", "1", NAMES).search == search  # numbers do nothing here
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
    assert alignment_options(state, DEFAULT_KEYMAP, Team.HOME)[0].label == "alignment (five out)"
    assert alignment_options(state, DEFAULT_KEYMAP, Team.AWAY)  # on defense too


def test_a_picked_alignment_becomes_a_standing_call_on_offense_or_defense():
    state = five_out_vs_man(Team.HOME)
    for team in (Team.HOME, Team.AWAY):
        cmd = action_to_command(state, CallAlignment("horns"), team)
        assert cmd == SetAlignment(team, "horns")
        assert command_label(cmd) == "alignment: horns"
        state = step(state, [cmd], random.Random(0)).state
        assert state.alignment[team] == "horns"
