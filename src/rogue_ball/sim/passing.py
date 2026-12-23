"""Pass launch and arrival. A better passer (sim/profile.py) throws a crisper ball:
PASS_SPEED for an average one, so less time for a defender to read the lane."""

import math

from rogue_ball import court
from rogue_ball.fastcopy import replace
from rogue_ball.sim.commands import Pass
from rogue_ball.sim.events import CommandRejected, Event, PassCaught, PassStarted
from rogue_ball.sim.profile import tilt
from rogue_ball.sim.state import BallHeld, BallInFlight, GameState, Player

PASS_SPEED = 35.0  # feet per second, for an average passer
PASSING_K = 0.3  # 30 ft/s for the worst passer, 41 for the best
AT_THE_RIM = 2.0  # feet: a run that gains at least this on the rim is a run at it


def pass_speed(passer: Player) -> float:
    return PASS_SPEED * tilt(passer.profile.passing, PASSING_K)


def flight_ticks(distance: float, tick_hz: int, speed: float = PASS_SPEED) -> int:
    return max(1, math.ceil(distance / speed * tick_hz))


def _reject(state: GameState, cmd: Pass) -> str | None:
    ids = {p.id for p in state.players}
    if cmd.passer not in ids or cmd.receiver not in ids:
        return "unknown player"
    if not (isinstance(state.ball, BallHeld) and state.ball.holder == cmd.passer):
        return "passer does not hold the ball"
    if state.ball.shot_at is not None:
        return "passer is gathering to shoot"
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
    passer = state.player(cmd.passer)
    start = passer.position
    end = state.player(cmd.receiver).position
    distance = start.distance_to(end)
    arrival = state.tick + flight_ticks(distance, tick_hz, pass_speed(passer))
    ball = BallInFlight(cmd.passer, cmd.receiver, start, end, state.tick, arrival)
    event = PassStarted(state.tick, cmd.passer, cmd.receiver, round(distance, 2), arrival)
    return replace(state, ball=ball), event


def at_the_rim(state: GameState, p: Player) -> bool:
    """He is running at the rim he attacks, in the frontcourt: a cut, a roll, a curl."""
    rim = state.basket
    frontcourt = (p.position.x < court.HALF_LENGTH) == (rim.x < court.HALF_LENGTH)
    return frontcourt and p.target.distance_to(rim) < p.position.distance_to(rim) - AT_THE_RIM


def caught_run(state: GameState, p: Player) -> Player:
    """The catcher's run after the catch: a run at the rim goes on (a cutter finishes it
    instead of heading back out); any other ends where he catches it. With the ball, where
    he goes is his handler's call, the user's keys or the computer's (sim/carrying.py)
    (user, 2026-12-23: the handler should no longer run himself to his alignment spot)."""
    if at_the_rim(state, p):
        return replace(p, route=())
    return replace(p, target=p.position, route=())


def resolve_flight(state: GameState) -> tuple[GameState, list[Event]]:
    """Complete a pass whose arrival tick has been reached; the catcher's run is
    `caught_run`. His gather runs from the catch (sim/gather.py)."""
    ball = state.ball
    if isinstance(ball, BallInFlight) and state.tick >= ball.arrival_tick:
        caught = PassCaught(state.tick, ball.passer, ball.receiver)
        players = tuple(caught_run(state, p) if p.id == ball.receiver else p
                        for p in state.players)
        return replace(state, ball=BallHeld(ball.receiver, caught=state.tick), players=players), [caught]
    return state, []
