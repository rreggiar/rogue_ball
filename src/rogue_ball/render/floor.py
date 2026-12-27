"""The floor: hardwood, paint and lines, drawn once per scale and blitted every frame.

The camera only pans (its scale is fixed), so the whole floor is a constant picture moved
by the projection's origin. It is drawn at SUPERSAMPLE times the scale and smoothed down,
which anti-aliases the lines and arcs for free at run time.
"""

import math
import random

import pygame

from rogue_ball import court
from rogue_ball.court import Point
from rogue_ball.render import arena, markings
from rogue_ball.render.iso import IsoProjection, box_faces

WOOD = (198, 160, 110)
WOOD_VARIATION = 0.035  # each plank's brightness varies by up to this share
PAINT = (150, 102, 62)  # a darker stain: the key and the centre circle
APRON = (48, 50, 56)  # out of bounds
LINE = (245, 240, 228)
LINE_FT = 1.0 / 6.0  # 2-inch lines
SHEEN = (18, 15, 10)  # added at the centre: the arena lights on the varnish
SHEEN_STEPS = 24
BACKGROUND = (24, 26, 31)  # the arena beyond the apron
SUPERSAMPLE = 2
PLANK_SEED = 7  # the same floor every run
TREAD, RISER = (40, 42, 50), (29, 30, 36)  # the stands' steps
TABLE_TOP, TABLE_FRONT = (78, 80, 90), (34, 40, 66)
TABLE_STRIPE = (190, 150, 60)  # a lit band along the table's front
BENCH_COLOURS = ((150, 50, 50), (45, 75, 150))  # home chairs, away chairs
CROWD_SHIRTS = ((200, 60, 60), (200, 60, 60), (55, 95, 190), (230, 230, 230), (40, 40, 44),
                (220, 190, 80), (120, 120, 130))  # the home crowd outnumbers the away
CROWD_SKIN = ((92, 60, 42), (128, 86, 58), (170, 120, 86), (214, 168, 130))
CROWD_DIM = 0.55  # the stands sit outside the arena lights

_cache: dict[float, tuple[pygame.Surface, IsoProjection]] = {}


def _bounds(proj: IsoProjection) -> pygame.Rect:
    pts = [proj.to_screen(p) for p in markings.apron()]
    pts += [proj.to_screen(p, z) for p, z in arena.extent()]
    xs, ys = [x for x, _ in pts], [y for _, y in pts]
    return pygame.Rect(int(min(xs)) - 2, int(min(ys)) - 2,
                       int(max(xs) - min(xs)) + 4, int(max(ys) - min(ys)) + 4)


def _shade(colour: tuple[int, int, int], k: float) -> tuple[int, ...]:
    return tuple(min(255, round(c * k)) for c in colour)


def _paint(surface: pygame.Surface, proj: IsoProjection) -> None:
    def poly(pts, colour):
        pygame.draw.polygon(surface, colour, [proj.to_screen(p) for p in pts])

    surface.fill(BACKGROUND)
    _draw_stands(surface, proj)
    poly(markings.apron(), APRON)
    rng = random.Random(PLANK_SEED)
    for y0, y1 in markings.planks():
        k = 1.0 + rng.uniform(-WOOD_VARIATION, WOOD_VARIATION)
        poly([Point(0, y0), Point(court.LENGTH, y0), Point(court.LENGTH, y1), Point(0, y1)],
             _shade(WOOD, k))
    # a soft sheen on the hardwood: nested ellipses, brightest over the centre circle,
    # cut to the court by multiplying with a white court shape
    mid = Point(court.HALF_LENGTH, court.WIDTH / 2)
    w, h = surface.get_size()
    glow = pygame.Surface((w, h))
    for i in range(SHEEN_STEPS):
        share = 1.0 - i / SHEEN_STEPS
        r = pygame.Rect(0, 0, w * share, h * share)
        r.center = tuple(round(c) for c in proj.to_screen(mid))
        pygame.draw.ellipse(glow, tuple(round(c * (i + 1) / SHEEN_STEPS) for c in SHEEN), r)
    stencil = pygame.Surface((w, h))
    pygame.draw.polygon(stencil, (255, 255, 255), [proj.to_screen(p) for p in markings.boundary()])
    glow.blit(stencil, (0, 0), special_flags=pygame.BLEND_RGB_MULT)
    surface.blit(glow, (0, 0), special_flags=pygame.BLEND_RGB_ADD)
    poly(markings.key(court.LEFT_RIM), PAINT)
    poly(markings.key(court.RIGHT_RIM), PAINT)
    poly(markings.arc(mid, court.CENTER_CIRCLE_RADIUS, 0, 2 * math.pi, 64), PAINT)
    width = max(2, round(LINE_FT * proj.scale * 1.5))  # a little heavier than life, to read
    for line in markings.all_lines():
        pygame.draw.lines(surface, LINE, False, [proj.to_screen(p) for p in line], width)
    _draw_courtside(surface, proj)


def _box(surface: pygame.Surface, proj: IsoProjection, box: arena.Box, top, side) -> None:
    faces = box_faces(box.x0, box.x1, box.y0, box.y1, box.z0, box.z1)
    for name, colour in (("side", side), ("end", _shade(side, 1.2)), ("top", top)):
        pygame.draw.polygon(surface, colour, [proj.to_screen(p, z) for p, z in faces[name]])


def _draw_courtside(surface: pygame.Surface, proj: IsoProjection) -> None:
    """The benches' chairs and the scorer's table on the far sideline's apron."""
    for bench, seat in arena.chairs():
        colour = BENCH_COLOURS[bench]
        back = arena.Box(seat.x0, seat.x1, seat.y1 - 0.25, seat.y1, seat.z1, arena.CHAIR_BACK)
        _box(surface, proj, back, _shade(colour, 0.8), _shade(colour, 0.6))
        _box(surface, proj, seat, colour, _shade(colour, 0.6))
    table = arena.table()
    _box(surface, proj, table, TABLE_TOP, TABLE_FRONT)
    band = [proj.to_screen(Point(table.x0, table.y0), z) for z in (1.2, 1.6)]
    band += [proj.to_screen(Point(table.x1, table.y0), z) for z in (1.6, 1.2)]
    pygame.draw.polygon(surface, TABLE_STRIPE, band)


def _draw_stands(surface: pygame.Surface, proj: IsoProjection) -> None:
    """Both stands, back rows first so each nearer row paints over the one behind it."""
    rng = random.Random(arena.CROWD_SEED)
    for stand in arena.stands():
        for row in reversed(stand):
            front = row.tread[:2]
            pygame.draw.polygon(surface, RISER, [proj.to_screen(front[0], row.front_z),
                                                 proj.to_screen(front[1], row.front_z),
                                                 proj.to_screen(front[1], row.z),
                                                 proj.to_screen(front[0], row.z)])
            pygame.draw.polygon(surface, TREAD, [proj.to_screen(p, row.z) for p in row.tread])
            for fan in sorted(row.fans, key=lambda p: p.x - p.y):  # farther first
                _draw_fan(surface, proj, fan, row.z, rng)


def _draw_fan(surface: pygame.Surface, proj: IsoProjection, spot: Point, z: float,
              rng: random.Random) -> None:
    """A seated fan: a shirt and a head, dimmed."""
    shirt = _shade(rng.choice(CROWD_SHIRTS), CROWD_DIM)
    skin = _shade(rng.choice(CROWD_SKIN), CROWD_DIM)
    x, y = proj.to_screen(spot, z + 1.3)
    body = pygame.Rect(0, 0, 1.2 * proj.scale, 1.5 * proj.scale)
    body.center = (round(x), round(y))
    pygame.draw.ellipse(surface, shirt, body)
    hx, hy = proj.to_screen(spot, z + 2.45)
    pygame.draw.circle(surface, skin, (hx, hy), 0.36 * proj.scale)


def _build(scale: float) -> tuple[pygame.Surface, IsoProjection]:
    big = IsoProjection(scale * SUPERSAMPLE, 0.0, 0.0)
    box = _bounds(big)
    big = IsoProjection(big.scale, -box.x, -box.y)
    surface = pygame.Surface(box.size)
    _paint(surface, big)
    small = pygame.transform.smoothscale(surface, (box.w // SUPERSAMPLE, box.h // SUPERSAMPLE))
    return small, IsoProjection(scale, big.origin_x / SUPERSAMPLE, big.origin_y / SUPERSAMPLE)


def draw_floor(surface: pygame.Surface, proj: IsoProjection) -> None:
    """Blit the floor for `proj`'s scale (drawn on first use) where `proj` puts it."""
    if proj.scale not in _cache:
        if len(_cache) > 4:  # a handful of zoom levels at most; tests use a couple
            _cache.clear()
        _cache[proj.scale] = _build(proj.scale)
    floor, ref = _cache[proj.scale]
    surface.blit(floor, (round(proj.origin_x - ref.origin_x), round(proj.origin_y - ref.origin_y)))
