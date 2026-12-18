"""Animation memory and timelines for the renderer. No pygame; never touches GameState.

Most animation is a pure function of the state and the time on screen: a miss shakes the
rim it came off for CLANK_SECONDS after it comes off, a make flashes the rim for
FLASH_SECONDS after it drops in. Time on screen is the sim tick interpolated by the
frame's alpha (`visual_tick`), so animations freeze with the game when it is paused.

A few things need memory from frame to frame, kept here in `Effects` (one per window):
each player's stride phase (advanced by the distance he covers, so the legs never slip),
his eased crouch and lean (render/motion.py), the carrier's dribble phase (a bounce per
stride at a run, so ball and feet keep time),
when the shot clock last started (to flash it), who has had the ball since when (he
gathers a catch before he dribbles), and the last basket (to pop its points
over the rim; the dead ball after a make does not carry them, the score does).
"""

import math
from dataclasses import dataclass, field

from rogue_ball.court import Point
from rogue_ball.render.figure import DRIBBLE_SECONDS, phase_step, stride_amount
from rogue_ball.render.motion import (
    JUMP_SECONDS,
    LAND_SECONDS,
    crouch_target,
    ease,
    lean_target,
    stance_depth,
    takeoff_tick,
)
from rogue_ball.render.passes import shown_ball
from rogue_ball.sim.state import (
    Ball,
    BallAtLine,
    BallDead,
    BallHeld,
    BallLoose,
    BallOut,
    GameState,
    Player,
    Score,
    Team,
)
from rogue_ball.sim.step import TICK_HZ

CLANK_SECONDS = 0.45  # the rim shakes this long after a miss comes off it
CLANK_SHAKE_FT = 0.35  # rim offset at the start of the shake
CLANK_WOBBLES = 3.0  # back-and-forths over the shake
FLASH_SECONDS = 0.5  # the rim glows this long after a make drops in
POP_SECONDS = 1.2  # the "+2" over the rim rises and fades over this long
POP_RISE_FT = 4.0  # how far it rises
RESET_FLASH_SECONDS = 0.6  # the shot clock flashes this long after it starts
GATHER_SECONDS = 0.2  # a catch is held at the chest this long before the dribble
LEAN_EASE = 0.15  # time constants: a lean and a crouch blend in over about this long
CROUCH_EASE = 0.12


def visual_tick(prev: GameState, cur: GameState, alpha: float) -> float:
    """The sim time on screen, in ticks: `prev` drawn toward `cur` by `alpha`."""
    return prev.tick + (cur.tick - prev.tick) * alpha


def fade(age: float, span: float) -> float:
    """1 at age 0 falling linearly to 0 at `span` seconds; 0 outside."""
    return 1.0 - age / span if 0.0 <= age < span else 0.0


def clank(state: GameState, rim: Point, now: float) -> float:
    """Offset in feet of the rim at `rim`, shaking after a miss comes off it (0 at rest)."""
    ball = state.ball
    if not (isinstance(ball, BallLoose) and ball.start == rim):
        return 0.0
    age = (now - ball.launch_tick) / TICK_HZ
    left = fade(age, CLANK_SECONDS)
    return CLANK_SHAKE_FT * left * math.sin(2 * math.pi * CLANK_WOBBLES * age / CLANK_SECONDS)


def clank_flash(state: GameState, rim: Point, now: float) -> float:
    """0..1: the spark where a miss hit the rim at `rim`."""
    ball = state.ball
    if not (isinstance(ball, BallLoose) and ball.start == rim):
        return 0.0
    return fade((now - ball.launch_tick) / TICK_HZ, CLANK_SECONDS)


def make_flash(state: GameState, rim: Point, now: float) -> float:
    """0..1: the glow on the rim at `rim` as a make drops through it."""
    ball = state.ball
    if not (isinstance(ball, BallDead) and ball.start == rim):
        return 0.0
    return fade((now - ball.launch_tick) / TICK_HZ, FLASH_SECONDS)


@dataclass(frozen=True)
class Basket:
    team: Team
    points: int
    rim: Point | None  # where it went in (None if the ball was already elsewhere)
    tick: float  # visual tick it was seen


@dataclass
class Effects:
    """What the renderer remembers between frames (see the module docstring)."""

    strides: dict[str, float] = field(default_factory=dict)  # player id -> phase, radians
    floors: dict[str, Point] = field(default_factory=dict)  # player id -> last drawn spot
    score: Score | None = None
    clock_ends: int | None = None
    clock_started: float | None = None  # visual tick the shot clock last started
    basket: Basket | None = None
    carrier: str | None = None  # who has the ball on screen
    carried_since: float | None = None  # visual tick he got it
    dribble: float = 0.0  # his dribble's phase, radians (render/figure.py dribble_bounce)
    crouches: dict[str, float] = field(default_factory=dict)  # player id -> eased crouch
    leans: dict[str, Point] = field(default_factory=dict)  # player id -> eased chest lean, feet
    takeoffs: dict[str, float] = field(default_factory=dict)  # player id -> tick he jumps
    now: float = 0.0
    _seen: bool = False

    def observe(self, prev: GameState, cur: GameState, alpha: float) -> None:
        """Update from this frame's states; call once per frame before drawing."""
        now = visual_tick(prev, cur, alpha)
        dt = max(0.0, now - self.now) / TICK_HZ if self._seen else 0.0
        self.now = now
        carrier = ball_carrier(shown_ball(prev, cur))
        if carrier != self.carrier:
            self.carrier, self.carried_since, self.dribble = carrier, self.now, 0.0
        ticked = cur.tick > prev.tick
        for p, c in zip(prev.players, cur.players, strict=True):
            floor = Point(p.position.x + (c.position.x - p.position.x) * alpha,
                          p.position.y + (c.position.y - p.position.y) * alpha)
            v = Point(p.velocity.x + (c.velocity.x - p.velocity.x) * alpha,
                      p.velocity.y + (c.velocity.y - p.velocity.y) * alpha)
            height = c.body.height_in / 12.0
            amount = stride_amount(math.hypot(v.x, v.y))
            last = self.floors.get(c.id, floor)
            step = phase_step(last.distance_to(floor), height, amount)
            self.strides[c.id] = (self.strides.get(c.id, 0.0) + step) % (2 * math.pi)
            self.floors[c.id] = floor
            accel = (Point((c.velocity.x - p.velocity.x) * TICK_HZ, (c.velocity.y - p.velocity.y) * TICK_HZ)
                     if ticked else Point(0.0, 0.0))
            lean, crouch = lean_target(accel, height), crouch_target(stance_depth(cur, c), v, c.heading)
            if c.id in self.crouches:
                was = self.leans[c.id]
                lean = Point(ease(was.x, lean.x, dt, LEAN_EASE), ease(was.y, lean.y, dt, LEAN_EASE))
                crouch = ease(self.crouches[c.id], crouch, dt, CROUCH_EASE)
            self.leans[c.id], self.crouches[c.id] = lean, crouch
            self._track_jump(cur, c)
            if c.id == carrier and self.since(self.carried_since) >= GATHER_SECONDS:
                # one bounce a stride at a run, the standing rhythm when set
                self.dribble += (1 - amount) * 2 * math.pi * dt / DRIBBLE_SECONDS + amount * step
        if self._seen and cur.shot_clock_ends not in (None, self.clock_ends):
            self.clock_started = self.now
        if self._seen and cur.score != self.score:
            self.basket = _basket(self.score, cur, self.now)
        self.clock_ends, self.score, self._seen = cur.shot_clock_ends, cur.score, True

    def _track_jump(self, state: GameState, p: Player) -> None:
        """Remember when `p` jumps, so a jump the state stops reporting (the ball caught
        or the shot gone loose while he is up) still finishes its arc; one in the air is
        never replaced."""
        takeoff = self.takeoffs.get(p.id)
        if takeoff is not None and self.since(takeoff) >= JUMP_SECONDS + LAND_SECONDS:
            del self.takeoffs[p.id]  # landed
            takeoff = None
        if takeoff is not None and self.since(takeoff) >= 0.0:
            return  # in the air
        new = takeoff_tick(state, p)
        if new is not None:
            self.takeoffs[p.id] = new

    def since(self, tick: float | None) -> float:
        """Seconds on screen since `tick` (infinity if never)."""
        return math.inf if tick is None else (self.now - tick) / TICK_HZ


def ball_carrier(ball: Ball) -> str | None:
    """Who has `ball` in his hands: the holder, the inbounder out of bounds, or a
    free-throw shooter at the line."""
    if isinstance(ball, BallHeld):
        return ball.holder
    if isinstance(ball, BallOut):
        return ball.inbounder
    if isinstance(ball, BallAtLine):
        return ball.shooter
    return None


def _basket(before: Score, cur: GameState, now: float) -> Basket:
    team = Team.HOME if cur.score.home != before.home else Team.AWAY
    points = cur.score[team] - before[team]
    rim = cur.ball.start if isinstance(cur.ball, BallDead) else None
    return Basket(team, points, rim, now)
