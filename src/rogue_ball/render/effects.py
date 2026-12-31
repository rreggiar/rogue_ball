"""Animation memory and timelines for the renderer. No pygame; never touches GameState.

Most animation is a pure function of the state and the time on screen: a miss shakes the
rim it came off for CLANK_SECONDS after it comes off (a missed dunk rattles it
DUNK_RATTLE times as hard), a make flashes the rim for
FLASH_SECONDS after it drops in. Time on screen is the sim tick interpolated by the
frame's alpha (`visual_tick`), so animations freeze with the game when it is paused.

A few things need memory from frame to frame, kept here in `Effects` (one per window):
each player's stride phase (advanced by the distance he covers, so the legs never slip),
his eased crouch and lean (render/motion.py), the carrier's dribble phase (a bounce per
stride at a run, so ball and feet keep time) and the hand it is in: the one on his far side
from his guard (render/motion.py `dribble_hand`), crossed over in front of him to the other
on a move (the sim's `moved_at`, or its Crossed event when the move and its duel fall in one
tick) or when the guard gets round to the ball's side, the ball crossing on the bounce
(render/figure.py `cross_end`, `cross_side`; after a move the hand holds MOVE_HOLD_SECONDS);
when the shot clock last started (to flash it), who has had the ball since when (he
gathers a catch before he dribbles), the last basket (to pop its points
over the rim; the dead ball after a make does not carry them, the score does), and a free
throw with another still to take: the sim puts the ball straight back in the shooter's
hands, so the screen drops it through the net (or off the rim) and sends it back to him
(`FreeThrowBack`), and the last dunk: the dunker hangs on the rim and drops from it after
the sim has moved on (render/dunk.py), and a made dunk shakes the rim (`slam_shake`).

An and-1 (a basket made through a shooting foul) is heard from the events (`hear`,
`is_and_one`), the computer's and the user's alike: its "AND-1" stamp slams down
(`stamp_scale`) and holds for AND_ONE_SECONDS, and rings burst from the rim.
"""

import math
from dataclasses import dataclass, field

from rogue_ball.court import Point
from rogue_ball.render.dunk import DunkPose, dunk_pose, dunk_seconds
from rogue_ball.render.elevation import free_throw_release
from rogue_ball.render.figure import (
    DRIBBLE_SECONDS,
    cross_end,
    cross_side,
    phase_step,
    stride_amount,
)
from rogue_ball.render.motion import (
    JUMP_SECONDS,
    LAND_SECONDS,
    ball_guard,
    crouch_target,
    dribble_hand,
    ease,
    lean_target,
    stance_depth,
    takeoff_tick,
)
from rogue_ball.render.passes import shown_ball
from rogue_ball.render.referees import REF_HEIGHT, Call, call_for, ref_floor
from rogue_ball.sim.events import Crossed, Event, ShotMade
from rogue_ball.sim.inbound import DROP_SECONDS
from rogue_ball.sim.state import (
    Ball,
    BallAtLine,
    BallDead,
    BallFreeThrow,
    BallHeld,
    BallLoose,
    BallOut,
    BallShot,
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
AND_ONE_SECONDS = 1.8  # an and-1's stamp shows this long ...
STAMP_SECONDS = 0.16  # ... slamming down over this long ...
STAMP_START = 2.6  # ... from this many times its size ...
STAMP_BOUNCE = 0.12  # ... and kicking back up this much as it lands ...
BOUNCE_SECONDS = 0.25  # ... settling over this long
RING_SECONDS = 0.7  # rings burst from the rim this long after an and-1
GATHER_SECONDS = 0.2  # a catch is held at the chest this long before the dribble
AT_RIM_SECONDS = 0.9  # a free throw with another to come drops or caroms this long ...
BACK_SECONDS = 0.6  # ... then goes back to the shooter at the line this long
MISS_OFF_FT = 4.0  # a missed one comes down this far in front of the rim ...
MISS_HANG = 0.5  # ... this many seconds after it hits it
DUNK_RATTLE = 2.0  # a missed dunk shakes the rim this many times as hard as a miss
SLAM_SHAKE_FT = 0.5  # a made dunk shakes the rim this far ...
SLAM_SHAKE_SECONDS = 0.7  # ... settling over this long from the slam
LEAN_EASE = 0.15  # time constants: a lean and a crouch blend in over about this long
CROUCH_EASE = 0.12
MOVE_HOLD_SECONDS = 0.6  # after a move the dribble stays in its new hand this long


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
    left = fade(age, CLANK_SECONDS) * (DUNK_RATTLE if ball.dunk else 1.0)
    return CLANK_SHAKE_FT * left * math.sin(2 * math.pi * CLANK_WOBBLES * age / CLANK_SECONDS)


def slam_shake(dunk: BallShot | None, rim: Point, now: float) -> float:
    """Offset in feet of the rim at `rim`, shaking after the made `dunk` is thrown through it."""
    if dunk is None or not dunk.made or dunk.end != rim:
        return 0.0
    age = (now - dunk.arrival_tick) / TICK_HZ
    left = fade(age, SLAM_SHAKE_SECONDS)
    return SLAM_SHAKE_FT * left * math.sin(2 * math.pi * CLANK_WOBBLES * age / SLAM_SHAKE_SECONDS)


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
class FreeThrowBack:
    """A free throw with another still to take, from when it reaches the rim: `ball` is
    how it comes down there (through the net, or off the front of the rim), for
    AT_RIM_SECONDS; then it goes back to `shooter` for BACK_SECONDS."""

    ball: BallDead | BallLoose
    shooter: str

    def age(self, now: float) -> float:
        return (now - self.ball.launch_tick) / TICK_HZ

    def at_rim(self, now: float) -> bool:
        return self.age(now) < AT_RIM_SECONDS

    def back(self, now: float) -> float:
        """0..1 of the way back to the shooter (0 while it is still at the rim)."""
        return min(max((self.age(now) - AT_RIM_SECONDS) / BACK_SECONDS, 0.0), 1.0)

    def over(self, now: float) -> bool:
        return self.age(now) >= AT_RIM_SECONDS + BACK_SECONDS


def free_throw_back(ft: BallFreeThrow, made: bool) -> FreeThrowBack:
    """How the free throw `ft` comes down at the rim when the sim does not say (another is
    still to take): as a make or a miss would, from its arrival."""
    rim, t = ft.end, ft.arrival_tick
    if made:
        ball = BallDead(rim, rim, t, t + math.ceil(DROP_SECONDS * TICK_HZ), ft.shooter,
                        ft.shooter, rim)
        return FreeThrowBack(ball, ft.shooter)
    away = ft.start.distance_to(rim)
    off = Point(rim.x + (ft.start.x - rim.x) * MISS_OFF_FT / away,
                rim.y + (ft.start.y - rim.y) * MISS_OFF_FT / away)
    ball = BallLoose(rim, off, t, t + round(MISS_HANG * TICK_HZ), ft.shooter, away,
                     free_throw=True)
    return FreeThrowBack(ball, ft.shooter)


@dataclass(frozen=True)
class Basket:
    team: Team
    points: int
    rim: Point | None  # where it went in (None if the ball was already elsewhere)
    tick: float  # visual tick it was seen


@dataclass(frozen=True)
class AndOne:
    """A basket made through a shooting foul, and the free throw still to come."""

    team: Team
    shooter: str
    rim: Point
    tick: float  # visual tick it went in


def is_and_one(event: Event, state: GameState) -> bool:
    """`event` is a basket made through a called shooting foul: a ShotMade that leaves its
    shooter at the line for his free throw (sim/fouls.py `to_the_line`), where a clean make
    leaves the ball dead for the inbound. `state` is the one the event's step produced."""
    return (isinstance(event, ShotMade) and isinstance(state.ball, BallAtLine)
            and state.ball.shooter == event.shooter)


def stamp_scale(age: float) -> float:
    """The and-1 stamp's size, times its resting size, `age` seconds after the basket: it
    falls from STAMP_START to 1 over STAMP_SECONDS, faster as it comes, then kicks back up
    by STAMP_BOUNCE and settles."""
    if age < STAMP_SECONDS:
        t = max(age, 0.0) / STAMP_SECONDS
        return STAMP_START + (1.0 - STAMP_START) * t * t
    landed = age - STAMP_SECONDS
    return 1.0 + STAMP_BOUNCE * fade(landed, BOUNCE_SECONDS) * math.sin(math.pi * landed / BOUNCE_SECONDS)


@dataclass
class Effects:
    """What the renderer remembers between frames (see the module docstring)."""

    strides: dict[str, float] = field(default_factory=dict)  # player id -> phase, radians
    floors: dict[str, Point] = field(default_factory=dict)  # player id -> last drawn spot
    score: Score | None = None
    clock_ends: int | None = None
    clock_started: float | None = None  # visual tick the shot clock last started
    basket: Basket | None = None
    and_one: AndOne | None = None  # the last basket made through a foul
    carrier: str | None = None  # who has the ball on screen
    carried_since: float | None = None  # visual tick he got it
    dribble: float = 0.0  # his dribble's phase, radians (render/figure.py dribble_bounce)
    hand: float = 1.0  # the hand his dribble is in or crossing to: +1 right, -1 left
    cross: tuple[float, float] | None = None  # the crossover's (start, end) dribble phases
    moved: float | None = None  # visual tick of his last move: the hand holds a while after
    move_seen: int | None = None  # the sim's `moved_at` for his move already crossed on
    crouches: dict[str, float] = field(default_factory=dict)  # player id -> eased crouch
    leans: dict[str, Point] = field(default_factory=dict)  # player id -> eased chest lean, feet
    takeoffs: dict[str, float] = field(default_factory=dict)  # player id -> tick he jumps
    free_throw: FreeThrowBack | None = None  # the last free throw with another to come
    dunk: BallShot | None = None  # the last dunk thrown (render/dunk.py)
    call: Call | None = None  # the last call a referee signalled (render/referees.py)
    ref_speeds: dict[str, float] = field(default_factory=dict)  # ref id -> stride amount 0..1
    now: float = 0.0
    _seen: bool = False
    _ref_tick: float | None = None

    def observe(self, prev: GameState, cur: GameState, alpha: float) -> None:
        """Update from this frame's states; call once per frame before drawing."""
        now = visual_tick(prev, cur, alpha)
        dt = max(0.0, now - self.now) / TICK_HZ if self._seen else 0.0
        self.now = now
        if isinstance(prev.ball, BallFreeThrow) and isinstance(cur.ball, BallAtLine):
            self.free_throw = free_throw_back(prev.ball, cur.score != prev.score)
        if isinstance(cur.ball, BallShot) and cur.ball.dunk:
            self.dunk = cur.ball
        carrier = self.holder(shown_ball(prev, cur), cur)
        if carrier != self.carrier:
            self.carrier, self.carried_since, self.dribble = carrier, self.now, 0.0
            self.cross, self.moved, self.move_seen = None, None, None
            self.hand = self._hand_wanted(cur, 1.0)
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
            lean, crouch = lean_target(accel, height), crouch_target(stance_depth(cur, c), v, c.squared)
            if c.id in self.crouches:
                was = self.leans[c.id]
                lean = Point(ease(was.x, lean.x, dt, LEAN_EASE), ease(was.y, lean.y, dt, LEAN_EASE))
                crouch = ease(self.crouches[c.id], crouch, dt, CROUCH_EASE)
            self.leans[c.id], self.crouches[c.id] = lean, crouch
            if self.dunking(c) is None:
                self._track_jump(cur, c)
            else:
                self.takeoffs.pop(c.id, None)  # the dunk is his jump
            if c.id == carrier and self.since(self.carried_since) >= GATHER_SECONDS:
                # one bounce a stride at a run, the standing rhythm when set
                self.dribble += (1 - amount) * 2 * math.pi * dt / DRIBBLE_SECONDS + amount * step
        self._keep_hand(cur)
        if cur.crew is not None:
            self._track_refs(prev, cur, alpha)
        if self._seen and cur.shot_clock_ends not in (None, self.clock_ends):
            self.clock_started = self.now
        if self._seen and cur.score != self.score:
            self.basket = _basket(self.score, prev, cur, self.now)
        self.clock_ends, self.score, self._seen = cur.shot_clock_ends, cur.score, True

    def ball_side(self) -> float:
        """The carrier's dribble side: +1 his right hand, -1 his left, between them crossing."""
        if self.cross is None:
            return self.hand
        return cross_side(self.dribble, *self.cross, self.hand)

    def _hand_wanted(self, cur: GameState, hand: float) -> float:
        """The hand the carrier's dribble belongs in (`hand` if it is not a dribble)."""
        if not isinstance(cur.ball, BallHeld) or cur.ball.holder != self.carrier:
            return hand
        holder = cur.player(self.carrier)
        return dribble_hand(holder, ball_guard(cur, holder), hand)

    def _keep_hand(self, cur: GameState) -> None:
        """Land a crossover once the ball is in the other hand, and cross over again if the
        guard has got round to the ball's side (not straight after a move)."""
        if self.cross is not None and self.dribble >= self.cross[1]:
            self.cross = None
        if self.cross is None and self.since(self.moved) >= MOVE_HOLD_SECONDS \
                and self._hand_wanted(cur, self.hand) != self.hand:
            self._cross_over()

    def _cross_over(self) -> None:
        self.hand, self.cross = -self.hand, (self.dribble, cross_end(self.dribble))

    def _hear_move(self, events, cur: GameState) -> None:
        """Cross the carrier's dribble over on a move: a new `moved_at` on him, or a Crossed
        event for one the sim made and dueled within this tick (never seen in `moved_at`)."""
        if not isinstance(cur.ball, BallHeld) or cur.ball.holder != self.carrier:
            return
        moved_at = cur.player(self.carrier).moved_at
        crossed = any(isinstance(e, Crossed) and e.holder == self.carrier for e in events)
        if (moved_at is not None and moved_at != self.move_seen) or \
                (moved_at is None and crossed and self.move_seen is None):
            if self.cross is None:
                self._cross_over()
            self.moved = self.now
        self.move_seen = moved_at

    def _track_refs(self, prev: GameState, cur: GameState, alpha: float) -> None:
        """Stride phases for the referees, keyed by their ids, from how far each moved."""
        for ref in cur.crew.refs:
            floor = ref_floor(prev.crew, cur.crew, ref, alpha)
            last = self.floors.get(ref.id, floor)
            moved = last.distance_to(floor)
            seconds = max(self.since(self._ref_tick), 1e-6) if self._ref_tick is not None else 1.0
            amount = stride_amount(moved / seconds)
            self.strides[ref.id] = (self.strides.get(ref.id, 0.0)
                                    + phase_step(moved, REF_HEIGHT, max(amount, 0.2))) % (2 * math.pi)
            self.floors[ref.id] = floor
            self.ref_speeds[ref.id] = amount
        self._ref_tick = self.now

    def hear(self, events, cur: GameState) -> None:
        """Take this tick's events: the last one a referee signals becomes the call shown;
        a basket made through a foul becomes the and-1 shown; a move crosses the dribble over."""
        self._hear_move(events, cur)
        for event in events:
            call = call_for(event, cur, cur.tick - 1)
            if call is not None:
                self.call = call
            if is_and_one(event, cur):
                self.and_one = AndOne(cur.offense, event.shooter, cur.basket, cur.tick - 1)

    def coming_back(self, cur: GameState) -> FreeThrowBack | None:
        """The free throw on its way down and back to the shooter, while it is."""
        back = self.free_throw
        if back is None or not isinstance(cur.ball, BallAtLine) or back.over(self.now):
            return None
        return back

    def holder(self, shown: Ball, cur: GameState) -> str | None:
        """Who has the ball in his hands on screen (`ball_carrier`), but nobody while a
        free throw comes back to the shooter."""
        return None if self.coming_back(cur) else ball_carrier(shown, self.now)

    def dunking(self, p: Player) -> DunkPose | None:
        """`p`'s pose in the last dunk, while he is in it (render/dunk.py)."""
        dunk = self.dunk
        if dunk is None or dunk.shooter != p.id:
            return None
        flight = (dunk.arrival_tick - dunk.launch_tick) / TICK_HZ
        height = p.body.height_in / 12.0
        age = self.since(dunk.launch_tick)
        if age >= dunk_seconds(flight, height, dunk.made):
            return None
        return dunk_pose(age, flight, height, dunk.made)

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


def ball_carrier(ball: Ball, now: float | None = None) -> str | None:
    """Who has `ball` in his hands: the holder, the inbounder out of bounds, or a
    free-throw shooter at the line, and through his set shot until the release (at
    visual tick `now`)."""
    if isinstance(ball, BallHeld):
        return ball.holder
    if isinstance(ball, BallOut):
        return ball.inbounder
    if isinstance(ball, BallAtLine):
        return ball.shooter
    if isinstance(ball, BallFreeThrow) and now is not None and now < free_throw_release(ball):
        return ball.shooter
    return None


def _basket(before: Score, prev: GameState, cur: GameState, now: float) -> Basket:
    team = Team.HOME if cur.score.home != before.home else Team.AWAY
    points = cur.score[team] - before[team]
    rim = (cur.ball.start if isinstance(cur.ball, BallDead)
           else prev.ball.end if isinstance(prev.ball, BallFreeThrow | BallShot) else None)
    return Basket(team, points, rim, now)
