"""Pass launch and arrival."""

import math
from dataclasses import replace

from rogue_ball.sim.commands import Pass
from rogue_ball.sim.events import CommandRejected, Event, PassCaught, PassStarted
from rogue_ball.sim.state import BallHeld, BallInFlight, GameState

PASS_SPEED = 35.0  # feet per second; placeholder until passer ratings exist


def flight_ticks(distance: float, tick_hz: int) -> int:
    return max(1, math.ceil(distance / PASS_SPEED * tick_hz))


def _reject(state: GameState, cmd: Pass) -> str | None:
    ids = {p.id for p in state.players}
    if cmd.passer not in ids or cmd.receiver not in ids:
        return "unknown player"
    if not (isinstance(state.ball, BallHeld) and state.ball.holder == cmd.passer):
        return "passer does not hold the ball"
    if cmd.receiver == cmd.passer:
        return "cannot pass to self"
    if state.player(cmd.receiver).team is not state.player(cmd.passer).team:
        return "receiver is not a teammate"
    return None


def launch_pass(state: GameState, cmd: Pass, tick_hz: int) -> tuple[GameState, Event]:
    """Put the ball in flight at state.tick, or reject the command."""
    reason = _reject(state, cmd)
    if reason is not None:
        return state, CommandRejected(state.tick, repr(cmd), reason)
    start = state.player(cmd.passer).position
    end = state.player(cmd.receiver).position
    distance = start.distance_to(end)
    arrival = state.tick + flight_ticks(distance, tick_hz)
    ball = BallInFlight(cmd.passer, cmd.receiver, start, end, state.tick, arrival)
    event = PassStarted(state.tick, cmd.passer, cmd.receiver, round(distance, 2), arrival)
    return replace(state, ball=ball), event


def resolve_flight(state: GameState) -> tuple[GameState, list[Event]]:
    """Complete a pass whose arrival tick has been reached. The catch ends the receiver's
    route: he finishes the run he is on (a cutter to the rim) instead of heading back out."""
    ball = state.ball
    if isinstance(ball, BallInFlight) and state.tick >= ball.arrival_tick:
        caught = PassCaught(state.tick, ball.passer, ball.receiver)
        players = tuple(replace(p, route=()) if p.id == ball.receiver else p
                        for p in state.players)
        return replace(state, ball=BallHeld(ball.receiver), players=players), [caught]
    return state, []
