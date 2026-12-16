"""pygame drawing of the court, players and ball. Reads state, never changes it."""

import math
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from functools import partial

import pygame

from rogue_ball import court
from rogue_ball.court import Point
from rogue_ball.options import Option
from rogue_ball.render.elevation import RIM_HEIGHT, ball_height, net_stretch
from rogue_ball.render.iso import IsoProjection
from rogue_ball.sim.facing import wrap_angle
from rogue_ball.sim.shot_clock import remaining
from rogue_ball.sim.state import BallHeld, GameState, Player, Team, ball_position
from rogue_ball.sim.step import TICK_HZ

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
SHADOW = (150, 118, 82)
STANCHION = (70, 72, 80)
BOARD_GLASS = (235, 240, 245, 90)  # translucent: you can see play behind it

# hoop geometry, feet (heights from the floor)
RIM_RADIUS = 0.75
BOARD_BEHIND_RIM = 1.25  # backboard plane behind the rim centre
BOARD_HALF_WIDTH = 3.0
BOARD_BOTTOM, BOARD_TOP = 9.5, 13.0
STANCHION_BEHIND = 3.0  # stanchion base behind the baseline
ARM_HEIGHT = 12.5
NET_DROP = 1.5
NET_PULL = 0.6  # extra drop of the net, as a share of NET_DROP, at full stretch
NET_SQUEEZE = 0.25  # the net's bottom narrows by this share of the rim radius

LINE_HEIGHT = 20
OPTIONS_LEFT = 12
OPTIONS_ABOVE_BOTTOM = 34  # the panel's last line ends this far above the window's bottom, over the hint
FEED_TOP_LEFT = (860, 10)  # above the court's top-right edge


@dataclass(frozen=True)
class Hud:
    """Text the app wants on screen besides the game itself."""

    options: Sequence[Option] = ()
    title: str = "on ball"  # heading above the options
    queued: Sequence[str] = ()
    feed: Sequence[str] = ()  # oldest first
    hint: str = ""
    callouts: Mapping[str, str] = field(default_factory=dict)  # player id -> what he's doing
    coach: Sequence[str] = ()  # the other coach's calls, under the score


def _clock(state: GameState) -> str:
    """The shot clock as an arena shows it: whole seconds, rounded up; "-" while off."""
    left = remaining(state, TICK_HZ)
    return "-" if left is None else str(math.ceil(left))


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
    # the rim's shadow on the floor, straight below the raised hoop
    pygame.draw.polygon(surface, SHADOW, [proj.to_screen(p) for p in _arc(rim, RIM_RADIUS, 0, 2 * math.pi, 16)])


def _toward(rim: Point) -> float:
    """+1 if this rim's court runs toward +x (the left rim), else -1."""
    return 1.0 if rim.x < court.HALF_LENGTH else -1.0


def _hoop_base(rim: Point) -> Point:
    """Floor point of the stanchion behind the baseline."""
    return Point(rim.x - (court.RIM_FROM_BASELINE + STANCHION_BEHIND) * _toward(rim), rim.y)


def _draw_hoop(surface, proj: IsoProjection, rim: Point, stretch: float = 0.0) -> None:
    """Stanchion, backboard, rim and net, raised to their real heights. `stretch` (0..1)
    pulls the net down and in as a make drops through it."""
    toward = _toward(rim)
    board_x = rim.x - BOARD_BEHIND_RIM * toward
    base = _hoop_base(rim)
    width = max(2, round(0.4 * proj.scale))
    pygame.draw.line(surface, STANCHION, proj.to_screen(base), proj.to_screen(base, ARM_HEIGHT), width)
    pygame.draw.line(surface, STANCHION, proj.to_screen(base, ARM_HEIGHT),
                     proj.to_screen(Point(board_x, rim.y), BOARD_BOTTOM + 1.0), width)

    def board_quad(half: float, bottom: float, top: float) -> list[tuple[float, float]]:
        lo, hi = Point(board_x, rim.y - half), Point(board_x, rim.y + half)
        return [proj.to_screen(lo, bottom), proj.to_screen(hi, bottom),
                proj.to_screen(hi, top), proj.to_screen(lo, top)]

    outline = board_quad(BOARD_HALF_WIDTH, BOARD_BOTTOM, BOARD_TOP)
    xs, ys = [x for x, _ in outline], [y for _, y in outline]
    glass = pygame.Surface((max(xs) - min(xs) + 1, max(ys) - min(ys) + 1), pygame.SRCALPHA)
    pygame.draw.polygon(glass, BOARD_GLASS, [(x - min(xs), y - min(ys)) for x, y in outline])
    surface.blit(glass, (min(xs), min(ys)))
    pygame.draw.polygon(surface, LINE, outline, 2)
    pygame.draw.polygon(surface, LINE, board_quad(1.0, RIM_HEIGHT, RIM_HEIGHT + 1.5), 2)
    pygame.draw.line(surface, RIM, proj.to_screen(Point(board_x, rim.y), RIM_HEIGHT),
                     proj.to_screen(Point(rim.x - RIM_RADIUS * toward, rim.y), RIM_HEIGHT), 2)
    ring = _arc(rim, RIM_RADIUS, 0, 2 * math.pi, 16)
    bottom = _arc(rim, RIM_RADIUS * (0.6 - NET_SQUEEZE * stretch), 0, 2 * math.pi, 16)
    drop = NET_DROP * (1.0 + NET_PULL * stretch)
    for top_p, low_p in zip(ring[::2], bottom[::2], strict=True):
        pygame.draw.line(surface, LINE, proj.to_screen(top_p, RIM_HEIGHT),
                         proj.to_screen(low_p, RIM_HEIGHT - drop), 1)
    pygame.draw.lines(surface, RIM, True, [proj.to_screen(p, RIM_HEIGHT) for p in ring], 3)


def _draw_ball(surface, proj: IsoProjection, floor: Point, height: float) -> None:
    r = BALL_RADIUS_FT * proj.scale
    bx, by = proj.to_screen(floor, height)
    pygame.draw.circle(surface, BALL, (bx, by), r)
    pygame.draw.circle(surface, BALL_OUTLINE, (bx, by), r, 1)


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


def _draw_label(surface, proj, font, prev: Player, cur: Player, alpha: float,
                callout: str | None = None):
    sx, sy = proj.to_screen(_player_pos(prev, cur, alpha))
    left = sx + cur.body.radius * SPRITE_SCALE * proj.scale + 6
    label = font.render(cur.id.split("-")[1], True, TEXT)
    surface.blit(label, label.get_rect(midleft=(left, sy)))
    if callout:
        words = font.render(callout, True, KEY_TEXT)
        surface.blit(words, words.get_rect(topleft=(left, sy + label.get_height() / 2)))


def options_top(window_height: int, hud: Hud) -> int:
    """Screen y of the options panel's first line: the panel grows upward from just above
    the hint line, so a longer list never runs off the window."""
    lines = (len(hud.options) + 1 if hud.options else 0) + len(hud.queued)
    return window_height - OPTIONS_ABOVE_BOTTOM - lines * LINE_HEIGHT


def _draw_options(surface, font, hud: Hud) -> None:
    x, y = OPTIONS_LEFT, options_top(surface.get_height(), hud)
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


def _ball_depth(proj: IsoProjection, floor: Point, depth: float) -> float:
    """A ball at a rim (going in, dropping through the net) is drawn over that hoop: the
    stanchion stands nearer the viewer than the rim at one end and would hide it."""
    for rim in (court.LEFT_RIM, court.RIGHT_RIM):
        if floor.distance_to(rim) <= RIM_RADIUS + BALL_RADIUS_FT:
            return max(depth, proj.to_screen(_hoop_base(rim))[1] + 0.5)
    return depth


def draw_frame(surface: pygame.Surface, proj: IsoProjection, font: pygame.font.Font,
               prev: GameState, cur: GameState, alpha: float, paused: bool,
               hud: Hud = Hud()) -> None:
    """Draw `cur`, interpolated from `prev` by `alpha` in [0, 1)."""
    surface.fill(BACKGROUND)
    draw_court(surface, proj)
    holder = cur.ball.holder if isinstance(cur.ball, BallHeld) else None
    pairs = list(zip(prev.players, cur.players, strict=True))
    # (depth, draw): farther things (smaller screen y of their floor point) first
    items = [(proj.to_screen(_player_pos(p, c, alpha))[1],
              partial(_draw_player, surface, proj, p, c, alpha, c.id == holder)) for p, c in pairs]
    items += [(proj.to_screen(_hoop_base(rim))[1],
               partial(_draw_hoop, surface, proj, rim, net_stretch(cur, rim)))
              for rim in (court.LEFT_RIM, court.RIGHT_RIM)]
    if holder is None:
        floor = _lerp(ball_position(prev), ball_position(cur), alpha)
        height = ball_height(prev) + (ball_height(cur) - ball_height(prev)) * alpha
        bx, by = proj.to_screen(floor)
        r = BALL_RADIUS_FT * proj.scale
        pygame.draw.ellipse(surface, SHADOW, (bx - r, by - r / 2, 2 * r, r))
        items.append((_ball_depth(proj, floor, by), partial(_draw_ball, surface, proj, floor, height)))
    for _, draw in sorted(items, key=lambda item: item[0]):
        draw()
    for p, c in pairs:  # labels last so no sprite covers them
        _draw_label(surface, proj, font, p, c, alpha, hud.callouts.get(c.id))
    hint = font.render(hud.hint, True, DIM_TEXT)
    surface.blit(hint, hint.get_rect(bottomleft=(12, surface.get_height() - 10)))
    _draw_options(surface, font, hud)
    _draw_feed(surface, font, hud)
    score = font.render(f"HOME {cur.score.home}   AWAY {cur.score.away}   "
                        f"possession {cur.possession}   shot clock {_clock(cur)}", True, TEXT)
    surface.blit(score, (12, 10))
    for i, line in enumerate(hud.coach):
        colour = TEXT if i == 0 else DIM_TEXT
        surface.blit(font.render(line, True, colour), (12, 10 + (i + 1.5) * LINE_HEIGHT))
    if paused:
        text = font.render("PAUSED", True, TEXT)
        surface.blit(text, text.get_rect(midtop=(surface.get_width() / 2, 12)))
