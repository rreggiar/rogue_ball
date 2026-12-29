"""How high things are above the floor, for drawing only (the sim is flat). Pure math.

The sim moves the ball along the floor; the renderer lifts it: a shot arcs from the
release up over the rim and drops into it, a miss with a path (sim/ball_path.py) is drawn at its
height on it, off the rim and bouncing, other loose balls fall from the rim to where they land,
a pass flies its pass type's arc (sim/pass_types.py), and a stuffed dunk (blocked) is driven
straight down,
without the carom's rise. A dunk that is not blocked is thrown down from the dunker's hands
(render/dunk.py), not arced. A free throw stays in the shooter's hands through his set
shot (render/motion.py) and flies the rest of its time to the rim. A make drops through the net, stretching it, and bounces
under the rim until the inbounder picks it up and carries it at chest height. A ball
dead anywhere else (a violation) lies on the floor.
"""

import math

from rogue_ball import court
from rogue_ball.court import Point
from rogue_ball.render.motion import SET_SECONDS
from rogue_ball.sim.pass_types import height as pass_height
from rogue_ball.sim.state import (
    BallDead,
    BallFreeThrow,
    BallInFlight,
    BallLoose,
    BallOut,
    BallShot,
    GameState,
    ball_position,
)
from rogue_ball.sim.step import TICK_HZ

RIM_HEIGHT = 10.0  # feet
RELEASE_HEIGHT = 8.0  # feet: where a jump shot leaves the hand
ARC_PER_FOOT = 0.3  # feet of arc above the straight line, per foot of shot distance
MIN_ARC = 3.0  # feet: even a lay-up goes up and in
PASS_HEIGHT = 4.0  # feet
CAROM_BOUNCE = 2.0  # feet of extra rise as a miss comes off the rim
BOUNCE_KEEP = 0.55  # share of its speed a dropped ball keeps on each bounce
BOUNCES = 3  # then it lies still
RIMS = (court.LEFT_RIM, court.RIGHT_RIM)
SWISH_SPAN = 0.8  # the net stretches and springs back over this share of the drop


def _progress(state: GameState) -> float:
    ball = state.ball
    span = max(1, ball.arrival_tick - ball.launch_tick)
    return min(max((state.tick - ball.launch_tick) / span, 0.0), 1.0)


def free_throw_release(ball: BallFreeThrow) -> float:
    """The tick a free throw leaves the shooter's hands: the end of his set shot."""
    return ball.launch_tick + SET_SECONDS * TICK_HZ


def free_throw_progress(ball: BallFreeThrow, tick: float) -> float:
    """0 .. 1 along a free throw's arc: 0 until the release, 1 on its arrival tick."""
    release = free_throw_release(ball)
    span = max(1.0, ball.arrival_tick - release)
    return min(max((tick - release) / span, 0.0), 1.0)


def ball_floor(state: GameState) -> Point:
    """The floor point under the ball at this tick: where the sim has it, but a free throw
    keeps to its arc's timing (free_throw_progress)."""
    ball = state.ball
    if isinstance(ball, BallFreeThrow):
        f = free_throw_progress(ball, state.tick)
        return Point(ball.start.x + (ball.end.x - ball.start.x) * f,
                     ball.start.y + (ball.end.y - ball.start.y) * f)
    return ball_position(state)


def ball_height(state: GameState) -> float:
    """Feet above the floor of the ball at this tick (0 for a held ball)."""
    ball = state.ball
    if isinstance(ball, BallShot | BallFreeThrow):
        f = _progress(state) if isinstance(ball, BallShot) else free_throw_progress(ball, state.tick)
        arc = max(MIN_ARC, ARC_PER_FOOT * ball.start.distance_to(ball.end))
        return RELEASE_HEIGHT + (RIM_HEIGHT - RELEASE_HEIGHT) * f + 4 * arc * f * (1 - f)
    if isinstance(ball, BallLoose) and ball.path is not None:
        return ball.path.height(ball.path.since(state.tick, ball.launch_tick))
    if isinstance(ball, BallLoose):
        f = _progress(state)
        if ball.dunk and ball.blocked_by is not None:
            return RIM_HEIGHT * (1 - f)
        return RIM_HEIGHT * (1 - f) + 4 * CAROM_BOUNCE * f * (1 - f)
    if isinstance(ball, BallInFlight):
        seconds = (ball.arrival_tick - ball.launch_tick) / TICK_HZ
        return pass_height(ball.pass_type, _progress(state), seconds)
    if isinstance(ball, BallOut):
        return PASS_HEIGHT
    if isinstance(ball, BallDead):
        return _dropped_height(state, ball) if ball.start in RIMS else 0.0
    return 0.0


def _falls(state: GameState, ball: BallDead) -> float:
    """Time since the make, in units of the drop from the rim to the floor."""
    return (state.tick - ball.launch_tick) / max(1, ball.arrival_tick - ball.launch_tick)


def _dropped_height(state: GameState, ball: BallDead) -> float:
    """Falling from rest at the rim, then bounces that keep BOUNCE_KEEP of the speed: a
    bounce at e times the landing speed rises e^2 of the drop and lasts 2e drops."""
    u = _falls(state, ball)
    if u <= 1.0:
        return RIM_HEIGHT * (1.0 - u * u)
    u -= 1.0
    keep = 1.0
    for _ in range(BOUNCES):
        keep *= BOUNCE_KEEP
        if u < 2 * keep:
            s = u / (2 * keep)
            return RIM_HEIGHT * keep * keep * 4 * s * (1 - s)
        u -= 2 * keep
    return 0.0


def net_stretch(state: GameState, rim: Point) -> float:
    """0..1: how far the net at `rim` is pulled down by a make dropping through it."""
    ball = state.ball
    if not (isinstance(ball, BallDead) and ball.start == rim):
        return 0.0
    u = _falls(state, ball)
    return math.sin(math.pi * u / SWISH_SPAN) if 0.0 < u < SWISH_SPAN else 0.0
