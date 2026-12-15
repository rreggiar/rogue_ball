"""Player locomotion: "arrive" steering under speed and acceleration limits."""

import math
from dataclasses import replace

from rogue_ball import court
from rogue_ball.court import Point
from rogue_ball.sim.state import GameState, Player

ARRIVE_EPS = 0.1  # feet: within this, and slow enough, a player is snapped onto the target


def _length(v: Point) -> float:
    return math.hypot(v.x, v.y)


def steer(p: Player, dt: float) -> tuple[Point, Point]:
    """Next (position, velocity): head for the target, slowing so as to stop on it."""
    dx, dy = p.target.x - p.position.x, p.target.y - p.position.y
    dist = math.hypot(dx, dy)
    max_dv = p.acceleration * dt
    if dist <= ARRIVE_EPS and _length(p.velocity) <= max_dv:
        return p.target, Point(0.0, 0.0)
    # fastest speed from which the player can still brake to a stop within `dist`
    speed = min(p.max_speed, math.sqrt(2 * p.acceleration * dist))
    desired = Point(dx / dist * speed, dy / dist * speed) if dist > 0 else Point(0.0, 0.0)
    dvx, dvy = desired.x - p.velocity.x, desired.y - p.velocity.y
    dv = math.hypot(dvx, dvy)
    if dv > max_dv:
        dvx, dvy = dvx / dv * max_dv, dvy / dv * max_dv
    vel = Point(p.velocity.x + dvx, p.velocity.y + dvy)
    pos = Point(min(max(p.position.x + vel.x * dt, 0.0), court.LENGTH),
                min(max(p.position.y + vel.y * dt, 0.0), court.WIDTH))
    return pos, vel


def update_movement(state: GameState, dt: float) -> GameState:
    """Move everyone one step; a player who has arrived takes the next waypoint of his route.
    A player held on a screen does not move."""
    players = []
    for p in state.players:
        if p.held_until > state.tick:
            players.append(replace(p, velocity=Point(0.0, 0.0)))
            continue
        pos, vel = steer(p, dt)
        p = replace(p, position=pos, velocity=vel)
        if p.route and pos == p.target:
            p = replace(p, target=p.route[0], route=p.route[1:])
        elif p.rolling and pos == p.target:
            p = replace(p, rolling=False)
        players.append(p)
    return replace(state, players=tuple(players))
