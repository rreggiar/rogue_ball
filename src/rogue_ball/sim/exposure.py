"""How much of his shot a man left open gives up: how fast the ball can reach him.

Exposure is how long a pass from the ball to him takes. One pass away (a kick to the strong-side corner, a dump-off
to the dunker spot) is dear; two passes away, a skip across the floor, gives the defense the
flight to recover or rotate, so the consensus help comes from the weak side (user log
matchups/cutfix, 2026-12-24: 46% of the computer's help came off a strong-side man).
A defender standing in the lane between them (not the one leaving, not up on the ball)
makes the pass go over or around him: LANE_DETOUR more flight, so a man behind a sagging
help line is less exposed than his distance says.
"""

import math

from rogue_ball.court import Point
from rogue_ball.sim.pass_types import PassType, flight_seconds, reach
from rogue_ball.sim.passing import PASS_SPEED
from rogue_ball.sim.state import (
    BallAtLine,
    BallDead,
    BallFreeThrow,
    BallInFlight,
    GameState,
    Player,
    ball_position,
)

ONE_PASS = 0.6  # seconds of pass (21 ft): a man this near the ball is fully exposed
PASS_TAU = 0.3  # placeholder seconds: each this much more flight cuts his exposure by 1/e
PASS_LANE_HALF_WIDTH = 3.0  # placeholder feet: a defender this near the pass line is in the lane
LANE_CLEAR = 4.0  # feet from either end: the ball's defender and the man's are not in it
LANE_DETOUR = 0.4  # placeholder seconds: the lob or bounce around a defender in the lane


def where_the_ball_is_going(state: GameState) -> Point:
    """The ball's spot, or the end of its pass in the air: where the next pass comes from."""
    ball = state.ball
    return ball.end if isinstance(ball, BallInFlight) else ball_position(state)


def _off_line(at: Point, a: Point, b: Point) -> tuple[float, float]:
    """Feet from `at` to the segment a-b, and how far along it (feet from `a`) he is."""
    dx, dy = b.x - a.x, b.y - a.y
    span = math.hypot(dx, dy)
    if span == 0:
        return at.distance_to(a), 0.0
    along = min(max(((at.x - a.x) * dx + (at.y - a.y) * dy) / span, 0.0), span)
    return at.distance_to(Point(a.x + dx * along / span, a.y + dy * along / span)), along


def lane_blocked(state: GameState, ball: Point, man: Player, besides: str | None = None) -> bool:
    """A defender other than the man's own (or `besides`) stands in the pass from `ball` to
    him, clear of both ends (the ball's defender is up on the passer, not in the lane)."""
    span = ball.distance_to(man.position)
    for d in state.team(state.offense.opponent):
        if d.assignment == man.id or d.id == besides:
            continue
        off, along = _off_line(d.position, ball, man.position)
        if off <= PASS_LANE_HALF_WIDTH and LANE_CLEAR <= along <= span - LANE_CLEAR:
            return True
    return False


def pass_time(state: GameState, man: Player) -> float:
    """Seconds for the next pass to reach `man`: an average passer's usual pass (chest
    inside its reach at PASS_SPEED, overhead beyond, sim/pass_types.py) from where the ball
    is going, plus LANE_DETOUR if a defender is in the lane. Never at a dead ball
    (through the net, at the line): there is no pass to make."""
    if isinstance(state.ball, BallDead | BallAtLine | BallFreeThrow):
        return math.inf
    ball = where_the_ball_is_going(state)
    distance = ball.distance_to(man.position)
    kind = PassType.CHEST if distance <= reach(PassType.CHEST, PASS_SPEED) else PassType.OVERHEAD
    flight = flight_seconds(kind, distance, PASS_SPEED)
    return flight + LANE_DETOUR if lane_blocked(state, ball, man) else flight


def exposure(state: GameState, man: Player) -> float:
    """0-1: how much of his shot a man left open gives up, by how long the pass to him
    takes (`pass_time`): 1 within ONE_PASS, falling off by PASS_TAU past it. Nothing at a
    dead ball."""
    return math.exp(-max(0.0, pass_time(state, man) - ONE_PASS) / PASS_TAU)
