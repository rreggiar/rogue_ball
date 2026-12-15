"""Attacking the rim: the ball-handler's movement target becomes a spot at the rim.

The handler then moves with the normal steering; the on-ball defender follows through
the man-to-man targets. Finishing is a separate `Shoot` decision.
"""

import math
from dataclasses import replace

from rogue_ball.court import Point
from rogue_ball.sim.commands import Drive
from rogue_ball.sim.events import CommandRejected, DriveStarted, Event
from rogue_ball.sim.state import BallHeld, GameState

DRIVE_STOP = 3.0  # feet from the rim, on the side the driver comes from


def drive_target(start: Point, rim: Point) -> Point:
    a = rim.angle_to(start)
    return Point(rim.x + DRIVE_STOP * math.cos(a), rim.y + DRIVE_STOP * math.sin(a))


def launch_drive(state: GameState, cmd: Drive) -> tuple[GameState, Event]:
    if not (isinstance(state.ball, BallHeld) and state.ball.holder == cmd.player):
        return state, CommandRejected(state.tick, repr(cmd), "driver does not hold the ball")
    driver = state.player(cmd.player)
    target = drive_target(driver.position, state.basket)
    players = tuple(replace(p, target=target) if p.id == driver.id else p for p in state.players)
    event = DriveStarted(state.tick, driver.id, round(target.x, 2), round(target.y, 2))
    return replace(state, players=players), event
