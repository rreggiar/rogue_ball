"""Attacking the rim with or without the ball.

Drive: the ball-handler's target becomes a spot at the rim; finishing is a separate
`Shoot` decision. Cut: an off-ball player runs to a spot beside the rim and, on arrival,
back to where he started. Both use the normal steering; defenders react through their
scheme (and, in man, through what they can see).
"""

import math
from dataclasses import replace

from rogue_ball.court import Point
from rogue_ball.sim.commands import Cut, Drive
from rogue_ball.sim.events import CommandRejected, CutStarted, DriveStarted, Event
from rogue_ball.sim.state import BallHeld, GameState

DRIVE_STOP = 3.0  # feet from the rim, on the side the driver comes from
CUT_STOP = 4.0  # feet from the rim, on the side the cutter comes from


def drive_target(start: Point, rim: Point, stop: float = DRIVE_STOP) -> Point:
    a = rim.angle_to(start)
    return Point(rim.x + stop * math.cos(a), rim.y + stop * math.sin(a))


def launch_drive(state: GameState, cmd: Drive) -> tuple[GameState, Event]:
    if not (isinstance(state.ball, BallHeld) and state.ball.holder == cmd.player):
        return state, CommandRejected(state.tick, repr(cmd), "driver does not hold the ball")
    driver = state.player(cmd.player)
    target = drive_target(driver.position, state.basket)
    players = tuple(replace(p, target=target) if p.id == driver.id else p for p in state.players)
    event = DriveStarted(state.tick, driver.id, round(target.x, 2), round(target.y, 2))
    return replace(state, players=players), event


def _reject_cut(state: GameState, cmd: Cut) -> str | None:
    if cmd.player not in {p.id for p in state.players}:
        return "unknown player"
    if state.player(cmd.player).team is not state.offense:
        return "cutter is not on offense"
    if isinstance(state.ball, BallHeld) and state.ball.holder == cmd.player:
        return "ball-handler cannot cut; drive instead"
    return None


def launch_cut(state: GameState, cmd: Cut) -> tuple[GameState, Event]:
    reason = _reject_cut(state, cmd)
    if reason is not None:
        return state, CommandRejected(state.tick, repr(cmd), reason)
    cutter = state.player(cmd.player)
    spot = drive_target(cutter.position, state.basket, CUT_STOP)
    players = tuple(replace(p, target=spot, route=(cutter.position,)) if p.id == cutter.id else p
                    for p in state.players)
    return replace(state, players=players), CutStarted(state.tick, cutter.id)
