from rogue_ball.input import RunPlay
from rogue_ball.play_search import (
    PlaySearch,
    handler_slot,
    matches,
    press,
    search_panel,
)
from rogue_ball.sim.plays import load_playbook
from rogue_ball.sim.setup import five_out_vs_man
from rogue_ball.sim.state import Team

BOOK = load_playbook()


def typed(keys, handler=1, search=None):
    """Press each key in turn (single characters type themselves); return the last result."""
    search = search or PlaySearch()
    pressed = None
    for key in keys:
        pressed = press(search, key, key if len(key) == 1 else "", BOOK, handler)
        if pressed.search is None:
            return pressed
        search = pressed.search
    return pressed


def test_names_that_start_with_the_text_come_first():
    assert matches(BOOK, "") == ["high pick and roll", "spain pick and roll", "drag screen",
                                 "pick and pop", "horns"]
    assert matches(BOOK, "sp") == ["spain pick and roll"]
    assert matches(BOOK, "pick") == ["pick and pop", "high pick and roll", "spain pick and roll"]
    assert matches(BOOK, "HIGH") == ["high pick and roll"]
    assert matches(BOOK, "zzz") == []


def test_type_a_prefix_then_the_screener_number():
    pressed = typed(["h", "i", "g", "h", " ", "p", "i", "4"])
    assert pressed.search is None and pressed.call == RunPlay("high pick and roll", (4,))


def test_enter_takes_the_top_match_then_a_number_names_the_screener():
    pressed = typed(["s", "return"])
    assert pressed.search == PlaySearch("s", "spain pick and roll")
    assert typed(["5", "2"], search=pressed.search).call == \
        RunPlay("spain pick and roll", (5, 2))


def test_spain_asks_for_a_second_screener():
    pressed = typed(["s", "p", "5"])
    assert pressed.call is None and pressed.search.screeners == (5,)


def test_the_handler_and_a_repeat_cannot_screen():
    pressed = typed(["s", "3", "3", "1"], handler=1)  # 3 once, then 3 again, then the handler
    assert pressed.call is None and pressed.search.screeners == (3,)


def test_backspace_and_escape():
    assert typed(["h", "i", "backspace"]).search == PlaySearch("h")
    assert typed(["s", "4", "backspace"]).search == PlaySearch("s", "spain pick and roll")
    assert typed(["s", "return", "backspace"]).search == PlaySearch("s")
    assert typed(["h", "escape"]).search is None


def test_keys_that_type_nothing_are_ignored_and_no_match_calls_nothing():
    assert typed(["h", "f1", "left"]).search == PlaySearch("h")
    pressed = typed(["z", "z", "return", "4"])
    assert pressed.call is None and pressed.search == PlaySearch("zz")


def test_the_panel_lists_matches_then_asks_for_each_screener():
    title, rows = search_panel(PlaySearch("p"), BOOK, 1)
    assert title == "play: p_"
    assert [(r.key, r.label) for r in rows] == [
        ("enter", "pick and pop"), ("", "high pick and roll"), ("", "spain pick and roll"),
        ("esc", "cancel")]
    title, rows = search_panel(PlaySearch("s", "spain pick and roll", (5,)), BOOK, 1)
    assert title == "spain pick and roll: who sets screen 2 of 2?"
    assert rows[0].key == "2/3/4"


def test_handler_slot_is_the_users_holder_only():
    state = five_out_vs_man()
    assert handler_slot(state, Team.HOME) == 1
    assert handler_slot(state, Team.AWAY) is None


def test_before_any_letter_the_rows_are_numbered_and_a_number_takes_that_play():
    _, rows = search_panel(PlaySearch(), BOOK, 1)
    assert [(r.key, r.label) for r in rows[:5]] == [
        ("1", "high pick and roll"), ("2", "spain pick and roll"), ("3", "drag screen"),
        ("4", "pick and pop"), ("5", "horns")]
    taken = press(PlaySearch(), "2", "2", BOOK, 1)
    assert taken.call is None and taken.search.play == "spain pick and roll"
    assert press(PlaySearch(), "9", "9", BOOK, 1).search == PlaySearch()  # no row 9


def test_after_letters_a_number_still_names_the_screener():
    taken = press(PlaySearch("hi"), "5", "5", BOOK, 1)
    assert taken.call == RunPlay("high pick and roll", (5,))
