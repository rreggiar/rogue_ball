"""A dunk's timeline and geometry, for drawing only: pure math, no pygame.

The sim calls a shot a dunk (`BallShot.dunk`) and flies it to the rim like any shot; the
screen throws it down instead. The dunker leaves the floor as any shooter does, just before
the release (render/motion.py `takeoff_tick`), so from the release (`age` 0, when the
screen first knows it is a dunk) his jump carries on from there:

- the rise: he floats up to the rim and in to it (`reach` 0 -> 1), the ball over his head,
  until his hands are DUNK_OVER_RIM over the rim (`peak_lift`) SLAM_SECONDS before the
  ball arrives;
- the slam: his hands come down to the rim and the ball goes from them down through the
  middle of it, arriving at the rim on the sim's arrival tick (`slam_ball`);
- the hang: on a make he hangs on the front of the rim HANG_SECONDS (`hang_lift`: hands at
  rim height), a miss only MISS_HANG_SECONDS, the ball rattling out;
- the drop: he falls from the rim under gravity, drifting back out from it, and absorbs
  the landing as any jump does.

The rim shakes from the slam (render/effects.py `slam_shake`); a missed dunk rattles it
harder (`clank`), and a blocked one (stuffed) is driven straight down (render/elevation.py).
"""

import math
from dataclasses import dataclass

from rogue_ball.court import Point
from rogue_ball.render.elevation import RIM_HEIGHT
from rogue_ball.render.figure import OVERHEAD, Joint
from rogue_ball.render.motion import LAND, LAND_SECONDS, RISE_SECONDS, jump_pose

DUNK_OVER_RIM = 0.6  # feet his hands rise over the rim at the top
SLAM_SECONDS = 0.15  # the throw down, ending as the ball reaches the rim
HANG_SECONDS = 0.3  # a make: he hangs on the rim this long ...
MISS_HANG_SECONDS = 0.08  # ... a miss: he barely touches it
GRAVITY = 32.0  # feet per second squared: he drops from the rim like anything else
GRIP_FT = 0.75  # he holds the front of the rim, this far from its centre
HANDS_AHEAD = 0.08  # share of his height his raised hands are in front of him (figure.py)


@dataclass(frozen=True)
class DunkPose:
    lift: float  # feet off the floor
    crouch: float  # 0..1: the landing
    reach: float  # 0..1: how far he has moved in from the release to under the rim
    slam: float  # 0..1: the ball thrown from his hands down to the rim


def peak_lift(height_ft: float) -> float:
    """Lift that puts his raised hands DUNK_OVER_RIM over the rim (never less than a jump
    shot's, when the jump shot would take a ball that far)."""
    first = jump_pose(RISE_SECONDS)[0]  # how high he is at the release
    return max(first, RIM_HEIGHT + DUNK_OVER_RIM - OVERHEAD * height_ft)


def hang_lift(height_ft: float) -> float:
    """Lift with his raised hands on the rim."""
    return max(0.0, RIM_HEIGHT - OVERHEAD * height_ft)


def hang_seconds(made: bool) -> float:
    return HANG_SECONDS if made else MISS_HANG_SECONDS


def fall_seconds(height_ft: float) -> float:
    """From hanging on the rim to the floor."""
    return math.sqrt(2.0 * hang_lift(height_ft) / GRAVITY)


def dunk_seconds(flight: float, height_ft: float, made: bool) -> float:
    """From the release until he has landed: the ball's `flight`, the hang, the drop, the
    landing."""
    return flight + hang_seconds(made) + fall_seconds(height_ft) + LAND_SECONDS


def dunk_pose(age: float, flight: float, height_ft: float, made: bool) -> DunkPose | None:
    """The dunker `age` seconds after the release of a dunk that takes `flight` seconds to
    reach the rim; None before the release and once he has landed."""
    rise = max(flight - SLAM_SECONDS, 1e-6)
    first, peak, hang = jump_pose(RISE_SECONDS)[0], peak_lift(height_ft), hang_lift(height_ft)
    held = flight + hang_seconds(made)
    fall = fall_seconds(height_ft)
    if age < 0.0:
        return None
    if age < rise:  # up and in, easing off at the top
        f = math.sin(math.pi / 2 * age / rise)
        return DunkPose(first + (peak - first) * f, 0.0, f, 0.0)
    if age < flight:  # the throw down
        g = (age - rise) / (flight - rise)
        return DunkPose(peak + (hang - peak) * g, 0.0, 1.0, g)
    if age < held:  # on the rim
        return DunkPose(hang, 0.0, 1.0, 1.0)
    if age < held + fall:  # dropping, back out from under the rim
        d = age - held
        return DunkPose(max(0.0, hang - GRAVITY * d * d / 2), 0.0, 1.0 - d / fall, 1.0)
    if age < held + fall + LAND_SECONDS:
        return DunkPose(0.0, LAND * (1.0 - (age - held - fall) / LAND_SECONDS), 0.0, 1.0)
    return None


def dunk_floor(start: Point, rim: Point, height_ft: float, reach: float) -> Point:
    """Where the dunker is over the floor: `reach` of the way from `start` (where the sim
    has him) to the spot that puts his raised hands on the front of the rim."""
    away = start.distance_to(rim)
    if away < 1e-6:
        return start
    stop = GRIP_FT + HANDS_AHEAD * height_ft  # from the rim's centre
    k = reach * (away - stop) / away
    return Point(start.x + (rim.x - start.x) * k, start.y + (rim.y - start.y) * k)


def facing_rim(floor: Point, rim: Point, heading: float) -> float:
    """The heading that faces the rim from `floor` (`heading` if he is right under it)."""
    dx, dy = rim.x - floor.x, rim.y - floor.y
    return math.atan2(dy, dx) if math.hypot(dx, dy) > 1e-6 else heading


def slam_ball(over_hands: Joint, rim: Point, slam: float) -> Joint:
    """The ball `slam` (0..1) of the way from on top of his hands down to the middle of
    the rim, at rim height."""
    at = Point(over_hands.at.x + (rim.x - over_hands.at.x) * slam,
               over_hands.at.y + (rim.y - over_hands.at.y) * slam)
    return Joint(at, over_hands.z + (RIM_HEIGHT - over_hands.z) * slam)
