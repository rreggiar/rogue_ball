from rogue_ball.court import Point
from rogue_ball.fastcopy import replace
from rogue_ball.sim.leaving import exposure
from rogue_ball.sim.setup import five_out_vs_man
from rogue_ball.sim.state import BallDead, BallHeld


def test_a_man_one_pass_away_is_exposed_and_one_a_skip_away_is_not():
    """Home's 3 has the ball on the right wing: the right corner is one pass, the left
    corner a skip across the floor."""
    state = replace(five_out_vs_man(), ball=BallHeld("home-3"))
    assert exposure(state, state.player("home-5")) == 1.0
    assert exposure(state, state.player("home-1")) > exposure(state, state.player("home-2")) \
        > exposure(state, state.player("home-4"))
    assert exposure(state, state.player("home-4")) < 0.2


def test_nobody_is_exposed_at_a_dead_ball():
    rim = Point(5.25, 25.0)
    state = replace(five_out_vs_man(),
                    ball=BallDead(rim, rim, 0, 10, "away-1", "away-2", Point(5.25, -1.0)))
    assert exposure(state, state.player("home-5")) == 0.0
