"""Defensive positioning. Man-to-man only for now; schemes arrive with SetDefense."""

import math
from dataclasses import replace

from rogue_ball.court import Point
from rogue_ball.sim.state import GameState, ball_position

GUARD_DISTANCE = 3.0  # feet goal-side of the assignment
# Ball-you-man sag: beyond SAG_START feet from the ball, a defender slides toward the ball,
# reaching MAX_SAG (fraction of the way to the ball) at SAG_START + SAG_SPAN feet. Placeholder.
SAG_START = 12.0
SAG_SPAN = 40.0
MAX_SAG = 0.4


def goal_side(man: Point, rim: Point, distance: float) -> Point:
    a = man.angle_to(rim)
    return Point(man.x + distance * math.cos(a), man.y + distance * math.sin(a))


def man_target(man: Point, ball: Point, rim: Point) -> Point:
    """Goal-side of `man`, pulled toward the ball the farther `man` is from it."""
    base = goal_side(man, rim, GUARD_DISTANCE)
    sag = min(max((man.distance_to(ball) - SAG_START) / SAG_SPAN, 0.0), MAX_SAG)
    return Point(base.x + (ball.x - base.x) * sag, base.y + (ball.y - base.y) * sag)


def update_defense_targets(state: GameState) -> GameState:
    ball = ball_position(state)
    players = []
    for p in state.players:
        if p.assignment is not None:
            man = state.player(p.assignment).position
            p = replace(p, target=man_target(man, ball, state.basket))
        players.append(p)
    return replace(state, players=tuple(players))
