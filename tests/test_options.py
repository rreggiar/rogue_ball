import random
from dataclasses import replace

from rogue_ball.input import DEFAULT_KEYMAP, PassTo
from rogue_ball.options import on_ball_options
from rogue_ball.sim.commands import Pass
from rogue_ball.sim.setup import five_out_vs_man
from rogue_ball.sim.state import BallHeld, Team
from rogue_ball.sim.step import step


def test_start_of_possession_lists_shoot_drive_and_four_passes():
    options = on_ball_options(five_out_vs_man(), DEFAULT_KEYMAP, Team.HOME)
    assert [o.key for o in options] == ["s", "d", "2", "3", "4", "5"]
    assert options[0].label.startswith("shoot: three ")
    assert options[0].label.endswith("%")
    assert options[2].label.startswith("pass to 2: defender ")


def test_rebinding_changes_the_panel():
    keymap = {k: a for k, a in DEFAULT_KEYMAP.items() if a != PassTo(4)} | {"q": PassTo(4)}
    keys = [o.key for o in on_ball_options(five_out_vs_man(), keymap, Team.HOME)]
    assert "q" in keys and "4" not in keys


def test_no_options_without_our_ball():
    state = five_out_vs_man()
    assert on_ball_options(replace(state, ball=BallHeld("away-1")), DEFAULT_KEYMAP, Team.HOME) == []
    in_flight = step(state, [Pass("home-1", "home-2")], random.Random(0)).state
    assert on_ball_options(in_flight, DEFAULT_KEYMAP, Team.HOME) == []
