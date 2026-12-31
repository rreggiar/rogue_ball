"""The sim never runs a ball-handler himself; the computer carries its own up with Steer
(user, 2026-12-23: no auto-steering of the handler to his alignment spot; the computer
gets the same lever as the user)."""

import random

from rogue_ball.court import Point
from rogue_ball.fastcopy import replace
from rogue_ball.sim.carrying import ARRIVE, Carry
from rogue_ball.sim.commands import Drive, Steer
from rogue_ball.sim.passing import caught_run
from rogue_ball.sim.possession import change_possession, spot_for
from rogue_ball.sim.setup import five_out_vs_man
from rogue_ball.sim.state import Team
from rogue_ball.sim.step import step


def taken_back():
    """Away takes the ball under home's rim, its 1 holding it there."""
    return change_possession(five_out_vs_man(Team.HOME), Team.AWAY, "away-1")


def test_a_new_holder_stands_where_he_took_it():
    state = taken_back()
    one = state.player("away-1")
    assert one.target == one.position
    state = step(state, [], random.Random(0)).state
    assert state.player("away-1").position.distance_to(one.position) < 0.5


def test_the_computer_carries_its_handler_to_his_spot_and_lets_go_there():
    """He lets go when he would pull up on his spot, and comes to rest there. Spec change
    (refactor/physics-core, 2026-12-30): measured where he stops, not the tick he lets go;
    stepping round his mates instead of bumping them, he arrives at full speed and lets go
    a stride out, braking onto the spot (1.3 ft from it at rest, 1.9 on main)."""
    state, rng, carry, steers = taken_back(), random.Random(0), Carry(Team.AWAY), []
    for _ in range(20 * 20):
        steer = carry.command(state, [])
        steers += [] if steer is None else [steer]
        state = step(state, [] if steer is None else [steer], rng).state
        if steer is not None and (steer.dx, steer.dy) == (0.0, 0.0):
            break
    assert steers and all(isinstance(s, Steer) and s.player == "away-1" for s in steers)
    assert (steers[-1].dx, steers[-1].dy) == (0.0, 0.0)  # let go as he pulls up on his spot
    for _ in range(2 * 20):
        if state.player("away-1").velocity == Point(0.0, 0.0):
            break
        state = step(state, [], rng).state
    one = state.player("away-1")
    assert one.position.distance_to(spot_for(state, one)) <= ARRIVE + 1.0
    assert carry.command(state, []) is None  # brought up: his play takes over


def test_a_decision_for_the_handler_ends_the_carry():
    state, carry = taken_back(), Carry(Team.AWAY)
    assert carry.command(state, []) is not None
    assert carry.command(state, [Drive("away-1")]) is None
    assert carry.carrying is None


def test_no_carry_in_a_settled_half_court():
    state = five_out_vs_man(Team.HOME)  # home's 1 at the top, the half court set
    one = state.player("home-1")
    off = replace(one, position=Point(one.position.x + 8.0, one.position.y + 8.0))
    off = replace(off, target=off.position)
    state = replace(state, players=tuple(off if p.id == one.id else p for p in state.players))
    assert Carry(Team.HOME).command(state, []) is None


def test_a_catch_ends_a_run_unless_it_is_at_the_rim():
    state = five_out_vs_man(Team.HOME)  # home attacks the left rim
    rim, wing = state.basket, state.player("home-2")
    cutting = replace(wing, target=Point(rim.x + 2.0, rim.y))
    assert caught_run(state, cutting).target == cutting.target  # the cutter finishes it
    lifting = replace(wing, target=Point(wing.position.x + 6.0, wing.position.y))
    assert caught_run(state, lifting).target == wing.position  # a lift stops on the catch
