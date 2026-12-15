"""Heading math and who-looks-where policy."""

import math
from dataclasses import replace

from rogue_ball.sim.state import BallHeld, GameState, Player, Scheme, ball_position
from rogue_ball.sim.vision import pistols_heading


def wrap_angle(a: float) -> float:
    """Map an angle to [-pi, pi)."""
    return (a + math.pi) % (2 * math.pi) - math.pi


def turn_toward(heading: float, target: float, max_delta: float) -> float:
    """Rotate `heading` toward `target` the short way round, by at most `max_delta`."""
    diff = wrap_angle(target - heading)
    if abs(diff) <= max_delta:
        return wrap_angle(target)
    return wrap_angle(heading + math.copysign(max_delta, diff))


def plays_man(state: GameState, player: Player) -> bool:
    return (player.assignment is not None and player.team is not state.offense
            and state.calls[player.team] is Scheme.MAN)


def target_heading(state: GameState, player: Player) -> float:
    """Ball-handler looks at the basket. A man defender on the ball faces his man; off the
    ball he keeps ball and man both in view ("pistols") if he can, else watches the ball.
    Everyone else watches the ball."""
    ball = ball_position(state)
    holder = state.ball.holder if isinstance(state.ball, BallHeld) else None
    if holder == player.id:
        return player.position.angle_to(state.basket)
    if plays_man(state, player):
        man = state.player(player.assignment).position
        if holder == player.assignment:
            return player.position.angle_to(man)
        pistols = pistols_heading(player.position, ball, man)
        if pistols is not None:
            return pistols
    return player.position.angle_to(ball)


def update_facing(state: GameState, dt: float) -> GameState:
    players = []
    for p in state.players:
        target = target_heading(state, p)
        heading = turn_toward(p.heading, target, p.turn_rate * dt)
        players.append(replace(p, heading=heading, target_heading=target))
    return replace(state, players=tuple(players))
