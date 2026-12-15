"""pygame drawing of the court, players and ball. Reads state, never changes it."""

import math
from collections.abc import Sequence
from dataclasses import dataclass

import pygame

from rogue_ball import court
from rogue_ball.court import Point
from rogue_ball.options import Option
from rogue_ball.render.iso import IsoProjection
from rogue_ball.sim.facing import wrap_angle
from rogue_ball.sim.state import BallHeld, GameState, Player, Team, ball_position

BACKGROUND = (24, 26, 31)
FLOOR = (196, 160, 112)
LINE = (245, 240, 228)
RIM = (230, 90, 40)
BALL = (215, 105, 30)
BALL_OUTLINE = (40, 25, 15)
TEXT = (235, 235, 235)
DIM_TEXT = (150, 152, 160)
KEY_TEXT = (250, 200, 90)
TEAM_COLOURS = {Team.HOME: (200, 60, 60), Team.AWAY: (55, 95, 190)}

SPRITE_SCALE = 1.3  # sprite radius / body radius: an average body draws 1.3 ft wide
FACING_LENGTH_FT = 3.6
FACING_HALF_WIDTH = 0.55  # radians either side of heading at the wedge base
BALL_RADIUS_FT = 0.6

LINE_HEIGHT = 20
OPTIONS_TOP_LEFT = (12, 470)  # below the court's left edge
FEED_TOP_LEFT = (860, 10)  # above the court's top-right edge


@dataclass(frozen=True)
class Hud:
    """Text the app wants on screen besides the game itself."""

    options: Sequence[Option] = ()
    title: str = "on ball"  # heading above the options
    queued: Sequence[str] = ()
    feed: Sequence[str] = ()  # oldest first
    hint: str = ""


def _arc(centre: Point, radius: float, start: float, end: float, n: int = 48) -> list[Point]:
    return [Point(centre.x + radius * math.cos(start + (end - start) * i / n),
                  centre.y + radius * math.sin(start + (end - start) * i / n))
            for i in range(n + 1)]


def _polyline(surface, proj: IsoProjection, pts: list[Point], closed=False, width=2):
    pygame.draw.lines(surface, LINE, closed, [proj.to_screen(p) for p in pts], width)


def _court_end(surface, proj: IsoProjection, rim: Point) -> None:
    toward = 1.0 if rim.x < court.HALF_LENGTH else -1.0
    baseline = rim.x - court.RIM_FROM_BASELINE * toward
    ft_x = baseline + court.FREE_THROW_LINE_FROM_BASELINE * toward
    lane_lo, lane_hi = rim.y - court.LANE_WIDTH / 2, rim.y + court.LANE_WIDTH / 2
    _polyline(surface, proj, [Point(baseline, lane_lo), Point(ft_x, lane_lo),
                              Point(ft_x, lane_hi), Point(baseline, lane_hi)])
    facing_center = 0.0 if toward > 0 else math.pi
    _polyline(surface, proj, _arc(Point(ft_x, rim.y), 6.0, facing_center - math.pi / 2,
                                  facing_center + math.pi / 2))
    # three-point line: straight corners joined by the arc
    corner_x = rim.x + court.CORNER_THREE_ALONG * toward
    half_angle = math.atan2(court.CORNER_THREE_DISTANCE, court.CORNER_THREE_ALONG)
    arc = _arc(rim, court.THREE_POINT_RADIUS, facing_center - half_angle * toward,
               facing_center + half_angle * toward)
    lo, hi = rim.y - court.CORNER_THREE_DISTANCE, rim.y + court.CORNER_THREE_DISTANCE
    _polyline(surface, proj, [Point(baseline, lo), Point(corner_x, lo)] + arc
              + [Point(corner_x, hi), Point(baseline, hi)])
    _polyline(surface, proj, _arc(rim, court.RESTRICTED_AREA_RADIUS, facing_center - math.pi / 2,
                                  facing_center + math.pi / 2))
    board_x = rim.x - 1.25 * toward
    _polyline(surface, proj, [Point(board_x, rim.y - 3), Point(board_x, rim.y + 3)], width=3)
    pygame.draw.lines(surface, RIM, True,
                      [proj.to_screen(p) for p in _arc(rim, 0.75, 0, 2 * math.pi, 16)], 2)


def draw_court(surface: pygame.Surface, proj: IsoProjection) -> None:
    corners = [Point(0, 0), Point(court.LENGTH, 0), Point(court.LENGTH, court.WIDTH),
               Point(0, court.WIDTH)]
    pygame.draw.polygon(surface, FLOOR, [proj.to_screen(p) for p in corners])
    _polyline(surface, proj, corners, closed=True, width=3)
    _polyline(surface, proj, [Point(court.HALF_LENGTH, 0), Point(court.HALF_LENGTH, court.WIDTH)])
    _polyline(surface, proj, _arc(Point(court.HALF_LENGTH, court.WIDTH / 2),
                                  court.CENTER_CIRCLE_RADIUS, 0, 2 * math.pi), closed=True)
    _court_end(surface, proj, court.LEFT_RIM)
    _court_end(surface, proj, court.RIGHT_RIM)


def _lerp(a: Point, b: Point, t: float) -> Point:
    return Point(a.x + (b.x - a.x) * t, a.y + (b.y - a.y) * t)


def _offset(p: Point, angle: float, dist: float) -> Point:
    return Point(p.x + dist * math.cos(angle), p.y + dist * math.sin(angle))


def _player_pos(prev: Player, cur: Player, alpha: float) -> Point:
    return _lerp(prev.position, cur.position, alpha)


def _draw_player(surface, proj, prev: Player, cur: Player, alpha: float, has_ball: bool):
    pos = _player_pos(prev, cur, alpha)
    heading = prev.heading + wrap_angle(cur.heading - prev.heading) * alpha
    colour = TEAM_COLOURS[cur.team]
    radius_ft = cur.body.radius * SPRITE_SCALE
    radius_px = radius_ft * proj.scale
    centre = proj.to_screen(pos)
    wedge = [proj.to_screen(_offset(pos, heading, FACING_LENGTH_FT)),
             proj.to_screen(_offset(pos, heading + FACING_HALF_WIDTH, radius_ft * 0.9)),
             proj.to_screen(_offset(pos, heading - FACING_HALF_WIDTH, radius_ft * 0.9))]
    pygame.draw.polygon(surface, LINE, wedge)
    pygame.draw.circle(surface, colour, centre, radius_px)
    if has_ball:
        pygame.draw.circle(surface, LINE, centre, radius_px + 3, 2)


def _draw_label(surface, proj, font, prev: Player, cur: Player, alpha: float):
    sx, sy = proj.to_screen(_player_pos(prev, cur, alpha))
    label = font.render(cur.id.split("-")[1], True, TEXT)
    surface.blit(label, label.get_rect(midleft=(sx + cur.body.radius * SPRITE_SCALE * proj.scale + 6, sy)))


def _draw_options(surface, font, hud: Hud) -> None:
    x, y = OPTIONS_TOP_LEFT
    if hud.options:
        surface.blit(font.render(hud.title, True, DIM_TEXT), (x, y))
        keys = [font.render(option.key.upper(), True, KEY_TEXT) for option in hud.options]
        label_x = x + max(28, max(k.get_width() for k in keys) + 12)  # keys can be "W/E/R/T"
        for i, (key, option) in enumerate(zip(keys, hud.options, strict=True), start=1):
            surface.blit(key, (x, y + i * LINE_HEIGHT))
            surface.blit(font.render(option.label, True, TEXT), (label_x, y + i * LINE_HEIGHT))
        y += (len(hud.options) + 1) * LINE_HEIGHT
    for i, text in enumerate(hud.queued):
        surface.blit(font.render(f"queued: {text}", True, KEY_TEXT), (x, y + i * LINE_HEIGHT))


def _draw_feed(surface, font, hud: Hud) -> None:
    x, y = FEED_TOP_LEFT
    for i, line in enumerate(hud.feed):
        colour = TEXT if i == len(hud.feed) - 1 else DIM_TEXT
        surface.blit(font.render(line, True, colour), (x, y + i * LINE_HEIGHT))


def draw_frame(surface: pygame.Surface, proj: IsoProjection, font: pygame.font.Font,
               prev: GameState, cur: GameState, alpha: float, paused: bool,
               hud: Hud = Hud()) -> None:
    """Draw `cur`, interpolated from `prev` by `alpha` in [0, 1)."""
    surface.fill(BACKGROUND)
    draw_court(surface, proj)
    holder = cur.ball.holder if isinstance(cur.ball, BallHeld) else None
    # draw far players first so nearer ones overlap them
    pairs = sorted(zip(prev.players, cur.players), key=lambda pc: proj.to_screen(pc[1].position)[1])
    for p, c in pairs:
        _draw_player(surface, proj, p, c, alpha, c.id == holder)
    for p, c in pairs:  # labels last so no sprite covers them
        _draw_label(surface, proj, font, p, c, alpha)
    ball = _lerp(ball_position(prev), ball_position(cur), alpha)
    if holder is None:
        bx, by = proj.to_screen(ball)
        pygame.draw.circle(surface, BALL, (bx, by), BALL_RADIUS_FT * proj.scale)
        pygame.draw.circle(surface, BALL_OUTLINE, (bx, by), BALL_RADIUS_FT * proj.scale, 1)
    hint = font.render(hud.hint, True, DIM_TEXT)
    surface.blit(hint, hint.get_rect(bottomleft=(12, surface.get_height() - 10)))
    _draw_options(surface, font, hud)
    _draw_feed(surface, font, hud)
    score = font.render(f"HOME {cur.score.home}   AWAY {cur.score.away}   "
                        f"possession {cur.possession}", True, TEXT)
    surface.blit(score, (12, 10))
    if paused:
        text = font.render("PAUSED", True, TEXT)
        surface.blit(text, text.get_rect(midtop=(surface.get_width() / 2, 12)))
