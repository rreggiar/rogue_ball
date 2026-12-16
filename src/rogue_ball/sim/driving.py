"""Attacking the rim with or without the ball.

Drive: the ball-handler's target becomes a spot at the rim; finishing is a separate
`Shoot` decision. Pull back: the opposite, PULL_BACK feet straight away from the rim (kept
in bounds and in the frontcourt), to make space; the on-ball duel can still strip him on
the way but neither holds nor beats him (sim/onball.py). Cut: an off-ball player runs to a spot beside the rim and, on arrival,
back to where he started. Both use the normal steering; defenders react through their
scheme (and, in man, through what they can see).
"""

import logging
import math
from dataclasses import replace

from rogue_ball import court
from rogue_ball.court import Point
from rogue_ball.sim.commands import Cut, Drive, PullBack
from rogue_ball.sim.events import (
    CommandRejected,
    CutStarted,
    DriveStarted,
    Event,
    PullBackStarted,
)
from rogue_ball.sim.spacing import cut_through, home_spot
from rogue_ball.sim.state import BallHeld, GameState

log = logging.getLogger(__name__)

DRIVE_STOP = 3.0  # feet from the rim, on the side the driver comes from
CUT_STOP = 4.0  # feet from the rim, on the side the cutter comes from
PULL_BACK = 8.0  # feet a pull back retreats
INSIDE_LINES = 1.0  # feet a pull back stops short of a sideline, baseline or half court


def drive_target(start: Point, rim: Point, stop: float = DRIVE_STOP) -> Point:
    a = rim.angle_to(start)
    return Point(rim.x + stop * math.cos(a), rim.y + stop * math.sin(a))


def launch_drive(state: GameState, cmd: Drive) -> tuple[GameState, Event]:
    if not (isinstance(state.ball, BallHeld) and state.ball.holder == cmd.player):
        return state, CommandRejected(state.tick, repr(cmd), "driver does not hold the ball")
    if state.ball.picked_up:
        return state, CommandRejected(state.tick, repr(cmd), "he has picked up his dribble")
    driver = state.player(cmd.player)
    target = drive_target(driver.position, state.basket)
    players = tuple(replace(p, target=target) if p.id == driver.id else p for p in state.players)
    event = DriveStarted(state.tick, driver.id, round(target.x, 2), round(target.y, 2))
    return replace(state, players=players), event


def pull_back_target(start: Point, rim: Point, feet: float = PULL_BACK) -> Point:
    """`feet` further from `rim` along the line from it through `start`, kept in bounds
    and on `rim`'s half of the floor."""
    a = rim.angle_to(start)
    x = start.x + feet * math.cos(a)
    y = start.y + feet * math.sin(a)
    if rim.x < court.HALF_LENGTH:
        x = min(max(x, INSIDE_LINES), court.HALF_LENGTH - INSIDE_LINES)
    else:
        x = min(max(x, court.HALF_LENGTH + INSIDE_LINES), court.LENGTH - INSIDE_LINES)
    return Point(x, min(max(y, INSIDE_LINES), court.WIDTH - INSIDE_LINES))


def launch_pull_back(state: GameState, cmd: PullBack) -> tuple[GameState, Event]:
    if not (isinstance(state.ball, BallHeld) and state.ball.holder == cmd.player):
        return state, CommandRejected(state.tick, repr(cmd), "only the ball-handler pulls back")
    if state.ball.picked_up:
        return state, CommandRejected(state.tick, repr(cmd), "he has picked up his dribble")
    handler = state.player(cmd.player)
    target = pull_back_target(handler.position, state.basket)
    players = tuple(replace(p, target=target, route=()) if p.id == handler.id else p
                    for p in state.players)
    event = PullBackStarted(state.tick, handler.id, round(target.x, 2), round(target.y, 2))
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
    left = home_spot(state, cutter.route[-1] if cutter.route else cutter.position)
    exit_to, moves = cut_through(state, cutter, left) if cmd.through else (left, {})
    spot = drive_target(cutter.position, state.basket, CUT_STOP)
    players = tuple(replace(p, target=spot, route=(exit_to,)) if p.id == cutter.id
                    else replace(p, target=moves[p.id]) if p.id in moves else p
                    for p in state.players)
    log.debug("%s cuts%s, out to (%.1f, %.1f); fill %s", cutter.id, " through" if cmd.through else "",
              exit_to.x, exit_to.y, moves)
    return replace(state, players=players), CutStarted(state.tick, cutter.id, cmd.through)
