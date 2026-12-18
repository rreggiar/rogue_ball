"""How a player's body moves, read from the state: pure math, no pygame.

The sim gives positions, velocities and headings; these turn them into the parts of a
pose the figure needs (render/figure.py):

- `jump_pose`: a jump's timeline, from the dip before it through the flight to the
  landing, as a lift off the floor and a crouch;
- `lean_target`: how far the chest tips over the hips, from his acceleration (speeding
  up tips him forward, braking back, turning into the turn);
- `stance_depth` and `crouch_target`: how low he sits, a defender guarding the ball lowest,
  a man guarding off the ball lower than one who is not; sliding keeps him down, running
  stands him up;
- `ease`: exponential smoothing, so poses read from one tick to the next blend.
"""

import math

from rogue_ball.court import Point
from rogue_ball.render.figure import stride_amount
from rogue_ball.sim.state import BallHeld, BallInFlight, GameState, Player

JUMP_FT = 2.2  # a jump at its peak
JUMP_SECONDS = 0.55  # from leaving the floor to landing
DIP_SECONDS = 0.18  # he sinks this long before he leaves the floor ...
DIP = 0.6  # ... this deep (a crouch)
LAND_SECONDS = 0.2  # and absorbs the landing this long ...
LAND = 0.5  # ... this deep

LEAN_PER_ACCEL = 0.004  # chest offset, per foot of height, per ft/s^2
MAX_LEAN = 0.10  # per foot of height

ON_BALL_STANCE = 1.0  # crouch of a defender guarding the ball
OFF_BALL_STANCE = 0.55  # ... of one guarding a man off the ball
HANDLER_STANCE = 0.3  # a dribbler sits a little
GUARD_FT = 9.0  # a defender this close to his man (or any opponent) is guarding him
ON_BALL_FT = 7.0  # ... this close to the ball handler, he is guarding the ball
STAND_UP = 2.5  # stride amount (running straight) times this stands him all the way up


def jump_pose(age: float) -> tuple[float, float]:
    """(feet off the floor, crouch) `age` seconds after he leaves the floor (negative:
    before it): the dip, the flight (a sine arc) and the landing."""
    if -DIP_SECONDS <= age < 0.0:
        return 0.0, DIP * (1.0 + age / DIP_SECONDS)
    if 0.0 <= age < JUMP_SECONDS:
        return JUMP_FT * math.sin(math.pi * age / JUMP_SECONDS), 0.0
    if JUMP_SECONDS <= age < JUMP_SECONDS + LAND_SECONDS:
        return 0.0, LAND * (1.0 - (age - JUMP_SECONDS) / LAND_SECONDS)
    return 0.0, 0.0


def lean_target(accel: Point, height_ft: float) -> Point:
    """Chest offset in feet over the hips for acceleration `accel` (ft/s^2), capped."""
    k = LEAN_PER_ACCEL * height_ft
    x, y = accel.x * k, accel.y * k
    size, cap = math.hypot(x, y), MAX_LEAN * height_ft
    return Point(x * cap / size, y * cap / size) if size > cap else Point(x, y)


def stance_depth(state: GameState, p: Player) -> float:
    """How low `p` would sit standing where he is, in live play: a defender near the
    ball handler sits in a full stance, one near his man (or any opponent) in a lighter
    one, a dribbler a little; anyone else stands."""
    ball = state.ball
    holder = state.player(ball.holder) if isinstance(ball, BallHeld) else None
    if p.team is state.offense:
        return HANDLER_STANCE if holder is p and not ball.picked_up else 0.0
    if not isinstance(ball, BallHeld | BallInFlight):
        return 0.0
    if holder is not None and p.position.distance_to(holder.position) <= ON_BALL_FT:
        return ON_BALL_STANCE
    near = min(p.position.distance_to(o.position) for o in state.team(p.team.opponent))
    return OFF_BALL_STANCE if near <= GUARD_FT else 0.0


def crouch_target(depth: float, velocity: Point, heading: float) -> float:
    """The crouch for a stance `depth` moving at `velocity` while facing `heading`:
    sliding sideways keeps it, running (forward or back) stands him up."""
    speed = math.hypot(velocity.x, velocity.y)
    if speed < 1e-6:
        return depth
    along = abs(velocity.x * math.cos(heading) + velocity.y * math.sin(heading)) / speed
    return depth * max(0.0, 1.0 - STAND_UP * stride_amount(speed) * along)


def ease(current: float, target: float, dt: float, seconds: float) -> float:
    """`current` moved toward `target` over `dt` seconds, time constant `seconds`."""
    return current + (target - current) * (1.0 - math.exp(-dt / seconds))
