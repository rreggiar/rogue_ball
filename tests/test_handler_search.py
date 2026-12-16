from rogue_ball.handler_search import HandlerSearch, press, search_panel
from rogue_ball.input import DEFAULT_KEYMAP, CallHandlers, PickHandlers, action_to_command
from rogue_ball.options import handler_options
from rogue_ball.sim.commands import SetHandlers
from rogue_ball.sim.setup import five_out_vs_man
from rogue_ball.sim.state import Team

CURRENT = (1, 2)


def test_comma_opens_the_handlers_menu():
    assert DEFAULT_KEYMAP[","] == PickHandlers()


def test_two_numbers_call_the_primary_then_the_secondary():
    picked = press(HandlerSearch(), "3", CURRENT)
    assert picked.search == HandlerSearch(3) and picked.call is None
    picked = press(picked.search, "1", CURRENT)
    assert picked.search is None and picked.call == CallHandlers(3, 1)


def test_the_secondary_cannot_be_the_primary_and_slots_stop_at_5():
    assert press(HandlerSearch(3), "3", CURRENT).search == HandlerSearch(3)
    assert press(HandlerSearch(), "6", CURRENT).search == HandlerSearch()


def test_enter_keeps_the_current_call_at_each_level():
    picked = press(HandlerSearch(), "return", CURRENT)
    assert picked.search == HandlerSearch(1)
    assert press(HandlerSearch(1), "return", CURRENT).call == CallHandlers(1, 2)
    # making the old secondary the primary: enter keeps the old primary as secondary
    assert press(HandlerSearch(2), "return", CURRENT).call == CallHandlers(2, 1)


def test_backspace_goes_back_and_escape_closes():
    assert press(HandlerSearch(3), "backspace", CURRENT).search == HandlerSearch()
    assert press(HandlerSearch(3), "escape", CURRENT) == press(HandlerSearch(), "escape", CURRENT)
    assert press(HandlerSearch(), "escape", CURRENT).search is None


def test_the_panel_marks_the_current_call_and_leaves_out_the_primary():
    title, rows = search_panel(HandlerSearch(), CURRENT)
    assert title == "primary handler?" and rows[0].label == "1 (current)"
    title, rows = search_panel(HandlerSearch(3), CURRENT)
    labels = [r.label for r in rows]
    assert "3" not in labels and "2 (current)" in labels


def test_the_call_becomes_the_user_s_command_and_the_options_name_it():
    state = five_out_vs_man()
    assert action_to_command(state, CallHandlers(3, 1), Team.HOME) == SetHandlers(Team.HOME, 3, 1)
    (option,) = handler_options(state, DEFAULT_KEYMAP, Team.HOME)
    assert (option.key, option.label) == (",", "handlers: 1, 2 (menu)")
