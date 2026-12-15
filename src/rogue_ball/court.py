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


def is_three_point(spot: Point, rim: Point) -> bool:
    """True if a shot from `spot` at `rim` is worth three (on-the-line counts as two)."""
    toward_center = 1.0 if rim.x < HALF_LENGTH else -1.0
    along = (spot.x - rim.x) * toward_center
    if along <= CORNER_THREE_ALONG:
        return abs(spot.y - rim.y) > CORNER_THREE_DISTANCE
    return spot.distance_to(rim) > THREE_POINT_RADIUS
