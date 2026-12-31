from rogue_ball.quit_confirm import ConfirmQuit, press


def test_enter_or_y_quits():
    for key in ("return", "y"):
        assert press(ConfirmQuit(), key).quit


def test_a_second_escape_keeps_playing():
    answer = press(ConfirmQuit(), "escape")
    assert answer.asking is None and not answer.quit


def test_any_other_key_keeps_asking():
    answer = press(ConfirmQuit(), "w")
    assert answer.asking == ConfirmQuit() and not answer.quit
