"""Rebounds on the floor: a miss caroms to a landing spot and players race to it.

On a miss the ball comes off the rim toward a landing spot (BallLoose). Longer shots
carom longer, and most go long: on through the rim, away from the shooter. Players near
the spot crash it, and each team's nearest player always goes for it. Once the ball is
down, the closest player within GRAB_RANGE gets it, a long reach counting as being
closer. Nobody boxes out by rule: bodies (contact) do it, so a defender between his man
and the ball keeps him off it.

An offensive rebound keeps the possession and the rest of the offense spreads out again;
a defensive rebound changes possession where the rebounder stands.
"""

import math
import random
from dataclasses import replace

from rogue_ball import court
from rogue_ball.court import Point
from rogue_ball.sim.events import Event, PossessionStarted, Rebound
from rogue_ball.sim.possession import change_possession, spot_for
from rogue_ball.sim.state import BallHeld, BallLoose, BallShot, Body, GameState, Player

CAROM_BASE = (3.0, 7.0)  # feet from the rim, before shot length adds to it
CAROM_PER_FOOT = 0.25  # extra carom per foot of shot distance
CAROM_SPREAD = 1.0  # radians: sd of the carom's direction around the long side
CAROM_HANG = 0.4  # seconds off the rim before it comes down, on top of distance / speed
CAROM_SPEED = 20.0  # feet per second
CRASH_RANGE = 15.0  # feet from the landing spot: players this close crash it
GRAB_RANGE = 2.5  # feet: an average-reach player this close to the ball gets it
REACH_GAIN = 1.0  # feet of grab distance per foot of reach over average
AVERAGE_REACH = Body().reach
EDGE = 1.0  # feet: a carom stays this far inside the lines


def carom(state: GameState, shot: BallShot, rng: random.Random, tick_hz: int) -> BallLoose:
    """Where a miss comes down, and when."""
    rim = shot.end
    length = rng.uniform(*CAROM_BASE) + CAROM_PER_FOOT * shot.start.distance_to(rim)
    long_side = math.atan2(rim.y - shot.start.y, rim.x - shot.start.x)
    angle = long_side + rng.gauss(0.0, CAROM_SPREAD)
    end = Point(min(max(rim.x + length * math.cos(angle), EDGE), court.LENGTH - EDGE),
                min(max(rim.y + length * math.sin(angle), EDGE), court.WIDTH - EDGE))
    hang = CAROM_HANG + rim.distance_to(end) / CAROM_SPEED
    return BallLoose(rim, end, state.tick, state.tick + max(1, round(hang * tick_hz)))


def grab_distance(p: Player, spot: Point) -> float:
    """How far `p` is from the ball, less what his reach gives him."""
    return p.position.distance_to(spot) - REACH_GAIN * (p.body.reach - AVERAGE_REACH)


def crashers(state: GameState, spot: Point) -> set[str]:
    """Who goes for the ball: everyone near it, and each team's nearest player."""
    near = {p.id for p in state.players if p.position.distance_to(spot) <= CRASH_RANGE}
    for team in (state.offense, state.offense.opponent):
        near.add(min(state.team(team), key=lambda p: p.position.distance_to(spot)).id)
    return near


def crash_boards(state: GameState) -> GameState:
    """Send the crashers to the landing spot (after the scheme has set targets)."""
    ball = state.ball
    if not isinstance(ball, BallLoose):
        return state
    going = crashers(state, ball.end)
    players = tuple(replace(p, target=ball.end, route=()) if p.id in going else p
                    for p in state.players)
    return replace(state, players=players)


def resolve_rebound(state: GameState) -> tuple[GameState, list[Event]]:
    """Once the ball is down, the closest player within GRAB_RANGE gets it."""
    ball = state.ball
    if not (isinstance(ball, BallLoose) and state.tick >= ball.arrival_tick):
        return state, []
    close = [p for p in state.players if grab_distance(p, ball.end) <= GRAB_RANGE]
    if not close:
        return state, []
    rebounder = min(close, key=lambda p: grab_distance(p, ball.end))
    offensive = rebounder.team is state.offense
    events: list[Event] = [Rebound(state.tick, rebounder.id, offensive)]
    if offensive:
        players = tuple(replace(p, target=spot_for(p)) if p.team is state.offense
                        and p.id != rebounder.id else p for p in state.players)
        return replace(state, players=players, ball=BallHeld(rebounder.id)), events
    state = change_possession(state, state.offense.opponent, rebounder.id)
    events.append(PossessionStarted(state.tick, str(state.offense), state.possession))
    return state, events
