import random

from rogue_ball import court
from rogue_ball.sim.breaks import outlet_spot, wants_outlet
from rogue_ball.sim.commands import Pass
from rogue_ball.sim.possession import change_possession, in_frontcourt, spot_for
from rogue_ball.sim.setup import five_out_vs_man
from rogue_ball.sim.state import BallHeld, Team
from rogue_ball.sim.step import step


def run(state, ticks, commands=()):
    rng = random.Random(0)
    for i in range(ticks):
        state = step(state, list(commands) if i == 0 else [], rng).state
    return state


def defensive_board(rebounder: str):
    """Away takes the ball at home's end, as on a defensive rebound."""
    return change_possession(five_out_vs_man(Team.HOME), Team.AWAY, rebounder)


def test_the_outlet_spot_is_at_the_free_throw_line_extended_on_the_balls_side():
    state = defensive_board("away-3")
    near, far = outlet_spot(state, 10.0), outlet_spot(state, 40.0)
    assert near.x == far.x == court.FREE_THROW_LINE_FROM_BASELINE  # away comes from the left end
    assert near.y < 5.0 and far.y > court.WIDTH - 5.0


def test_after_a_defensive_board_the_1_releases_to_the_outlet_on_the_rebound_side():
    state = defensive_board("away-3")
    holder = state.player("away-3")
    assert not in_frontcourt(state, holder) and wants_outlet(state)
    state = run(state, 1)
    one = state.player("away-1")
    assert one.target == outlet_spot(state, state.player("away-3").position.y)


def test_the_1_heads_up_the_floor_once_he_catches_the_outlet():
    state = run(defensive_board("away-3"), 40)
    state = run(state, 40, [Pass("away-3", "away-1")])
    assert isinstance(state.ball, BallHeld) and state.ball.holder == "away-1"
    one = state.player("away-1")
    assert one.target == spot_for(state, one)


def test_no_outlet_run_when_the_1_rebounds_he_brings_it_up():
    state = run(defensive_board("away-1"), 1)
    assert not wants_outlet(state)
    one = state.player("away-1")
    assert one.target == spot_for(state, one)


def test_the_panel_offers_the_outlet_to_the_1():
    from rogue_ball.input import DEFAULT_KEYMAP
    from rogue_ball.options import on_ball_options

    state = run(defensive_board("away-3"), 1)
    labels = [o.label for o in on_ball_options(state, DEFAULT_KEYMAP, Team.AWAY)]
    assert any(label.startswith("outlet to 1: defender ") for label in labels)
    assert any(label.startswith("pass to 2: defender ") for label in labels)


def test_the_autopilot_throws_the_outlet_once_the_1_is_there():
    from rogue_ball.sim.autopilot import run_offense
    from rogue_ball.sim.events import PassStarted

    state, rng = defensive_board("away-3"), random.Random(1)
    passes = []
    for _ in range(80):
        result = step(state, run_offense(state, rng, Team.AWAY), rng)
        state = result.state
        passes += [e for e in result.events if isinstance(e, PassStarted)]
        if passes:
            break
    assert passes and passes[0].passer == "away-3" and passes[0].receiver == "away-1"
