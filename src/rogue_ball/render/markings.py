"""Where the paint and lines of an NBA floor go, in court feet: pure geometry, no pygame.

Lines are polylines (lists of court points); painted areas are polygons. The floor itself
is drawn from these once per scale by render/floor.py.
"""

import itertools
import math

from rogue_ball import court
from rogue_ball.court import Point

APRON_SIDE = 7.0  # feet of out-of-bounds floor beyond each sideline
APRON_END = 11.0  # ... and beyond each baseline (the stanchions stand on it)
INNER_CIRCLE_RADIUS = 2.0  # the small ring inside the centre circle
DASH_FT = 1.25  # the free-throw circle's back half is dashed: dash and gap this long
LANE_MARKS = (7.0, 8.0, 11.0, 14.0)  # lane-space marks, feet from the baseline
BLOCK_FT = 1.0  # the first mark (the "block") is this wide along the lane line
MARK_FT = 0.5  # marks stick out this far from the lane line
SIDELINE_HASH_FROM_BASELINE = 28.0
SIDELINE_HASH_FT = 3.0  # into the court from each sideline
BOARD_FROM_BASELINE = 4.0  # the backboard's face; the restricted area runs back to it
PLANK_FT = 2.0  # stripe width of the hardwood (boards run baseline to baseline)

Polyline = list[Point]


def arc(centre: Point, radius: float, start: float, end: float, n: int = 48) -> Polyline:
    return [Point(centre.x + radius * math.cos(start + (end - start) * i / n),
                  centre.y + radius * math.sin(start + (end - start) * i / n))
            for i in range(n + 1)]


def toward(rim: Point) -> float:
    """+1 if this rim's court runs toward +x (the left rim), else -1."""
    return 1.0 if rim.x < court.HALF_LENGTH else -1.0


def apron() -> list[Point]:
    """The out-of-bounds floor around the court, as its outer corners."""
    x0, x1 = -APRON_END, court.LENGTH + APRON_END
    y0, y1 = -APRON_SIDE, court.WIDTH + APRON_SIDE
    return [Point(x0, y0), Point(x1, y0), Point(x1, y1), Point(x0, y1)]


def boundary() -> list[Point]:
    return [Point(0, 0), Point(court.LENGTH, 0), Point(court.LENGTH, court.WIDTH),
            Point(0, court.WIDTH)]


def key(rim: Point) -> list[Point]:
    """The painted lane: baseline to the free-throw line, LANE_WIDTH across."""
    t = toward(rim)
    baseline = rim.x - court.RIM_FROM_BASELINE * t
    ft_x = baseline + court.FREE_THROW_LINE_FROM_BASELINE * t
    lo, hi = rim.y - court.LANE_WIDTH / 2, rim.y + court.LANE_WIDTH / 2
    return [Point(baseline, lo), Point(ft_x, lo), Point(ft_x, hi), Point(baseline, hi)]


def dashes(points: Polyline, dash: float = DASH_FT) -> list[Polyline]:
    """`points` cut into dashes `dash` feet long with gaps as long between them."""
    out: list[Polyline] = []
    run, on, current = 0.0, True, [points[0]]
    for a, b in itertools.pairwise(points):
        seg = a.distance_to(b)
        pos = 0.0
        while seg - pos > dash - run:
            pos += dash - run
            f = pos / seg
            cut = Point(a.x + (b.x - a.x) * f, a.y + (b.y - a.y) * f)
            if on:
                out.append(current + [cut])
            on, run, current = not on, 0.0, [cut]
        run += seg - pos
        current.append(b)
    if on and len(current) > 1:
        out.append(current)
    return out


def court_end_lines(rim: Point) -> list[Polyline]:
    """Every line at one end: lane, free-throw circle (back half dashed), lane-space
    marks, restricted area, three-point line."""
    t = toward(rim)
    face = 0.0 if t > 0 else math.pi  # angle from the rim toward mid-court
    baseline = rim.x - court.RIM_FROM_BASELINE * t
    ft = Point(baseline + court.FREE_THROW_LINE_FROM_BASELINE * t, rim.y)
    lines = [key(rim) + [key(rim)[0]]]
    lines.append(arc(ft, court.CENTER_CIRCLE_RADIUS, face - math.pi / 2, face + math.pi / 2))
    lines += dashes(arc(ft, court.CENTER_CIRCLE_RADIUS, face + math.pi / 2, face + 3 * math.pi / 2))
    for side in (-1.0, 1.0):
        lane_y = rim.y + side * court.LANE_WIDTH / 2
        out_y = lane_y + side * MARK_FT
        for d in LANE_MARKS:
            x = baseline + d * t
            lines.append([Point(x, lane_y), Point(x, out_y)])
        x0, x1 = baseline + LANE_MARKS[0] * t, baseline + (LANE_MARKS[0] + BLOCK_FT) * t
        lines.append([Point(x0, out_y), Point(x1, out_y)])  # closes the block into a box
    board_x = baseline + BOARD_FROM_BASELINE * t
    ring = arc(rim, court.RESTRICTED_AREA_RADIUS, face - math.pi / 2, face + math.pi / 2)
    lines.append([Point(board_x, ring[0].y)] + ring + [Point(board_x, ring[-1].y)])
    corner_x = rim.x + court.CORNER_THREE_ALONG * t
    half = math.atan2(court.CORNER_THREE_DISTANCE, court.CORNER_THREE_ALONG)
    lo, hi = rim.y - court.CORNER_THREE_DISTANCE, rim.y + court.CORNER_THREE_DISTANCE
    lines.append([Point(baseline, lo), Point(corner_x, lo)]
                 + arc(rim, court.THREE_POINT_RADIUS, face - half * t, face + half * t)
                 + [Point(corner_x, hi), Point(baseline, hi)])
    for y0, y1 in ((0.0, SIDELINE_HASH_FT), (court.WIDTH, court.WIDTH - SIDELINE_HASH_FT)):
        x = baseline + SIDELINE_HASH_FROM_BASELINE * t
        lines.append([Point(x, y0), Point(x, y1)])
    return lines


def centre_lines() -> list[Polyline]:
    mid = Point(court.HALF_LENGTH, court.WIDTH / 2)
    return [[Point(court.HALF_LENGTH, 0), Point(court.HALF_LENGTH, court.WIDTH)],
            arc(mid, court.CENTER_CIRCLE_RADIUS, 0, 2 * math.pi),
            arc(mid, INNER_CIRCLE_RADIUS, 0, 2 * math.pi, 24)]


def all_lines() -> list[Polyline]:
    return ([boundary() + [boundary()[0]]] + centre_lines()
            + court_end_lines(court.LEFT_RIM) + court_end_lines(court.RIGHT_RIM))


def planks() -> list[tuple[float, float]]:
    """(y0, y1) of each hardwood stripe across the court (the apron is painted)."""
    y, out = 0.0, []
    while y < court.WIDTH:
        out.append((y, min(y + PLANK_FT, court.WIDTH)))
        y += PLANK_FT
    return out
