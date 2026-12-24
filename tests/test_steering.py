from dataclasses import replace

from rogue_ball.court import Point
from rogue_ball.render.iso import IsoProjection
from rogue_ball.sim.commands import Cut, Pass, Shoot, Steer
from rogue_ball.sim.setup import five_out_vs_man
from rogue_ball.sim.state import BallHeld, BallInFlight, BallOut, Team
from rogue_ball.steering import (
    STEER_KEYS,
    Control,
    queue_steer,
    steer_command,
    steer_direction,
)


def test_each_key_moves_the_player_that_way_on_screen():
    iso = IsoProjection.fit(1200, 800)
    want = {"h": (-1, 0), "j": (0, 1), "k": (0, -1), "l": (1, 0),
            "left": (-1, 0), "down": (0, 1), "up": (0, -1), "right": (1, 0)}
    for key, (dx, dy) in STEER_KEYS.items():
        x0, y0 = iso.to_screen(Point(40.0, 25.0))
        x1, y1 = iso.to_screen(Point(40.0 + dx, 25.0 + dy))
        sx, sy = x1 - x0, y1 - y0
        assert (round(sx / max(abs(sx), abs(sy))), round(sy / max(abs(sx), abs(sy)))) == want[key]


def test_opposite_keys_cancel_and_two_keys_go_diagonally():
    assert steer_direction({"h", "l"}) == (0.0, 0.0)
    assert steer_direction({"k", "l"}) == (0.0, 2.0)


def test_control_follows_the_ball_and_letting_go_stops_once():
    state = five_out_vs_man()
    holder = state.ball.holder
    go, control = steer_command(state, Team.HOME, {"l"}, Control())
    assert go == Steer(holder, 1.0, 1.0)
    stop, control = steer_command(state, Team.HOME, set(), control)
    assert stop == Steer(holder, 0.0, 0.0)
    assert steer_command(state, Team.HOME, set(), control) == (None, Control())
    assert steer_command(state, Team.AWAY, {"l"}, Control())[0] is None


def test_keys_held_through_a_pass_steer_nobody_till_let_go():
    """User log overnight_fix.jsonl, tick 264: the user still held the keys as the pass
    arrived and the receiver ran on toward the sideline. He waits for a fresh press."""
    state = five_out_vs_man()
    _, control = steer_command(state, Team.HOME, {"h"}, Control())
    at = state.player("home-1").position
    flying = replace(state, ball=BallInFlight("home-1", "home-2", at, at, 0, 10))
    sent, control = steer_command(flying, Team.HOME, {"h"}, control)
    assert sent is None and control.held_over
    caught = replace(state, ball=replace(state.ball, holder="home-2"))
    assert steer_command(caught, Team.HOME, {"h"}, control)[0] is None
    _, control = steer_command(caught, Team.HOME, set(), control)
    assert steer_command(caught, Team.HOME, {"h"}, control)[0] == Steer("home-2", -1.0, -1.0)


def test_a_picked_up_dribble_is_not_steered():
    """User log overnight_fix.jsonl: 64 steers refused, "he has picked up his dribble"."""
    state = five_out_vs_man()
    dead = replace(state, ball=replace(state.ball, picked_up=True))
    assert steer_command(dead, Team.HOME, {"l"}, Control())[0] is None


def test_a_pending_pass_or_shot_takes_no_steer_with_it():
    """The pass or shot gives the ball up first; a steer behind it would be refused."""
    go = Steer("home-1", 1.0, 1.0)
    for release in (Pass("home-1", "home-2"), Shoot("home-1")):
        assert queue_steer([go, release], None) == [release]
        assert queue_steer([release], go) == [release]


def test_a_tap_released_before_the_sim_steps_still_stops_him():
    go, stop = Steer("home-1", 1.0, 1.0), Steer("home-1", 0.0, 0.0)
    other = Cut("home-4")  # not a pass: a pending pass takes no steer with it
    pending = queue_steer(queue_steer([other], go), stop)
    assert pending == [other, stop]
    assert queue_steer(pending, None) == pending


def test_the_keys_steer_the_inbound_receiver_and_carry_on_through_the_catch():
    """User, 2026-12-23: steering on inbounds to the designated receiver."""
    state = five_out_vs_man()
    state = replace(state, ball=BallOut("home-4", "home-1", Point(-1.0, 20.0), state.tick))
    go, control = steer_command(state, Team.HOME, {"l"}, Control())
    assert go == Steer("home-1", 1.0, 1.0) and control == Control(steering="home-1")
    one = state.player("home-1")
    thrown = replace(state, ball=BallInFlight("home-4", "home-1", Point(-1.0, 20.0),
                                              one.position, state.tick, state.tick + 5))
    assert steer_command(thrown, Team.HOME, {"l"}, control) == (None, control)
    caught = replace(state, ball=BallHeld("home-1"))
    assert steer_command(caught, Team.HOME, {"l"}, control)[0] == Steer("home-1", 1.0, 1.0)


def test_keys_pressed_while_the_pass_is_in_the_air_steer_the_receiver_on_the_catch():
    """User, 2026-12-24: "I hit move/shoot/pass key etc but need to hit again". A press
    during the flight was taken as keys held over and waited to be let go."""
    state = five_out_vs_man()
    at = state.player("home-1").position
    flying = replace(state, ball=BallInFlight("home-1", "home-2", at, at, 0, 10))
    sent, control = steer_command(flying, Team.HOME, {"l"}, Control())
    assert sent is None and control == Control(steering="home-2")
    caught = replace(state, ball=replace(state.ball, holder="home-2"))
    assert steer_command(caught, Team.HOME, {"l"}, control)[0] == Steer("home-2", 1.0, 1.0)
