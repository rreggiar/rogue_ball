"""What stands around the floor, in court feet: pure geometry, no pygame.

The scorer's table at half court and a bench of chairs either side of it sit on the far
sideline's apron; banks of seats rise beyond it and beyond the left baseline. These are
the sides the camera looks across, so all of it is farther from the viewer than anyone
on the court and can be painted into the cached floor (render/floor.py) under the
players. Nothing here is on the court or in the strip of apron where an inbounder stands.
"""

import random
from dataclasses import dataclass

from rogue_ball import court
from rogue_ball.court import Point
from rogue_ball.render import markings

TABLE_HALF_LENGTH = 10.0  # the scorer's table runs 20 ft along the sideline ...
TABLE_Y = (53.5, 55.5)  # ... this far out (an inbounder stands within 3 ft of the line)
TABLE_HEIGHT = 2.6
BENCH_X = ((14.0, 33.0), (61.0, 80.0))  # home bench, away bench
CHAIR_Y = (55.2, 56.6)
CHAIR_FT = 1.6
CHAIR_GAP = 0.5
SEAT_HEIGHT, CHAIR_BACK = 1.5, 3.0
ROWS = 8
ROW_DEPTH = 2.6  # each row of seats is this deep ...
ROW_RISE = 1.3  # ... and this much higher than the one in front
SEAT_FT = 1.8  # along the row
FILLED = 0.82  # share of seats with someone in them
CROWD_SEED = 11  # the same crowd every run


@dataclass(frozen=True)
class Box:
    x0: float
    x1: float
    y0: float
    y1: float
    z0: float
    z1: float


@dataclass(frozen=True)
class Row:
    """One row of a stand: its tread (a floor quad at height `z`), the riser in front of
    it down to `front_z`, and the floor spots of the fans sitting in it."""

    tread: tuple[Point, Point, Point, Point]  # front edge first, then back edge
    z: float
    front_z: float
    fans: tuple[Point, ...]


def table() -> Box:
    mid = court.HALF_LENGTH
    return Box(mid - TABLE_HALF_LENGTH, mid + TABLE_HALF_LENGTH, *TABLE_Y, 0.0, TABLE_HEIGHT)


def chairs() -> list[tuple[int, Box]]:
    """(bench index, chair seat) for every chair: 0 is the home bench, 1 the away bench."""
    out = []
    for bench, (x0, x1) in enumerate(BENCH_X):
        x = x0
        while x + CHAIR_FT <= x1:
            out.append((bench, Box(x, x + CHAIR_FT, *CHAIR_Y, 0.0, SEAT_HEIGHT)))
            x += CHAIR_FT + CHAIR_GAP
    return out


def _seats(a: Point, b: Point, rng: random.Random) -> tuple[Point, ...]:
    """Fans spaced SEAT_FT apart along the line from `a` to `b`, some seats empty."""
    n = int(a.distance_to(b) // SEAT_FT)
    spots = [Point(a.x + (b.x - a.x) * (i + 0.5) / n, a.y + (b.y - a.y) * (i + 0.5) / n)
             for i in range(n)]
    return tuple(p for p in spots if rng.random() < FILLED)


def _stand(start: Point, along: Point, out: Point, length: float,
           rng: random.Random) -> list[Row]:
    """ROWS rows from `start`, running `length` feet along unit vector `along` and
    stepping back along unit vector `out`; front row first."""
    rows = []
    for i in range(ROWS):
        def at(a: float, o: float) -> Point:
            return Point(start.x + along.x * a + out.x * o, start.y + along.y * a + out.y * o)

        front, back = i * ROW_DEPTH, (i + 1) * ROW_DEPTH
        tread = (at(0, front), at(length, front), at(length, back), at(0, back))
        middle = (front + back) / 2
        rows.append(Row(tread, (i + 1) * ROW_RISE, i * ROW_RISE,
                        _seats(at(0, middle), at(length, middle), rng)))
    return rows


def stands() -> list[list[Row]]:
    """The two stands, farthest first: beyond the left baseline, then beyond the far
    sideline. Each runs the length of the apron beside it."""
    rng = random.Random(CROWD_SEED)
    x0, x1 = -markings.APRON_END, court.LENGTH + markings.APRON_END
    y0, y1 = -markings.APRON_SIDE, court.WIDTH + markings.APRON_SIDE
    baseline = _stand(Point(x0, y0), Point(0, 1), Point(-1, 0), y1 - y0, rng)
    sideline = _stand(Point(x0, y1), Point(1, 0), Point(0, 1), x1 - x0, rng)
    return [baseline, sideline]


def extent() -> list[tuple[Point, float]]:
    """Floor points and heights that bound everything here (for sizing the floor picture)."""
    return [(p, row.z) for stand in stands() for row in stand for p in row.tread]
