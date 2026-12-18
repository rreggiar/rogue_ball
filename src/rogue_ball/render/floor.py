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
from rogue_ball.render import markings
from rogue_ball.render.iso import IsoProjection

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

_cache: dict[float, tuple[pygame.Surface, IsoProjection]] = {}


def _bounds(proj: IsoProjection) -> pygame.Rect:
    pts = [proj.to_screen(p) for p in markings.apron()]
    xs, ys = [x for x, _ in pts], [y for _, y in pts]
    return pygame.Rect(int(min(xs)) - 2, int(min(ys)) - 2,
                       int(max(xs) - min(xs)) + 4, int(max(ys) - min(ys)) + 4)


def _shade(colour: tuple[int, int, int], k: float) -> tuple[int, ...]:
    return tuple(min(255, round(c * k)) for c in colour)


def _paint(surface: pygame.Surface, proj: IsoProjection) -> None:
    def poly(pts, colour):
        pygame.draw.polygon(surface, colour, [proj.to_screen(p) for p in pts])

    surface.fill(BACKGROUND)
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
