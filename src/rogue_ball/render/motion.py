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
- `takeoff_tick`: when a player leaves the floor, if the state says he jumps: a shooter
  just before his release, the defender contesting him just after, a blocker and the
  blocked shooter with the block at the top, the rebounders with the miss's landing at
  the top;
- `set_shot_pose`: a free throw's set shot, the ball carried from the chest to a release
  over his head with a knee dip on the way and no jump, then a follow-through;
- `ease`: exponential smoothing, so poses read from one tick to the next blend.
"""

import math

from rogue_ball.court import Point
from rogue_ball.render.figure import stride_amount
from rogue_ball.sim.state import BallHeld, BallInFlight, BallLoose, BallShot, GameState, Player
from rogue_ball.sim.step import TICK_HZ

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

RISE_SECONDS = 0.2  # a shooter leaves the floor this long before the release
CONTEST_FT = 6.0  # a defender this close to a shooter goes up with him ...
CONTEST_DELAY = 0.08  # ... this many seconds after him
REBOUNDERS = 2  # this many players nearest a miss go up for it ...
REBOUND_FT = 6.0  # ... if this close to where it lands

SET_SECONDS = 0.35  # a free throw: the ball goes from the chest to the release this long ...
SET_DIP = 0.35  # ... the knees dipping this deep (a crouch) on the way
FOLLOW_SECONDS = 0.5  # the arms stay up this long after the release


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


def set_shot_pose(age: float) -> tuple[float, float] | None:
    """(arms raised: 0 at the chest .. 1 over the head, crouch) `age` seconds after a free
    throw is launched (negative: before it); None once the follow-through is over."""
    if age < 0.0:
        return 0.0, 0.0
    if age < SET_SECONDS:
        f = age / SET_SECONDS
        return f * f * (3.0 - 2.0 * f), SET_DIP * math.sin(math.pi * f)
    if age < SET_SECONDS + FOLLOW_SECONDS:
        return 1.0, 0.0
    return None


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


def contester(state: GameState) -> str | None:
    """The defender nearest a shooter, if close enough to go up with him."""
    ball = state.ball
    if not isinstance(ball, BallShot):
        return None
    shooter = state.player(ball.shooter)
    near = min(state.team(shooter.team.opponent),
               key=lambda p: p.position.distance_to(shooter.position))
    return near.id if near.position.distance_to(shooter.position) <= CONTEST_FT else None


def rebounders(state: GameState) -> list[str]:
    """Who goes up for a miss coming down: the REBOUNDERS nearest where it lands, if near."""
    ball = state.ball
    if not isinstance(ball, BallLoose) or ball.blocked_by is not None or ball.stripped_by:
        return []  # a strip is on the floor: nobody goes up for it
    near = sorted(state.players, key=lambda p: p.position.distance_to(ball.end))[:REBOUNDERS]
    return [p.id for p in near if p.position.distance_to(ball.end) <= REBOUND_FT]


def takeoff_tick(state: GameState, p: Player) -> float | None:
    """The (visual) tick `p` leaves the floor, if the state says he is jumping."""
    ball, half = state.ball, JUMP_SECONDS / 2 * TICK_HZ
    if isinstance(ball, BallHeld) and p.id in ball.bitten:
        return ball.faked_at + DIP_SECONDS * TICK_HZ  # he sinks on the fake and goes up
    if isinstance(ball, BallHeld) and ball.holder == p.id and ball.shot_at is not None:
        return ball.shot_at - RISE_SECONDS * TICK_HZ
    if isinstance(ball, BallShot) and p.id == ball.shooter:
        return ball.launch_tick - RISE_SECONDS * TICK_HZ
    if isinstance(ball, BallShot) and p.id == contester(state):
        return ball.launch_tick + CONTEST_DELAY * TICK_HZ
    if isinstance(ball, BallLoose) and ball.blocked_by and p.id in (ball.shooter, ball.blocked_by):
        return ball.launch_tick - half  # the block at the top
    if p.id in rebounders(state):
        return ball.arrival_tick - half  # the catch at the top
    return None
