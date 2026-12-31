"""pygame drawing of the court, players and ball. Reads state, never changes it."""

import itertools
import math
import zlib
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from functools import partial

import pygame

from rogue_ball import court
from rogue_ball.box_score import TeamBox
from rogue_ball.court import Point
from rogue_ball.fastcopy import replace
from rogue_ball.options import Option
from rogue_ball.ratings import Table
from rogue_ball.render.box_score import draw_box_score
from rogue_ball.render.clock_hud import BOX, TOP, draw_game_clock, draw_shot_clock
from rogue_ball.render.dunk import dunk_floor, facing_rim, slam_ball
from rogue_ball.render.effects import (
    AND_ONE_SECONDS,
    AT_RIM_SECONDS,
    GATHER_SECONDS,
    POP_RISE_FT,
    POP_SECONDS,
    RING_SECONDS,
    Effects,
    clank,
    clank_flash,
    fade,
    make_flash,
    slam_shake,
    stamp_scale,
)
from rogue_ball.render.elevation import RIM_HEIGHT, ball_floor, ball_height, net_stretch
from rogue_ball.render.figure import (
    DRIBBLE_SECONDS,
    NO_LEAN,
    Arms,
    Figure,
    Joint,
    ball_hand,
    dribble_bounce,
    figure,
    raise_arms,
    stride_amount,
)
from rogue_ball.render.floor import BACKGROUND, WOOD, draw_floor
from rogue_ball.render.iso import IsoProjection, box_faces
from rogue_ball.render.motion import gait, jump_pose, set_shot_pose
from rogue_ball.render.passes import flight_point, pass_point, pass_progress, shown_ball
from rogue_ball.render.ratings import draw_ratings
from rogue_ball.render.referees import (
    REF_HEIGHT,
    Call,
    Signal,
    call_seconds,
    ref_floor,
    signal_arms,
    signal_at,
)
from rogue_ball.render.scoreboard import Bug, draw_bug, panel
from rogue_ball.render.text import Typeface, typeface
from rogue_ball.sim.facing import wrap_angle
from rogue_ball.sim.shot_clock import SHOT_CLOCK_SECONDS
from rogue_ball.sim.state import (
    Ball,
    BallFreeThrow,
    BallHeld,
    BallInFlight,
    BallShot,
    GameState,
    Player,
    Ref,
    Team,
    ball_position,
)
from rogue_ball.sim.step import TICK_HZ
from rogue_ball.sim.three_seconds import lane_seconds

FLOOR = WOOD
LINE = (245, 240, 228)
RIM = (230, 90, 40)
BALL = (215, 105, 30)
BALL_OUTLINE = (40, 25, 15)
TEXT = (235, 235, 235)
DIM_TEXT = (150, 152, 160)
KEY_TEXT = (250, 200, 90)
LANE_TEXT = (240, 60, 45)  # a man's three-second count, shown from LANE_SHOWN seconds
LANE_SHOWN = 1.0
TEAM_COLOURS = {Team.HOME: (200, 60, 60), Team.AWAY: (55, 95, 190)}

SPRITE_SCALE = 1.0  # floor-disc radius / body radius: the disc is the body the sim pushes
# apart (contact.py), so two men in contact draw touching discs (it was 1.3: they overlapped)
OUTLINE = (30, 28, 32)  # behind every limb, so figures read on the floor and each other
FAR_SHADE = 0.7  # the far arm and leg are this much darker
LIMB_FT = 0.2  # limb thickness
SKIN_TONES = ((92, 60, 42), (128, 86, 58), (170, 120, 86), (214, 168, 130))
HAIR = (34, 26, 22)
HAIR_BACK = 1.0  # head radii the hair sits toward the back of the head, as the view sees it ...
HAIR_UP = 0.35  # ... and up: it covers the top of the head, the face shows the way he looks
SHORTS_SHADE = 0.72  # shorts are the jersey colour, darker
SHORTS_LENGTH = 0.6  # of the way from hip to knee
SHOE = (238, 238, 240)
REF_SHIRT = (232, 232, 228)
REF_STRIPE = (26, 26, 28)
REF_STRIPES = 4  # black stripes down the shirt
REF_TROUSERS = (30, 30, 34)
REF_SKIN = (150, 104, 74)
REF_RADIUS_FT = 1.0  # his shadow
CALL_TEXT = (255, 214, 90)
CALL_SIZE = 22
CALL_ABOVE_FT = 1.6  # the call's label sits this far over his head
BURST = (255, 255, 255)  # the whistle's lines around his head
NUMBER_FT = 1.45  # jersey number height, as a font size in feet of court
NUMBER_MIN_SIZE = 13
NUMBER_UP = 0.55  # the number sits this share of the way from hips to neck
WIDE_FROM = 0.3  # a defender this deep in his crouch holds his arms out
RECEIVER_READY = 0.5  # share of a pass's flight after which the receiver shows his hands
BALL_SPIN = 9.0  # radians per second the seam turns
TRAIL_DOTS = 5  # a shot's trail: this many dots behind the ball ...
TRAIL_GAP_TICKS = 0.6  # ... this far apart in time
POP_SIZE = 40  # font size of a basket's "+2"
POP_ABOVE_FT = 2.0  # it starts this far over the rim and rises effects.POP_RISE_FT
AND_ONE_SIZE = 64  # font size of an and-1's "AND-1" ...
AND_ONE_INK = (255, 214, 90)  # ... gold, edged dark, on a plate in the scorer's colour ...
AND_ONE_TILT = 6.0  # ... tilted this many degrees ...
AND_ONE_BELOW = 14  # ... hanging this many pixels under the clocks
WHO_SIZE = 22  # the scorer under it
RINGS = 3  # an and-1's rings from the rim ...
RING_FT = 6.0  # ... the widest grows to this radius
FACING_LENGTH_FT = 3.6
FACING_HALF_WIDTH = 0.55  # radians either side of heading at the wedge base
BALL_RADIUS_FT = 0.39  # a 29.5 in ball (NBA Rule 2): 9.4 in across, true size against the 18 in
# rim; its dark outline (BALL_OUTLINE) keeps it visible on the wood at full-window scale
SHADOW = (150, 118, 82)  # the solid spot under each rim
SHADOW_ALPHA = 110  # the middle of a soft shadow on the floor, at height 0
SHADOW_SPREAD = 0.08  # a shadow widens by this share per foot its caster is off the floor
SHADOW_RINGS = 8
BALL_SHADE = 0.72  # the ball's unlit side
WEDGE_ALPHA = 150  # the facing wedge is see-through
_shadows: dict[tuple[int, int, int], pygame.Surface] = {}
STANCHION = (96, 100, 110)
PADDING = (62, 70, 92)  # the stanchion's base and post pads, the board's bottom edge
NET = (232, 232, 236)
BOARD_GLASS = (235, 240, 245, 90)  # translucent: you can see play behind it

# hoop geometry, feet (heights from the floor)
RIM_RADIUS = 0.75
BOARD_BEHIND_RIM = court.RIM_FROM_BASELINE - court.BACKBOARD_FROM_BASELINE  # 1.25 ft
BOARD_HALF_WIDTH = 3.0
BOARD_BOTTOM, BOARD_TOP = 9.5, 13.0
STANCHION_BEHIND = 6.0  # the post behind the baseline, on the apron
BASE_DEPTH, BASE_HALF_WIDTH, BASE_HEIGHT = 4.0, 2.5, 3.0  # the padded base around it
POST_FT = 0.7  # the post's thickness
POST_PAD_TOP = 6.5  # the post is padded up to here
ARM_HEIGHT = 12.5
ARM_DEPTH = 1.5  # between the arm's two beams
BOARD_PAD = 0.15  # the padding along the board's bottom edge, above and below it
NET_DROP = 1.5
NET_ROWS = 4
NET_STRANDS = 12
NET_PULL = 0.6  # extra drop of the net, as a share of NET_DROP, at full stretch
NET_SQUEEZE = 0.25  # the net's bottom narrows by this share of the rim radius
NET_LAG = 0.4  # on a shaken rim the net's bottom moves this share as far
GLOW = (255, 225, 120)  # a make lights the rim
HALO_GROWTH = 1.5  # the make's halo spreads to this many rim radii beyond the rim
SPARK_FT = 1.2  # a miss's rays reach this far
SPARK_RAYS = 7

LINE_HEIGHT = 20
OPTIONS_LEFT = 12
OPTIONS_ABOVE_BOTTOM = 34  # the panel's last line ends this far above the window's bottom, over the hint
FEED_TOP = 10  # the feed hangs from the window's top-right corner (`feed_left`)
FEED_MARGIN = 5  # between its panel and the window's right edge
PANEL_PAD = 5  # a HUD panel reaches this far past its text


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
    pause_hint: str = ""  # after "PAUSED"
    ratings: Table | None = None  # the ratings overview, drawn over the court (rogue_ball/ratings.py)
    ratings_legend: str = ""  # its footer
    box_score: tuple[TeamBox, ...] = ()  # drawn bottom-right when given (rogue_ball/box_score.py)
    confirm: str = ""  # a question drawn in the middle of the screen (rogue_ball/quit_confirm.py)


def _clock_left(state: GameState, now: float) -> float | None:
    """Seconds on the shot clock at visual tick `now`, or None while it is off. Drawing
    lags the sim by up to a tick, so a fresh clock is held at its full length."""
    if state.shot_clock_ends is None:
        return None
    return min(max(0.0, (state.shot_clock_ends - now) / TICK_HZ), SHOT_CLOCK_SECONDS)


def _game_left(state: GameState, now: float) -> float:
    """Seconds left in the period at visual tick `now` (0 without a game clock). Drawing
    lags the sim by up to a tick: a running clock shows the time it had at `now`; a
    stopped one (sim/periods.py) shows what it stopped at."""
    game = state.game
    if game is None or game.final:
        return 0.0
    behind = max(0.0, state.tick - now) if game.running else 0.0
    return max(0.0, (game.left + behind) / TICK_HZ)


def _arc(centre: Point, radius: float, start: float, end: float, n: int = 48) -> list[Point]:
    return [Point(centre.x + radius * math.cos(start + (end - start) * i / n),
                  centre.y + radius * math.sin(start + (end - start) * i / n))
            for i in range(n + 1)]


def _rim_marker(surface, proj: IsoProjection, rim: Point) -> None:
    """The rim's shadow on the floor, straight below the raised hoop."""
    pygame.draw.polygon(surface, SHADOW, [proj.to_screen(p) for p in _arc(rim, RIM_RADIUS, 0, 2 * math.pi, 16)])


def _toward(rim: Point) -> float:
    """+1 if this rim's court runs toward +x (the left rim), else -1."""
    return 1.0 if rim.x < court.HALF_LENGTH else -1.0


def _hoop_base(rim: Point) -> Point:
    """Floor point of the stanchion behind the baseline."""
    return Point(rim.x - (court.RIM_FROM_BASELINE + STANCHION_BEHIND) * _toward(rim), rim.y)


def _draw_box(surface, proj: IsoProjection, faces: dict, colour) -> None:
    """A solid box: its sides shaded darker than its lit top."""
    for name, k in (("side", 0.62), ("end", 0.8), ("top", 1.0)):
        pygame.draw.polygon(surface, _shade(colour, k), [proj.to_screen(p, z) for p, z in faces[name]])


def _draw_stanchion(surface, proj: IsoProjection, rim: Point, board_x: float) -> None:
    """The padded base on the apron, the post rising from it and the arm out to the board."""
    toward, base = _toward(rim), _hoop_base(rim)
    bx, by = base.x, base.y
    half, post = BASE_DEPTH / 2, POST_FT / 2
    _draw_box(surface, proj, box_faces(bx - half, bx + half, by - BASE_HALF_WIDTH,
                                       by + BASE_HALF_WIDTH, 0.0, BASE_HEIGHT), PADDING)
    _draw_box(surface, proj, box_faces(bx - post, bx + post, by - post, by + post, BASE_HEIGHT,
                                       ARM_HEIGHT), STANCHION)
    _draw_box(surface, proj, box_faces(bx - 2 * post, bx + 2 * post, by - 2 * post, by + 2 * post,
                                       BASE_HEIGHT, POST_PAD_TOP), PADDING)
    width = max(2, round(0.3 * proj.scale))
    back = Point(board_x - 0.3 * toward, rim.y)
    top, low = (proj.to_screen(base, ARM_HEIGHT), proj.to_screen(base, ARM_HEIGHT - ARM_DEPTH))
    board_top, board_low = (proj.to_screen(back, BOARD_BOTTOM + ARM_DEPTH + 0.5),
                            proj.to_screen(back, BOARD_BOTTOM + 0.5))
    for a, b in ((top, board_top), (low, board_low), (low, board_top)):  # two beams, a brace
        pygame.draw.line(surface, STANCHION, a, b, width)


def _draw_hoop(surface, proj: IsoProjection, rim: Point, stretch: float = 0.0,
               shake: float = 0.0, glow: float = 0.0, spark: float = 0.0) -> None:
    """Stanchion, backboard, rim and net, raised to their real heights. `stretch` (0..1)
    pulls the net down and in as a make drops through it, and `glow` (0..1) lights the rim
    for it; `shake` (feet) knocks the rim and net sideways off a miss, and `spark` (0..1)
    flashes where it hit. The net hangs below the rim on screen, so the rim goes over it."""
    toward = _toward(rim)
    board_x = rim.x - BOARD_BEHIND_RIM * toward
    _draw_stanchion(surface, proj, rim, board_x)

    def board_quad(half: float, bottom: float, top: float) -> list[tuple[float, float]]:
        lo, hi = Point(board_x, rim.y - half), Point(board_x, rim.y + half)
        return [proj.to_screen(lo, bottom), proj.to_screen(hi, bottom),
                proj.to_screen(hi, top), proj.to_screen(lo, top)]

    outline = board_quad(BOARD_HALF_WIDTH, BOARD_BOTTOM, BOARD_TOP)
    xs, ys = [x for x, _ in outline], [y for _, y in outline]
    glass = pygame.Surface((max(xs) - min(xs) + 1, max(ys) - min(ys) + 1), pygame.SRCALPHA)
    pygame.draw.polygon(glass, BOARD_GLASS, [(x - min(xs), y - min(ys)) for x, y in outline])
    surface.blit(glass, (min(xs), min(ys)))
    pygame.draw.polygon(surface, LINE, outline, max(2, round(0.15 * proj.scale)))
    pygame.draw.polygon(surface, LINE, board_quad(1.0, RIM_HEIGHT, RIM_HEIGHT + 1.5), 2)
    pygame.draw.polygon(surface, PADDING, board_quad(BOARD_HALF_WIDTH, BOARD_BOTTOM - BOARD_PAD,
                                                     BOARD_BOTTOM + BOARD_PAD))
    pygame.draw.line(surface, RIM, proj.to_screen(Point(board_x, rim.y), RIM_HEIGHT),
                     proj.to_screen(Point(rim.x - RIM_RADIUS * toward, rim.y), RIM_HEIGHT), 3)
    centre = Point(rim.x, rim.y + shake)
    ring = _arc(centre, RIM_RADIUS, 0, 2 * math.pi, 24)
    on_screen = [proj.to_screen(p, RIM_HEIGHT) for p in ring]
    if glow > 0.0:
        halo = _arc(centre, RIM_RADIUS * (1.0 + HALO_GROWTH * (1.0 - glow)), 0, 2 * math.pi, 16)
        pygame.draw.lines(surface, GLOW, True, [proj.to_screen(p, RIM_HEIGHT) for p in halo], 2)
        pygame.draw.lines(surface, GLOW, True, on_screen, 3 + round(4 * glow))
    _draw_net(surface, proj, rim, shake, stretch)
    pygame.draw.lines(surface, RIM, True, on_screen, 3)
    if spark > 0.0:
        _draw_spark(surface, proj, Point(rim.x + RIM_RADIUS * toward, rim.y + shake), spark)


def _draw_net(surface, proj: IsoProjection, rim: Point, shake: float, stretch: float) -> None:
    """A diamond mesh: NET_ROWS rings narrowing and trailing the rim's shake as they drop,
    each turned half a strand from the one above, every knot tied to the two below it."""
    drop = NET_DROP * (1.0 + NET_PULL * stretch)
    bottom_r = RIM_RADIUS * (0.6 - NET_SQUEEZE * stretch)
    rings = []
    for k in range(NET_ROWS + 1):
        f = k / NET_ROWS
        centre = Point(rim.x, rim.y + shake * (1.0 - (1.0 - NET_LAG) * f))
        radius = RIM_RADIUS + (bottom_r - RIM_RADIUS) * f
        turn = math.pi / NET_STRANDS * k
        rings.append([proj.to_screen(Point(centre.x + radius * math.cos(a + turn),
                                           centre.y + radius * math.sin(a + turn)),
                                     RIM_HEIGHT - drop * f)
                      for a in (2 * math.pi * i / NET_STRANDS for i in range(NET_STRANDS))])
    for upper, lower in itertools.pairwise(rings):
        for i, knot in enumerate(upper):
            for j in (i - 1, i):
                pygame.draw.line(surface, NET, knot, lower[j % NET_STRANDS], 1)


def _draw_spark(surface, proj: IsoProjection, at: Point, left: float) -> None:
    """Short white rays bursting from the front of the rim, growing as they fade."""
    x, y = proj.to_screen(at, RIM_HEIGHT)
    inner, outer = (SPARK_FT * (1.0 - left) * proj.scale, SPARK_FT * (1.4 - left) * proj.scale)
    for i in range(SPARK_RAYS):
        a = 2 * math.pi * i / SPARK_RAYS
        c, s = math.cos(a), math.sin(a)
        pygame.draw.line(surface, LINE, (x + inner * c, y + inner * s), (x + outer * c, y + outer * s),
                         2)


def _soft_ellipse(rx: int, ry: int, strength: int) -> pygame.Surface:
    """A shadow sprite: an ellipse darkest at its middle, fading out to its edge."""
    key = (rx, ry, strength)
    if key not in _shadows:
        sprite = pygame.Surface((2 * rx + 1, 2 * ry + 1), pygame.SRCALPHA)
        for i in range(SHADOW_RINGS):
            k = 1.0 - i / SHADOW_RINGS
            ring = pygame.Rect(0, 0, max(1, round(2 * rx * k)), max(1, round(2 * ry * k)))
            ring.center = (rx, ry)
            pygame.draw.ellipse(sprite, (0, 0, 0, round(strength * (i + 1) / SHADOW_RINGS)), ring)
        _shadows[key] = sprite
    return _shadows[key]


def _draw_soft_shadow(surface, proj: IsoProjection, floor: Point, radius_ft: float,
                      height: float) -> None:
    """A soft shadow on the floor under something `height` feet up: the higher, the wider
    and fainter (light from overhead)."""
    spread = 1.0 + SHADOW_SPREAD * height
    rx = max(2, round(radius_ft * spread * proj.scale))
    strength = round(SHADOW_ALPHA / spread ** 2)
    x, y = proj.to_screen(floor)
    surface.blit(_soft_ellipse(rx, max(1, rx // 2), strength), (round(x) - rx, round(y) - rx // 2))


def _draw_shadow(surface, proj: IsoProjection, floor: Point, height: float = 0.0) -> None:
    _draw_soft_shadow(surface, proj, floor, BALL_RADIUS_FT * 1.2, height)


def _draw_ball(surface, proj: IsoProjection, floor: Point, height: float,
               now: float = 0.0) -> None:
    """A shaded ball, lit from above-left, with a seam that turns with time (it spins in
    flight and on the dribble)."""
    r = proj.sphere_radius(BALL_RADIUS_FT)
    bx, by = proj.to_screen(floor, height)
    pygame.draw.circle(surface, _shade(BALL, BALL_SHADE), (bx, by), r)
    pygame.draw.circle(surface, BALL, (bx - 0.12 * r, by - 0.12 * r), 0.85 * r)
    turn = now / TICK_HZ * BALL_SPIN
    off = r * 0.45  # the seam is a chord off the centre, so the centre stays ball-coloured
    cx, cy = bx + off * math.cos(turn + math.pi / 2), by + off * math.sin(turn + math.pi / 2)
    half = math.sqrt(max(r * r - off * off, 0.0))
    pygame.draw.line(surface, BALL_OUTLINE,
                     (cx - half * math.cos(turn), cy - half * math.sin(turn)),
                     (cx + half * math.cos(turn), cy + half * math.sin(turn)), 1)
    if r >= 4:
        pygame.draw.circle(surface, _mix(BALL, LINE, 0.5), (bx - 0.4 * r, by - 0.4 * r), 0.18 * r)
    pygame.draw.circle(surface, BALL_OUTLINE, (bx, by), r, 1)


def draw_court(surface: pygame.Surface, proj: IsoProjection) -> None:
    draw_floor(surface, proj)
    _rim_marker(surface, proj, court.LEFT_RIM)
    _rim_marker(surface, proj, court.RIGHT_RIM)


def _lerp(a: Point, b: Point, t: float) -> Point:
    return Point(a.x + (b.x - a.x) * t, a.y + (b.y - a.y) * t)


def _offset(p: Point, angle: float, dist: float) -> Point:
    return Point(p.x + dist * math.cos(angle), p.y + dist * math.sin(angle))


def _player_pos(prev: Player, cur: Player, alpha: float) -> Point:
    return _lerp(prev.position, cur.position, alpha)


def _shade(colour: tuple[int, int, int], k: float) -> tuple[int, int, int]:
    return tuple(round(c * k) for c in colour)


def _set_shot(shown: Ball, p: Player, now: float) -> tuple[float, float] | None:
    """(arms raised 0..1, knee dip) while `p` shoots the free throw `shown` (render/motion.py)."""
    if not (isinstance(shown, BallFreeThrow) and shown.shooter == p.id):
        return None
    return set_shot_pose((now - shown.launch_tick) / TICK_HZ)


def _pose(state: GameState, shown: Ball, p: Player, fx: Effects) -> tuple[float, Arms, float]:
    """How far `p` is off the floor, what his arms do and how far he dips into or out of
    a jump, read from the state (`shown` is the ball on screen, see render/passes.py)."""
    ball, now = state.ball, fx.now
    dunk = fx.dunking(p)
    if dunk is not None:
        return dunk.lift, Arms.UP if dunk.lift > 0.0 else Arms.SWING, dunk.crouch
    takeoff = fx.takeoffs.get(p.id)
    lift, dip = jump_pose((now - takeoff) / TICK_HZ) if takeoff is not None else (0.0, 0.0)
    if lift > 0.0:
        return lift, Arms.UP, 0.0
    set_shot = _set_shot(shown, p, now)
    if set_shot is not None:
        raised, knees = set_shot
        return 0.0, Arms.UP if raised >= 1.0 else Arms.CHEST, knees
    back = fx.coming_back(state)
    if back is not None and back.shooter == p.id and back.back(now) >= RECEIVER_READY:
        return 0.0, Arms.CHEST, dip  # hands up for the ball coming back
    if fx.holder(shown, state) == p.id:
        throwing = shown is not ball  # the pass leaves his hands at the end of this tick
        gathering = fx.since(fx.carried_since) < GATHER_SECONDS
        dribbling = isinstance(shown, BallHeld) and shown.dribbled and not shown.picked_up
        return 0.0, Arms.DRIBBLE if dribbling and not (throwing or gathering) else Arms.CHEST, dip
    if (isinstance(shown, BallInFlight) and shown.receiver == p.id
            and pass_progress(shown, now) >= RECEIVER_READY):
        return 0.0, Arms.CHEST, dip  # hands up for the catch
    if p.team is not state.offense and fx.crouches.get(p.id, 0.0) >= WIDE_FROM:
        return 0.0, Arms.WIDE, dip
    return 0.0, Arms.SWING, dip


def _figure_for(state: GameState, shown: Ball, prev: Player, cur: Player,
                alpha: float, fx: Effects) -> Figure:
    pos = _player_pos(prev, cur, alpha)
    heading = prev.heading + wrap_angle(cur.heading - prev.heading) * alpha
    hips = prev.squared + wrap_angle(cur.squared - prev.squared) * alpha
    v = _lerp(prev.velocity, cur.velocity, alpha)
    speed = math.hypot(v.x, v.y)
    move = math.atan2(v.y, v.x) if speed > 0.5 else heading
    lift, arms, dip = _pose(state, shown, cur, fx)
    dunk = fx.dunking(cur)
    if dunk is not None:  # in to the rim and back out, facing it
        rim = fx.dunk.end
        pos = dunk_floor(pos, rim, cur.body.height_in / 12.0, dunk.reach)
        heading = hips = facing_rim(pos, rim, heading)
    crouch = max(dip, fx.crouches.get(cur.id, 0.0))
    pose = partial(figure, pos, heading, move, cur.body.height_in / 12.0,
                   fx.strides.get(cur.id, 0.0), stride_amount(speed), lift,
                   crouch=crouch, lean=fx.leans.get(cur.id, NO_LEAN), hips=hips,
                   lead=cur.lead, gait=gait(v, hips),
                   ball_side=fx.ball_side() if cur.id == fx.carrier else 1.0)
    set_shot = _set_shot(shown, cur, fx.now)
    if set_shot is not None and 0.0 < set_shot[0] < 1.0:  # carrying the ball up
        return raise_arms(pose(arms=Arms.CHEST), pose(arms=Arms.UP), set_shot[0])
    return pose(arms=arms)


def _skin(player_id: str):
    """A skin tone for `player_id`, the same every frame and every run."""
    return SKIN_TONES[zlib.crc32(player_id.encode()) % len(SKIN_TONES)]


def _draw_figure(surface, proj: IsoProjection, fig: Figure, colour, skin, legs=None) -> None:
    """An athlete: bare arms and legs in `skin` under a team-colour jersey and darker
    shorts, with shoes (or, given `legs`, trousers of that colour down to the shoes).
    Outline first, then the far limbs, the jersey, the near limbs and the head."""
    width = max(2, round(LIMB_FT * proj.scale))
    shorts, shoe = _shade(colour, SHORTS_SHADE) if legs is None else legs, SHOE

    def s(j):
        return proj.to_screen(j.at, j.z)

    def thigh(i):  # where the shorts end
        hip, k = fig.hip_joints[i], fig.knees[i]
        return s(Joint(_lerp(hip.at, k.at, SHORTS_LENGTH), hip.z + (k.z - hip.z) * SHORTS_LENGTH))

    def leg(i):
        return [s(fig.hip_joints[i]), s(fig.knees[i]), s(fig.feet[i])]

    def arm(i):
        return [s(fig.shoulders[i]), s(fig.elbows[i]), s(fig.hands[i])]

    def draw_limbs(i, shade):
        pygame.draw.lines(surface, _shade(skin if legs is None else legs, shade), False, leg(i), width)
        pygame.draw.line(surface, _shade(shorts, shade), s(fig.hip_joints[i]), thigh(i), width + 2)
        pygame.draw.circle(surface, shoe, s(fig.feet[i]), width * 0.8)
        pygame.draw.lines(surface, _shade(skin, shade), False, arm(i), width)

    jersey = [s(fig.shoulders[0]), s(fig.shoulders[1]), s(fig.hip_joints[1]), s(fig.hip_joints[0])]
    spine = [s(fig.hips), s(fig.neck)]
    trunk = width + 3  # the jersey's width seen side-on
    near = 0 if s(fig.shoulders[0])[1] > s(fig.shoulders[1])[1] else 1  # lower on screen
    far = 1 - near
    head = s(fig.head)
    head_r = max(3, fig.head_radius * proj.scale)
    for i in (far, near):
        pygame.draw.lines(surface, OUTLINE, False, leg(i), width + 2)
        pygame.draw.lines(surface, OUTLINE, False, arm(i), width + 2)
        pygame.draw.circle(surface, OUTLINE, s(fig.feet[i]), width * 0.8 + 1)
    pygame.draw.polygon(surface, OUTLINE, jersey, 3)
    pygame.draw.line(surface, OUTLINE, *spine, trunk + 2)
    pygame.draw.circle(surface, OUTLINE, head, head_r + 1)
    draw_limbs(far, FAR_SHADE)
    pygame.draw.polygon(surface, colour, jersey)
    pygame.draw.line(surface, colour, *spine, trunk)
    draw_limbs(near, 1.0)
    pygame.draw.circle(surface, skin, head, head_r)
    _draw_hair(surface, head, head_r, fig.facing)


def _draw_hair(surface, centre: tuple[float, float], radius: float, facing: float) -> None:
    """Hair over the back and top of a head at screen `centre`: a dark disc set off it
    toward the back of the head (a floor direction drawn as the iso view sees it: across
    the screen in full, toward or away from the viewer at half) and up, clipped to the
    head, so the face shows on the side he looks to (`facing`, radians)."""
    bx, by = -math.cos(facing), -math.sin(facing)
    back_x, back_y = (bx + by) / math.sqrt(2), (bx - by) / (2 * math.sqrt(2))
    size = math.ceil(2 * radius) + 2
    c = size / 2
    hair = pygame.Surface((size, size), pygame.SRCALPHA)
    pygame.draw.circle(hair, HAIR, (c + back_x * HAIR_BACK * radius,
                                    c + (back_y * HAIR_BACK - HAIR_UP) * radius), radius)
    head = pygame.Surface((size, size), pygame.SRCALPHA)
    pygame.draw.circle(head, (255, 255, 255, 255), (c, c), radius)
    hair.blit(head, (0, 0), special_flags=pygame.BLEND_RGBA_MIN)
    surface.blit(hair, (centre[0] - c, centre[1] - c))


def _draw_player(surface, proj, fig: Figure, prev: Player, cur: Player, alpha: float,
                 has_ball: bool):
    """Floor disc and facing wedge (what the sim reads), then the figure over them."""
    pos = _player_pos(prev, cur, alpha)
    heading = prev.heading + wrap_angle(cur.heading - prev.heading) * alpha
    colour = TEAM_COLOURS[cur.team]
    radius_ft = cur.body.radius * SPRITE_SCALE
    r = radius_ft * proj.scale
    cx, cy = proj.to_screen(pos)
    _draw_soft_shadow(surface, proj, pos, radius_ft * 0.9, fig.feet[0].z)
    wedge = [proj.to_screen(_offset(pos, heading, FACING_LENGTH_FT)),
             proj.to_screen(_offset(pos, heading + FACING_HALF_WIDTH, radius_ft * 0.9)),
             proj.to_screen(_offset(pos, heading - FACING_HALF_WIDTH, radius_ft * 0.9))]
    xs, ys = [x for x, _ in wedge], [y for _, y in wedge]
    left, top = math.floor(min(xs)), math.floor(min(ys))
    see_through = pygame.Surface((math.ceil(max(xs)) - left + 1, math.ceil(max(ys)) - top + 1),
                                 pygame.SRCALPHA)
    pygame.draw.polygon(see_through, (*LINE, WEDGE_ALPHA), [(x - left, y - top) for x, y in wedge])
    surface.blit(see_through, (left, top))
    disc = pygame.Rect(0, 0, 2 * r, r)  # a floor circle seen at the iso angle
    disc.center = (round(cx), round(cy))
    pygame.draw.ellipse(surface, colour, disc, max(2, round(0.18 * proj.scale)))
    if has_ball:
        pygame.draw.ellipse(surface, LINE, disc.inflate(6, 4), 2)
    _draw_figure(surface, proj, fig, colour, _skin(cur.id))


def _ref_figure(prev: GameState, cur: GameState, ref: Ref, alpha: float, fx: Effects) -> Figure:
    """A referee this frame: smoothed like a player, posed through his signals while he
    makes a call, facing what he points at."""
    floor = ref_floor(prev.crew, cur.crew, ref, alpha)
    was = next((r for r in prev.crew.refs if r.id == ref.id), ref) if prev.crew else ref
    heading = was.heading + wrap_angle(ref.heading - was.heading) * alpha
    move = math.atan2(ref.position.y - was.position.y, ref.position.x - was.position.x) \
        if ref.position != was.position else heading
    call = fx.call if fx.call is not None and fx.call.ref == ref.id else None
    signal = signal_at(call, fx.since(call.start)) if call is not None else None
    if signal is not None:
        heading = math.atan2(call.toward.y - floor.y, call.toward.x - floor.x)
    fig = figure(floor, heading, move, REF_HEIGHT, fx.strides.get(ref.id, 0.0),
                 fx.ref_speeds.get(ref.id, 0.0))
    return signal_arms(fig, signal, call.toward if call else floor, REF_HEIGHT)


def _draw_ref(surface, proj: IsoProjection, fig: Figure) -> None:
    """A referee: striped shirt, black trousers, a soft shadow."""
    _draw_soft_shadow(surface, proj, fig.hips.at, REF_RADIUS_FT, 0.0)
    _draw_figure(surface, proj, fig, REF_SHIRT, REF_SKIN, legs=REF_TROUSERS)
    width = max(1, round(0.06 * proj.scale))
    (ls, rs), (lh, rh) = fig.shoulders, fig.hip_joints
    for k in range(REF_STRIPES):
        t = (k + 0.5) / REF_STRIPES
        top = Joint(_lerp(ls.at, rs.at, t), ls.z + (rs.z - ls.z) * t)
        bottom = Joint(_lerp(lh.at, rh.at, t), lh.z + (rh.z - lh.z) * t)
        pygame.draw.line(surface, REF_STRIPE, proj.to_screen(top.at, top.z),
                         proj.to_screen(bottom.at, bottom.z), width)


def _draw_call(surface, proj: IsoProjection, face: Typeface, fig: Figure, call: Call,
               seconds: float) -> None:
    """The whistle's lines around his head while he blows it, and the call's label over
    him, fading out as the call ends."""
    hx, hy = proj.to_screen(fig.head.at, fig.head.z)
    r = fig.head_radius * proj.scale
    if signal_at(call, seconds) is Signal.WHISTLE:
        for angle in (-0.5, 0.0, 0.5):
            a = angle - math.pi / 2
            pygame.draw.line(surface, BURST, (hx + 1.8 * r * math.cos(a), hy + 1.8 * r * math.sin(a)),
                             (hx + 3.2 * r * math.cos(a), hy + 3.2 * r * math.sin(a)), 2)
    share = min(1.0, 4 * (1 - seconds / call_seconds(call)))  # fades over the last quarter
    words = face.render(call.label, CALL_TEXT, CALL_SIZE)
    x, y = proj.to_screen(fig.head.at, fig.head.z + CALL_ABOVE_FT)
    rect = words.get_rect(midbottom=(round(x), round(y))).inflate(2 * PANEL_PAD, PANEL_PAD)
    label = pygame.Surface(rect.size, pygame.SRCALPHA)
    panel(label, label.get_rect())
    label.blit(words, words.get_rect(center=label.get_rect().center))
    label.set_alpha(round(255 * share))
    surface.blit(label, rect)


def _draw_held_ball(surface, proj, fig: Figure, arms: Arms, fx: Effects,
                    raised: float = 0.0) -> None:
    """The carrier's ball: at his chest, over his head as he rises to shoot (`raised` of
    the way there in a set shot), or on a dribble bouncing off the floor beside him in
    time with his steps. The dribble starts from the chest (where a catch arrives) and is
    pushed out to the side on its first way down."""
    floor, height = fig.ball.at, fig.ball.z
    if arms is Arms.UP or raised > 0.0:  # between the hands, resting on them once overhead
        over = _over_hands(fig, 1.0 if arms is Arms.UP else raised)
        floor, height = over.at, over.z
    if arms is Arms.DRIBBLE:
        hand = fig.hands[ball_hand(fx.ball_side())]
        seconds = max(0.0, fx.since(fx.carried_since) - GATHER_SECONDS)
        bounce = BALL_RADIUS_FT + dribble_bounce(fx.dribble, hand.z - BALL_RADIUS_FT)
        out = min(1.0, seconds / (DRIBBLE_SECONDS / 2))
        floor = _lerp(fig.ball.at, hand.at, out)
        height = fig.ball.z + (bounce - fig.ball.z) * out
        _draw_shadow(surface, proj, floor, height)
    _draw_ball(surface, proj, floor, height, fx.now)


def _over_hands(fig: Figure, on_top: float = 1.0) -> Joint:
    """A ball between his hands, `on_top` (0..1) of the way to resting on them."""
    return Joint(_lerp(fig.hands[0].at, fig.hands[1].at, 0.5),
                 (fig.hands[0].z + fig.hands[1].z) / 2 + BALL_RADIUS_FT * on_top)


def _draw_pass(surface, proj, ball: Joint, now: float) -> None:
    _draw_ball(surface, proj, ball.at, ball.z, now)


def _pass_ball(ball: BallInFlight, cur: GameState, prev_tick: int, alpha: float, now: float,
               figures: Mapping[str, Figure]) -> Joint:
    """Where a pass is on screen: along the line it was thrown, from the passer's hands to
    the receiver's. On the tick it is caught (or stolen) it finishes in the catcher's hands
    as the tick ends."""
    src = figures[ball.passer].ball
    if isinstance(cur.ball, BallHeld):  # caught or stolen at cur.tick
        f0 = pass_progress(ball, prev_tick)
        return flight_point(ball, src, figures[cur.ball.holder].ball, f0 + (1.0 - f0) * alpha)
    return flight_point(ball, src, figures[ball.receiver].ball, pass_progress(ball, now))


def _draw_loose_ball(surface, proj, state: GameState, floor: Point, height: float,
                     now: float) -> None:
    """A ball out of anyone's hands; a shot leaves a fading trail along its arc."""
    ball = state.ball
    if isinstance(ball, BallShot):
        for k in range(TRAIL_DOTS, 0, -1):
            then = replace(state, tick=now - k * TRAIL_GAP_TICKS)
            if then.tick < ball.launch_tick:
                continue
            x, y = proj.to_screen(ball_position(then), ball_height(then))
            share = 1.0 - k / (TRAIL_DOTS + 1)
            pygame.draw.circle(surface, _mix(FLOOR, BALL, share), (x, y),
                               max(1.0, proj.sphere_radius(BALL_RADIUS_FT) * share * 0.8))
    _draw_ball(surface, proj, floor, height, now)


def _draw_basket_pop(surface, proj: IsoProjection, face: Typeface, fx: Effects) -> None:
    """The points of the last basket rising over its rim and fading."""
    basket = fx.basket
    age = fx.since(basket.tick) if basket else math.inf
    if basket is None or basket.rim is None or age >= POP_SECONDS:
        return
    x, y = proj.to_screen(basket.rim, RIM_HEIGHT + POP_ABOVE_FT + POP_RISE_FT * age / POP_SECONDS)
    font = face.sized(POP_SIZE)  # rendered here: the fade changes the surfaces' alpha
    text = f"+{basket.points}"
    shadow = font.render(text, True, OUTLINE)
    words = font.render(text, True, _mix(TEAM_COLOURS[basket.team], LINE, 0.35))
    fading = fade(age, POP_SECONDS) ** 0.5  # hold, then go quickly
    for surf in (shadow, words):
        surf.set_alpha(round(255 * fading))
    surface.blit(shadow, shadow.get_rect(center=(x + 2, y + 2)))
    surface.blit(words, words.get_rect(center=(x, y)))


def _draw_and_one_rings(surface, proj: IsoProjection, fx: Effects) -> None:
    """Rings in the scorer's colour bursting flat from the rim of the last and-1."""
    and_one = fx.and_one
    age = fx.since(and_one.tick) if and_one else math.inf
    if and_one is None or age >= RING_SECONDS:
        return
    cx, cy = proj.to_screen(and_one.rim, RIM_HEIGHT)
    colour = _mix(TEAM_COLOURS[and_one.team], LINE, 0.4)
    for k in range(RINGS):
        grown = min(1.0, age / RING_SECONDS + k * 0.15)
        radius = RING_FT * proj.scale * grown
        width = max(1, round(4 * fade(age, RING_SECONDS)))
        ring = pygame.Rect(0, 0, round(2 * radius), round(radius))  # flat on the iso floor
        ring.center = (round(cx), round(cy))
        if ring.height > 2 * width:
            pygame.draw.ellipse(surface, colour, ring, width)


def _draw_and_one(surface, face: Typeface, fx: Effects) -> None:
    """The last and-1's stamp, under the clocks: "AND-1" on a plate in the scorer's colour,
    slamming down (effects.stamp_scale), holding, then fading; the scorer under it."""
    and_one = fx.and_one
    age = fx.since(and_one.tick) if and_one else math.inf
    if and_one is None or age >= AND_ONE_SECONDS:
        return
    words = face.sized(AND_ONE_SIZE).render("AND-1", True, AND_ONE_INK)
    edge = face.sized(AND_ONE_SIZE).render("AND-1", True, OUTLINE)
    who = face.sized(WHO_SIZE).render(and_one.shooter.replace("-", " ").upper(), True, LINE)
    pad = 10
    w = max(words.get_width(), who.get_width()) + 2 * pad
    h = words.get_height() + who.get_height() + pad
    stamp = pygame.Surface((w, h), pygame.SRCALPHA)
    plate = _mix(TEAM_COLOURS[and_one.team], OUTLINE, 0.35)
    pygame.draw.rect(stamp, plate, stamp.get_rect(), border_radius=8)
    pygame.draw.rect(stamp, AND_ONE_INK, stamp.get_rect(), 3, border_radius=8)
    top = words.get_rect(midtop=(w // 2, pad // 2 + 2))
    for dx, dy in ((-2, 0), (2, 0), (0, -2), (0, 2), (3, 3)):
        stamp.blit(edge, top.move(dx, dy))
    stamp.blit(words, top)
    stamp.blit(who, who.get_rect(midtop=(w // 2, top.bottom - 4)))
    shown = pygame.transform.rotozoom(stamp, AND_ONE_TILT, stamp_scale(age))
    shown.set_alpha(round(255 * min(1.0, 3.0 * fade(age, AND_ONE_SECONDS))))  # hold, then go
    resting = pygame.transform.rotate(stamp, AND_ONE_TILT).get_height()  # tilted, at size 1
    centre = (surface.get_width() // 2, TOP + BOX[1] + AND_ONE_BELOW + resting // 2)
    surface.blit(shown, shown.get_rect(center=centre))


def _mix(a: tuple[int, ...], b: tuple[int, ...], t: float) -> tuple[int, ...]:
    return tuple(round(x + (y - x) * t) for x, y in zip(a, b, strict=True))


def _chest(proj: IsoProjection, fig: Figure) -> tuple[float, float]:
    """Screen point of the middle of his jersey, where the number goes."""
    hips, neck = proj.to_screen(fig.hips.at, fig.hips.z), proj.to_screen(fig.neck.at, fig.neck.z)
    return (hips[0] + (neck[0] - hips[0]) * NUMBER_UP, hips[1] + (neck[1] - hips[1]) * NUMBER_UP)


def _draw_number(surface, proj: IsoProjection, face: Typeface, fig: Figure, number: str) -> None:
    """His number on his jersey, white edged in dark so it reads on either team's colour."""
    size = max(NUMBER_MIN_SIZE, round(NUMBER_FT * proj.scale))
    cx, cy = _chest(proj, fig)
    edge, ink = face.render(number, OUTLINE, size), face.render(number, LINE, size)
    rect = ink.get_rect(center=(round(cx), round(cy)))
    for dx, dy in ((-1, 0), (1, 0), (0, -1), (0, 1)):
        surface.blit(edge, rect.move(dx, dy))
    surface.blit(ink, rect)


def _draw_label(surface, proj, face: Typeface, fig: Figure, prev: Player, cur: Player,
                alpha: float, callout: str | None = None, lane: float = 0.0):
    """His number on his jersey; beside him his three-second count (`lane` seconds) once
    it is LANE_SHOWN along, and what he is doing. Drawn over every figure, so a number is
    never hidden behind a teammate (the keys pass by number)."""
    _draw_number(surface, proj, face, fig, cur.id.split("-")[1])
    pos = _player_pos(prev, cur, alpha)
    sx, sy = proj.to_screen(pos, fig.hips.z)
    left = sx + cur.body.radius * SPRITE_SCALE * proj.scale + 6
    if lane >= LANE_SHOWN:
        count = face.render(f"{lane:.1f}", LANE_TEXT)
        surface.blit(count, count.get_rect(midleft=(left, sy)))
    if callout:
        words = face.render(callout, KEY_TEXT)
        surface.blit(words, words.get_rect(topleft=(left, sy + LINE_HEIGHT / 2)))


def options_top(window_height: int, hud: Hud) -> int:
    """Screen y of the options panel's first line: the panel grows upward from just above
    the hint line, so a longer list never runs off the window."""
    lines = (len(hud.options) + 1 if hud.options else 0) + len(hud.queued)
    return window_height - OPTIONS_ABOVE_BOTTOM - lines * LINE_HEIGHT


def _backing(surface, left: float, top: float, width: float, lines: int) -> None:
    """A translucent panel behind `lines` lines of HUD text starting at (left, top)."""
    if lines and width > 0:
        rect = pygame.Rect(0, 0, round(width) + 2 * PANEL_PAD, lines * LINE_HEIGHT + PANEL_PAD)
        rect.topleft = (round(left) - PANEL_PAD, round(top) - PANEL_PAD + 1)
        panel(surface, rect)


def _draw_options(surface, face: Typeface, hud: Hud) -> None:
    x, y = OPTIONS_LEFT, options_top(surface.get_height(), hud)
    queued = [face.render(f"queued: {text}", KEY_TEXT) for text in hud.queued]
    if hud.options:
        title = face.render(hud.title, DIM_TEXT)
        keys = [face.render(option.key.upper(), KEY_TEXT) for option in hud.options]
        labels = [face.render(option.label, TEXT) for option in hud.options]
        label_x = x + max(28, max(k.get_width() for k in keys) + 12)  # keys can be "W/E/R/T"
        width = max([title.get_width()] + [label_x - x + w.get_width() for w in labels]
                    + [q.get_width() for q in queued])
        _backing(surface, x, y, width, len(hud.options) + 1 + len(queued))
        surface.blit(title, (x, y))
        for i, (key, label) in enumerate(zip(keys, labels, strict=True), start=1):
            surface.blit(key, (x, y + i * LINE_HEIGHT))
            surface.blit(label, (label_x, y + i * LINE_HEIGHT))
        y += (len(hud.options) + 1) * LINE_HEIGHT
    elif queued:
        _backing(surface, x, y, max(q.get_width() for q in queued), len(queued))
    for i, words in enumerate(queued):
        surface.blit(words, (x, y + i * LINE_HEIGHT))


def _draw_lines(surface, face: Typeface, lines: Sequence[str], left: float, top: float,
                bright: int) -> None:
    """Lines of HUD text on a panel; line `bright` in full white, the rest dimmed."""
    words = [face.render(line, TEXT if i == bright else DIM_TEXT) for i, line in enumerate(lines)]
    if words:
        _backing(surface, left, top, max(w.get_width() for w in words), len(words))
    for i, w in enumerate(words):
        surface.blit(w, (left, top + i * LINE_HEIGHT))


def _draw_confirm(surface, face: Typeface, question: str) -> None:
    """`question` on a panel in the middle of the screen."""
    text = face.render(question, TEXT)
    rect = text.get_rect(center=(surface.get_width() / 2, surface.get_height() / 2))
    panel(surface, rect.inflate(6 * PANEL_PAD, 4 * PANEL_PAD))
    surface.blit(text, rect)


def feed_left(window_width: float, text_width: float) -> float:
    """Where the feed's text starts so its panel sits FEED_MARGIN from the right edge,
    whatever the window's width."""
    return window_width - FEED_MARGIN - PANEL_PAD - text_width


def _draw_feed(surface, face: Typeface, hud: Hud) -> None:
    if not hud.feed:
        return
    width = max(face.render(line, TEXT).get_width() for line in hud.feed)
    _draw_lines(surface, face, hud.feed, feed_left(surface.get_width(), width), FEED_TOP,
                len(hud.feed) - 1)


def _ball_depth(proj: IsoProjection, floor: Point, depth: float) -> float:
    """A ball at a rim (going in, dropping through the net) is drawn over that hoop: the
    stanchion stands nearer the viewer than the rim at one end and would hide it."""
    for rim in (court.LEFT_RIM, court.RIGHT_RIM):
        if floor.distance_to(rim) <= RIM_RADIUS + BALL_RADIUS_FT:
            return max(depth, proj.to_screen(_hoop_base(rim))[1] + 0.5)
    return depth


def _bug(cur: GameState, fx: Effects) -> Bug:
    """The score bug's contents; the scoring team's row lit while its points pop."""
    basket = fx.basket
    lit = fade(fx.since(basket.tick), POP_SECONDS) if basket is not None else 0.0
    return Bug(cur.score, cur.offense, cur.possession,
               basket.team if basket is not None else None, lit)


def draw_frame(surface: pygame.Surface, proj: IsoProjection, font: pygame.font.Font,
               prev: GameState, cur: GameState, alpha: float, paused: bool,
               hud: Hud = Hud(), effects: Effects | None = None) -> None:
    """Draw `cur`, interpolated from `prev` by `alpha` in [0, 1). `effects` is the window's
    animation memory (see render/effects.py); without one, this frame starts it afresh."""
    fx = effects or Effects()
    face = typeface(font)
    if effects is None:
        fx.observe(prev, cur, alpha)
    surface.fill(BACKGROUND)
    draw_court(surface, proj)
    shown = shown_ball(prev, cur)
    holder = fx.holder(shown, cur)
    back = fx.coming_back(cur)  # a free throw with another to come, on its way back
    scene = cur if back is None or not back.at_rim(fx.now) else replace(cur, ball=back.ball)
    pairs = list(zip(prev.players, cur.players, strict=True))
    figures = {c.id: _figure_for(cur, shown, p, c, alpha, fx) for p, c in pairs}
    # (depth, draw): farther things (smaller screen y of their floor point) first
    items = [(proj.to_screen(_player_pos(p, c, alpha))[1],
              partial(_draw_player, surface, proj, figures[c.id], p, c, alpha, c.id == holder))
             for p, c in pairs]
    items += [(proj.to_screen(_hoop_base(rim))[1],
               partial(_draw_hoop, surface, proj, rim, net_stretch(scene, rim),
                       clank(scene, rim, fx.now) + slam_shake(fx.dunk, rim, fx.now),
                       make_flash(scene, rim, fx.now),
                       clank_flash(scene, rim, fx.now)))
              for rim in (court.LEFT_RIM, court.RIGHT_RIM)]
    dunk = fx.dunk
    if holder is not None:
        p, c = next((p, c) for p, c in pairs if c.id == holder)
        _, arms, _ = _pose(cur, shown, c, fx)
        set_shot = _set_shot(shown, c, fx.now)
        raised = set_shot[0] if set_shot is not None else 0.0
        items.append((proj.to_screen(_player_pos(p, c, alpha))[1] + 0.1,
                      partial(_draw_held_ball, surface, proj, figures[holder], arms, fx, raised)))
    elif dunk is not None and dunk.launch_tick <= fx.now < dunk.arrival_tick:  # thrown down
        ball = slam_ball(_over_hands(figures[dunk.shooter]), dunk.end,
                         fx.dunking(cur.player(dunk.shooter)).slam)
        _draw_shadow(surface, proj, ball.at, ball.z)
        items.append((_ball_depth(proj, ball.at, proj.to_screen(ball.at)[1]),
                      partial(_draw_pass, surface, proj, ball, fx.now)))
    elif back is not None and not back.at_rim(fx.now):  # thrown back to the line
        landed = replace(cur, ball=back.ball, tick=back.ball.launch_tick + AT_RIM_SECONDS * TICK_HZ)
        ball = pass_point(Joint(ball_floor(landed), ball_height(landed)),
                          figures[back.shooter].ball, back.back(fx.now))
        _draw_shadow(surface, proj, ball.at, ball.z)
        items.append((proj.to_screen(ball.at)[1], partial(_draw_pass, surface, proj, ball, fx.now)))
    elif isinstance(scene.ball, BallFreeThrow) or scene is not cur:  # timed on screen
        then = replace(scene, tick=max(fx.now, scene.ball.launch_tick))
        floor, height = ball_floor(then), ball_height(then)
        _draw_shadow(surface, proj, floor, height)
        items.append((_ball_depth(proj, floor, proj.to_screen(floor)[1]),
                      partial(_draw_loose_ball, surface, proj, scene, floor, height, fx.now)))
    elif isinstance(shown, BallInFlight):
        ball = _pass_ball(shown, cur, prev.tick, alpha, fx.now, figures)
        _draw_shadow(surface, proj, ball.at, ball.z)
        items.append((proj.to_screen(ball.at)[1], partial(_draw_pass, surface, proj, ball, fx.now)))
    else:
        floor = _lerp(ball_position(prev), ball_position(cur), alpha)
        height = ball_height(prev) + (ball_height(cur) - ball_height(prev)) * alpha
        _draw_shadow(surface, proj, floor, height)
        by = proj.to_screen(floor)[1]
        items.append((_ball_depth(proj, floor, by),
                      partial(_draw_loose_ball, surface, proj, cur, floor, height, fx.now)))
    refs = {r.id: _ref_figure(prev, cur, r, alpha, fx) for r in cur.crew.refs} if cur.crew else {}
    items += [(proj.to_screen(fig.hips.at)[1], partial(_draw_ref, surface, proj, fig))
              for fig in refs.values()]
    for _, draw in sorted(items, key=lambda item: item[0]):
        draw()
    call = fx.call
    if call is not None and call.ref in refs and signal_at(call, fx.since(call.start)) is not None:
        _draw_call(surface, proj, face, refs[call.ref], call, fx.since(call.start))
    for p, c in pairs:  # labels last so no sprite covers them
        _draw_label(surface, proj, face, figures[c.id], p, c, alpha, hud.callouts.get(c.id),
                    lane_seconds(cur, c, TICK_HZ))
    _draw_and_one_rings(surface, proj, fx)
    _draw_basket_pop(surface, proj, face, fx)
    hint = face.render(hud.hint, DIM_TEXT)
    surface.blit(hint, hint.get_rect(bottomleft=(12, surface.get_height() - 10)))
    _draw_options(surface, face, hud)
    _draw_feed(surface, face, hud)
    bug = draw_bug(surface, face, _bug(cur, fx), TEAM_COLOURS)
    _draw_lines(surface, face, hud.coach, bug.left + PANEL_PAD, bug.bottom + 2 * PANEL_PAD, 0)
    draw_game_clock(surface, cur.game, _game_left(cur, fx.now), face)
    draw_shot_clock(surface, _clock_left(cur, fx.now), fx.since(fx.clock_started))
    _draw_and_one(surface, face, fx)
    if hud.box_score:
        draw_box_score(surface, hud.box_score)
    if paused:
        text = face.render("   ".join(t for t in ("PAUSED", hud.pause_hint) if t), TEXT)
        surface.blit(text, text.get_rect(midtop=(surface.get_width() / 2, 12)))
    if hud.ratings is not None:
        draw_ratings(surface, font, hud.ratings, hud.ratings_legend, LINE_HEIGHT)
    if hud.confirm:
        _draw_confirm(surface, face, hud.confirm)
