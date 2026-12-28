"""NBA court geometry in court coordinates.

Units are feet. Origin is the bottom-left baseline corner: x runs along the court
length (0..94), y runs across it (0..50). Headings are radians, 0 = +x, counter-clockwise.
"""

import math
from dataclasses import dataclass

LENGTH = 94.0
WIDTH = 50.0
HALF_LENGTH = LENGTH / 2

RIM_FROM_BASELINE = 5.25  # rim centre
LANE_WIDTH = 16.0
FREE_THROW_LINE_FROM_BASELINE = 19.0
CENTER_CIRCLE_RADIUS = 6.0
RESTRICTED_AREA_RADIUS = 4.0
BASELINE_APRON = 3.0  # feet of floor behind each baseline, where an inbounder stands
SIDELINE_APRON = 3.0  # feet of floor past each sideline, where a sideline inbounder stands
BACKBOARD_FROM_BASELINE = 4.0  # the backboard's face, 1.25 ft behind the rim centre
FOOT = 0.5  # feet from a player's centre to the edge of his planted foot: a line this
# close to his centre is under his foot (the lines themselves are out of bounds)

THREE_POINT_RADIUS = 23.75
CORNER_THREE_DISTANCE = 22.0
# Along-court distance from the rim at which the straight corner line meets the arc.
CORNER_THREE_ALONG = math.sqrt(THREE_POINT_RADIUS**2 - CORNER_THREE_DISTANCE**2)


@dataclass(frozen=True)
class Point:
    x: float
    y: float

    def distance_to(self, other: "Point") -> float:
        return math.hypot(other.x - self.x, other.y - self.y)

    def angle_to(self, other: "Point") -> float:
        return math.atan2(other.y - self.y, other.x - self.x)


LEFT_RIM = Point(RIM_FROM_BASELINE, WIDTH / 2)
RIGHT_RIM = Point(LENGTH - RIM_FROM_BASELINE, WIDTH / 2)


def to_lines(at: Point) -> float:
    """Feet from `at` to the nearest sideline or baseline (negative: out past it)."""
    return min(at.x, LENGTH - at.x, at.y, WIDTH - at.y)


def inside_lines(at: Point, by: float = 0.0) -> bool:
    """More than `by` feet inside both sidelines and both baselines."""
    return to_lines(at) > by


def out_of_bounds(at: Point) -> bool:
    """A player standing at `at` has a foot on or over a line (FOOT)."""
    return not inside_lines(at, FOOT)


def keep_inside(at: Point, by: float) -> Point:
    """`at`, moved in to `by` feet inside the lines if it is not already."""
    return Point(min(max(at.x, by), LENGTH - by), min(max(at.y, by), WIDTH - by))


def from_baseline(at: Point, rim: Point) -> float:
    """Feet from the baseline behind `rim` to `at`, along the court."""
    return at.x if rim.x < HALF_LENGTH else LENGTH - at.x


def behind_backboard(at: Point, rim: Point) -> bool:
    """Behind the plane of `rim`'s backboard: no shot at that rim goes up from here."""
    return from_baseline(at, rim) < BACKBOARD_FROM_BASELINE


def in_paint(at: Point, rim: Point) -> bool:
    """`at` is inside `rim`'s lane: LANE_WIDTH across, from the baseline to the free-throw
    line. A point: for a man, his centre (see `foot_in_paint` for the rule)."""
    return (from_baseline(at, rim) < FREE_THROW_LINE_FROM_BASELINE
            and abs(at.y - rim.y) < LANE_WIDTH / 2)


def foot_in_paint(at: Point, rim: Point) -> bool:
    """A man at `at` is in `rim`'s lane by the rule: part of his foot (FOOT from his
    centre) is on the lane or its lines (NBA Rule 1: the boundary lines are part of the
    lane), so a foot on a lane line or the free-throw line is in."""
    past_line = max(0.0, from_baseline(at, rim) - FREE_THROW_LINE_FROM_BASELINE)
    off_side = max(0.0, abs(at.y - rim.y) - LANE_WIDTH / 2)
    return math.hypot(past_line, off_side) < FOOT


def inside_arc_by(spot: Point, rim: Point) -> float:
    """Feet from `spot` to the floor inside `rim`'s three-point line, the line included (0
    on or inside it). The line is the 22 ft corner lines out to CORNER_THREE_ALONG, then the
    23.75 ft arc; both distances run to the line's outer edge (NBA Rule 1)."""
    toward_center = 1.0 if rim.x < HALF_LENGTH else -1.0
    along = (spot.x - rim.x) * toward_center
    across = abs(spot.y - rim.y)
    r = math.hypot(along, across)
    if (across <= CORNER_THREE_DISTANCE if along <= CORNER_THREE_ALONG
            else r <= THREE_POINT_RADIUS):
        return 0.0
    # nearest the corner line and the break ...
    near = math.hypot(max(0.0, along - CORNER_THREE_ALONG),
                      max(0.0, across - CORNER_THREE_DISTANCE))
    # ... or the arc, straight in toward the rim, where that lands beyond the break
    if along * THREE_POINT_RADIUS / r >= CORNER_THREE_ALONG:
        near = min(near, r - THREE_POINT_RADIUS)
    return near


def is_three_point(spot: Point, rim: Point) -> bool:
    """A shot from a man standing at `spot` is worth three: no part of his foot (FOOT from
    his centre) touches the three-point line or the floor inside it (NBA Rule 5, Section I).
    A foot on the line is a two."""
    return inside_arc_by(spot, rim) > FOOT
