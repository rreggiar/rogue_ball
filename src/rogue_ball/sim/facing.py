"""Heading math and who-looks-where policy."""

import math
from dataclasses import replace

from rogue_ball.sim.state import BallHeld, GameState, Player, ball_position


def wrap_angle(a: float) -> float:
    """Map an angle to [-pi, pi)."""
    return (a + math.pi) % (2 * math.pi) - math.pi


def turn_toward(heading: float, target: float, max_delta: float) -> float:
    """Rotate `heading` toward `target` the short way round, by at most `max_delta`."""
    diff = wrap_angle(target - heading)
    if abs(diff) <= max_delta:
        return wrap_angle(target)
    return wrap_angle(heading + math.copysign(max_delta, diff))


def target_heading(state: GameState, player: Player) -> float:
    """Ball-handler looks at the basket; everyone else watches the ball."""
    if isinstance(state.ball, BallHeld) and state.ball.holder == player.id:
        return player.position.angle_to(state.basket)
    return player.position.angle_to(ball_position(state))


def update_facing(state: GameState, dt: float) -> GameState:
    players = []
    for p in state.players:
        target = target_heading(state, p)
        heading = turn_toward(p.heading, target, p.turn_rate * dt)
        players.append(replace(p, heading=heading, target_heading=target))
    return replace(state, players=tuple(players))
