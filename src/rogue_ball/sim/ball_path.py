"""How a loose ball moves: off the rim and the board, through the air, bouncing and rolling.

Pure physics in court feet (z: height above the floor) and seconds. A path is a run of
`Arc`s, each a flight under gravity (or, at the end, a roll slowing to rest) from a known
start; a new arc begins at every contact (rim, board, floor). `BallPath.at` gives where
the ball is at any time.

A miss (`off_the_rim`): the shot comes down at its entry angle at the speed that angle needs
from the shooter's release over the shot's distance, so a three arrives about twice as fast
across the floor as a five-footer. Each kind of shot has its own release and angle
(ARRIVALS, by how much of it is a jumper, shooting.jumper_share): a finish is laid up from
over his head and comes in flat and soft near the top of its arc, a floater or push shot is
lofted high over the hands and drops in steeply, a jumper comes in at 45 degrees. A finish,
and some short shots, from the bank zone (BANK_ANGLES off the board's face, where the glass
is the natural target) are banked: aimed at the spot on the board that sends the ball, off
the glass, down through the rim (`bank_spot`), the softer the higher it kisses the glass.
It arrives off the centre of the rim (or that spot) by an aiming error (AIM_LONG,
AIM_SIDE, growing with distance). From
there it is stepped (STEP) against the rim (a ring of RIM_RADIUS, its rod RIM_ROD) and the
backboard: each contact reflects the ball off the contact normal, keeping E_RIM or E_BOARD
of its speed into the surface and SLIDE_KEEP of its speed along it. An aim that drops
through is a make, so it is aimed again: the sim has already rolled a miss. Off the rim it
flies under gravity to the floor and bounces, each bounce keeping E_FLOOR of its speed
up and FLOOR_GRIP along the floor, until a bounce is too low to matter (ROLL_FROM); then
it rolls, slowing by ROLL_DECEL, to rest. So longer shots carom longer and faster, a ball
off the back rim comes back toward the shooter, one off the front rim pops up, and a
flat miss off the side keeps going.

A block (`off_the_block`): the blocker's hand meets the ball on its way up (before the
top of its arc, NBA rule 11), where his line to the shot crosses it, no farther than his
reach. His hand is a surface swinging at HAND_SPEED: the ball comes off it as off the rim
(E_HAND of its speed into it back out), plus the swing, away from his body and down by
SWAT_DOWN, sprayed by SWAT_SPRAY (a hand meets the ball at a glance as often as square).
It falls from there as any loose ball does, so a swat from the baseline side or a big
one goes out of bounds.

A strip (`off_the_strip`): the defender's hand knocks the ball from the handler's, at his
hip (STRIP_HEIGHT), away from the defender at STRIP_SPEED and a little down, sprayed by
STRIP_SPRAY; then it bounces and rolls like any loose ball. Nobody has it in hand until he
has read where it went (`clear`, the caller's reaction time).

A tip (`off_the_hand`): a pass the defender gets a hand to but cannot hold comes off his
hand as off the rim (E_HAND of its speed into it back out, SLIDE_KEEP of its speed along
it), his hand facing back along his reach to it, sprayed by TIP_SPRAY; so a pass he gets
the tips of his fingers to carries on, slowed, and one he meets square comes back off him.

The ball is out of bounds when it touches the floor on or over a line (NBA rule 8: the
lines are out), a bounce or the roll, or when it passes over the backboard; in the air
over a line it is still in play (`out` on the path). It cannot pass through the board:
the board's face (court.BACKBOARD_FROM_BASELINE) turns it back, and it is only behind
the board's plane under the board or wide of it.

Sizes: the rim 18 in across inside (RIM_RADIUS 0.75 ft), the ball 9.39 in across (29.5 in
around, BALL_RADIUS), the board 6 ft by 3.5 ft, its bottom 6 in under the rim (NBA rule 1).
E_FLOOR is the NBA's inflation rule: dropped from 6 ft (bottom of the ball) it must come back
to 49-54 in (top of the ball), i.e. 39.6-44.6 in of bottom height, sqrt(h / 72) = .74-.79.
The rest (E_RIM, E_BOARD, SLIDE_KEEP, FLOOR_GRIP, ROLL_DECEL, ROLL_FROM, ARRIVALS,
BANK_ANGLES, the aiming error, the block's E_HAND, HAND_SPEED, SWAT_DOWN and SWAT_SPRAY and the
strip's STRIP_HEIGHT, STRIP_SPEED, STRIP_DOWN and STRIP_SPRAY, the tip's TIP_SPRAY) are
placeholders.
"""

import math
import random
from dataclasses import dataclass

from rogue_ball import court
from rogue_ball.court import Point

G = 32.17  # feet per second squared
BALL_RADIUS = 0.39  # feet: 9.39 in across (NBA rule 1)
RIM_HEIGHT = 10.0  # feet
RIM_RADIUS = 0.75  # feet: 18 in across inside (NBA rule 1)
RIM_ROD = 0.026  # feet: radius of the rim's 5/8 in rod
BOARD_HALF_WIDTH = 3.0  # feet: a 6 ft board
BOARD_BOTTOM = 9.5  # feet: 6 in below the rim
BOARD_TOP = 13.0  # feet: 3.5 ft tall
RELEASE_HEIGHT = 8.0  # feet: where a jumper leaves the hand (render/elevation.py draws the same)
# placeholder: how each kind of shot comes to the rim, by how much of it is a jumper
# (shooting.jumper_share): (share, release height in feet, entry angle in degrees), joined by
# straight lines
ARRIVALS = ((0.0, RIM_HEIGHT, 35.0),  # a finish: from over his head, flat near its top
            (0.5, 9.0, 55.0),  # a floater or push shot: lofted over the hands
            (1.0, RELEASE_HEIGHT, 45.0))  # a jumper
BANK_ANGLES = (math.radians(30.0), math.radians(60.0))  # placeholder: the bank zone, off the
# normal to the board's face
AIM_LONG = (0.35, 0.012)  # placeholder: sd in feet along the shot (base, per foot of distance)
AIM_SIDE = (0.25, 0.006)  # placeholder: sd in feet across it
E_RIM = 0.55  # placeholder: speed into the rim kept, back out of it
E_BOARD = 0.65  # placeholder: the same off the backboard
SLIDE_KEEP = 0.85  # placeholder: speed along a contact surface kept through it
ROLLING_CONTACT = 0.5  # placeholder: ft/s into the rim or board under which it is rolling on it
E_FLOOR = 0.76  # NBA inflation rule (module notes)
FLOOR_GRIP = 0.9  # placeholder: speed along the floor kept through a bounce
ROLL_FROM = 2.0  # placeholder: ft/s up off a bounce below which it is rolling
ROLL_DECEL = 1.0  # placeholder: ft/s^2 a rolling ball slows by
E_HAND = 0.5  # placeholder: speed into a blocker's hand kept, back out of it
HAND_SPEED = 12.0  # placeholder: ft/s of the blocker's swing
SWAT_DOWN = math.radians(20.0)  # placeholder: how far down he swings at it
SWAT_SPRAY = math.radians(35.0)  # placeholder: sd of the swat's direction off square
STRIP_HEIGHT = 3.0  # placeholder: feet, the ball at his hip, dribbled or held
STRIP_SPEED = 10.0  # placeholder: ft/s a strip knocks it away at
STRIP_DOWN = math.radians(15.0)  # placeholder: how far down it is knocked
STRIP_SPRAY = math.radians(50.0)  # placeholder: sd of its direction off straight away
TIP_SPRAY = math.radians(30.0)  # placeholder: sd of his hand's facing off square to the ball
STEP = 0.002  # seconds per physics step near the rim
LEAD_IN = 0.2  # seconds before the rim the stepping starts, so the front rim can be hit
MAX_STEPPED = 3.0  # seconds of stepping before the ball is let fall
AIMS = 30  # aims tried for a miss before sending it off the back rim
CATCH_HEIGHT = 11.0  # feet: an average man's fingertips on a jump (shooting.jump_reach)


@dataclass(frozen=True)
class Arc:
    """From time `t`, the ball at (x, y, z) moving (vx, vy, vz): under gravity, or rolling
    (z on the floor) and slowing by ROLL_DECEL to rest."""

    t: float
    x: float
    y: float
    z: float
    vx: float
    vy: float
    vz: float
    rolling: bool = False

    def at(self, t: float) -> tuple[float, float, float]:
        dt = max(0.0, t - self.t)
        if self.rolling:
            speed = math.hypot(self.vx, self.vy)
            if speed == 0.0:
                return self.x, self.y, self.z
            dt = min(dt, speed / ROLL_DECEL)
            run = (speed * dt - ROLL_DECEL * dt * dt / 2) / speed
            return self.x + self.vx * run, self.y + self.vy * run, self.z
        return (self.x + self.vx * dt, self.y + self.vy * dt,
                self.z + self.vz * dt - G * dt * dt / 2)


@dataclass(frozen=True)
class BallPath:
    """A loose ball's whole path. `clear`: when it last touched the rim or board (it is not
    to be touched before, NBA rule 11). `out`: when it touches the floor out of bounds
    (None: it comes to rest inside), and it stays there."""

    rim: Point
    arcs: tuple[Arc, ...]
    clear: float = 0.0
    out: float | None = None
    hz: int = 20  # ticks a second: `since` turns a tick into the path's time

    def since(self, tick: int, launch_tick: int) -> float:
        """The path's time at `tick`, the ball having come off at `launch_tick` (t = 0)."""
        return (tick - launch_tick) / self.hz

    def playable(self, t: float) -> bool:
        """It may be touched: off the rim and board for good, and not in the cylinder over
        the rim (NBA rule 11, basket interference)."""
        if t < self.clear:
            return False
        x, y, z = self.at(t)
        over = math.hypot(x - self.rim.x, y - self.rim.y) < RIM_RADIUS + BALL_RADIUS
        return not (over and z > RIM_HEIGHT - BALL_RADIUS)

    def arc_at(self, t: float) -> Arc:
        arc = self.arcs[0]
        for a in self.arcs:
            if a.t > t:
                break
            arc = a
        return arc

    def at(self, t: float) -> tuple[float, float, float]:
        """(x, y, z) at time `t`; after `out`, where it went out."""
        if self.out is not None:
            t = min(t, self.out)
        return self.arc_at(t).at(t)

    def point(self, t: float) -> Point:
        x, y, _ = self.at(t)
        return Point(x, y)

    def height(self, t: float) -> float:
        return self.at(t)[2]


def on_the_floor(t: float, x: float, y: float, vx: float, vy: float,
                 vz: float) -> tuple[list[Arc], float | None]:
    """The bounces and the roll of a ball that comes down on the floor at (x, y) at time
    `t` moving (vx, vy, vz), vz < 0; and when it touches out of bounds (None: never)."""
    arcs: list[Arc] = []
    while True:
        if not court.inside_lines(Point(x, y)):
            return arcs, t
        up = -vz * E_FLOOR
        vx, vy = vx * FLOOR_GRIP, vy * FLOOR_GRIP
        if up < ROLL_FROM:
            arcs.append(Arc(t, x, y, BALL_RADIUS, vx, vy, 0.0, rolling=True))
            return arcs, _rolled_out(t, x, y, vx, vy)
        arcs.append(Arc(t, x, y, BALL_RADIUS, vx, vy, up))
        flight = 2 * up / G
        x, y, t, vz = x + vx * flight, y + vy * flight, t + flight, -up


def _rolled_out(t: float, x: float, y: float, vx: float, vy: float) -> float | None:
    """When a ball rolling from (x, y) at time `t` reaches a line (None: it stops first)."""
    speed = math.hypot(vx, vy)
    if speed == 0.0:
        return None
    ux, uy = vx / speed, vy / speed
    run = math.inf  # feet along the roll to the nearest line ahead
    for along, at, lo, hi in ((ux, x, 0.0, court.LENGTH), (uy, y, 0.0, court.WIDTH)):
        if along > 0:
            run = min(run, (hi - at) / along)
        elif along < 0:
            run = min(run, (lo - at) / along)
    if run > speed * speed / (2 * ROLL_DECEL):
        return None
    run += 1e-6  # onto the line, past rounding
    return t + (speed - math.sqrt(max(0.0, speed * speed - 2 * ROLL_DECEL * run))) / ROLL_DECEL


def falling(t: float, x: float, y: float, z: float, vx: float, vy: float,
            vz: float) -> tuple[list[Arc], float | None]:
    """A ball in free flight from (x, y, z) at `t` with nothing left to hit but the floor:
    its flight, then `on_the_floor`."""
    drop = z - BALL_RADIUS
    land = (vz + math.sqrt(max(0.0, vz * vz + 2 * G * drop))) / G
    flight = Arc(t, x, y, z, vx, vy, vz)
    rest, out = on_the_floor(t + land, x + vx * land, y + vy * land, vx, vy, vz - G * land)
    return [flight, *rest], out


def _reflect(v: tuple[float, float, float], n: tuple[float, float, float],
             keep: float) -> tuple[float, float, float]:
    """`v` off a surface with unit normal `n`: `keep` of the speed into it comes back out,
    SLIDE_KEEP of the speed along it carries on. Under ROLLING_CONTACT into it, it is not a
    bounce but the ball rolling on the surface: it stays on it and keeps its speed along it,
    so a ball settling on the rim rolls off it (or in) as gravity takes it, rather than
    losing its roll to a run of tiny bounces and coming to rest on the rod."""
    into = v[0] * n[0] + v[1] * n[1] + v[2] * n[2]
    along = (v[0] - into * n[0], v[1] - into * n[1], v[2] - into * n[2])
    if -into < ROLLING_CONTACT:
        return along
    return tuple(SLIDE_KEEP * a - keep * into * c for a, c in zip(along, n))


def _rim_normal(p: list[float], rim: Point) -> tuple[float, float, float] | None:
    """The unit normal from the rim's rod to the ball's centre, if they touch."""
    dx, dy = p[0] - rim.x, p[1] - rim.y
    rho = math.hypot(dx, dy)
    qx, qy = (rim.x + RIM_RADIUS, rim.y) if rho == 0.0 else \
        (rim.x + RIM_RADIUS * dx / rho, rim.y + RIM_RADIUS * dy / rho)
    nx, ny, nz = p[0] - qx, p[1] - qy, p[2] - RIM_HEIGHT
    gap = math.sqrt(nx * nx + ny * ny + nz * nz)
    if gap >= BALL_RADIUS + RIM_ROD or gap == 0.0:
        return None
    return nx / gap, ny / gap, nz / gap


def board_x(rim: Point) -> float:
    """The x of the backboard's face behind `rim`."""
    behind = court.RIM_FROM_BASELINE - court.BACKBOARD_FROM_BASELINE
    return rim.x - behind if rim.x < court.HALF_LENGTH else rim.x + behind


def _on_board(p: list[float], rim: Point) -> bool:
    """The ball touches the board's face."""
    face = board_x(rim)
    toward = 1.0 if rim.x > face else -1.0  # the face looks toward the rim
    return -BALL_RADIUS < (p[0] - face) * toward < BALL_RADIUS \
        and abs(p[1] - rim.y) <= BOARD_HALF_WIDTH + BALL_RADIUS \
        and BOARD_BOTTOM - BALL_RADIUS <= p[2] <= BOARD_TOP + BALL_RADIUS


def past_the_board(p: list[float], v: list[float], rim: Point) -> bool:
    """Falling on from `p` at `v`, it can no longer meet the board: moving away from it,
    already under it, or wide of it."""
    toward = 1.0 if rim.x > board_x(rim) else -1.0
    return v[0] * toward >= 0 or p[2] + BALL_RADIUS < BOARD_BOTTOM \
        or abs(p[1] - rim.y) > BOARD_HALF_WIDTH + BALL_RADIUS


def arrival(jumper: float) -> tuple[float, float]:
    """(release height in feet, entry angle in radians) of a shot `jumper` of the way from a
    finish (0) to a jumper (1): ARRIVALS, joined by straight lines."""
    for (j0, h0, a0), (j1, h1, a1) in zip(ARRIVALS, ARRIVALS[1:]):
        if jumper <= j1:
            f = min(1.0, max(0.0, (jumper - j0) / (j1 - j0)))
            return h0 + (h1 - h0) * f, math.radians(a0 + (a1 - a0) * f)
    return ARRIVALS[-1][1], math.radians(ARRIVALS[-1][2])


def entry(distance: float, rise: float = RIM_HEIGHT - RELEASE_HEIGHT,
          angle: float = math.radians(45.0)) -> tuple[float, float]:
    """(across the floor, down) in ft/s of a shot from `distance` feet as it comes down at
    `angle` onto a target `rise` feet above its release (a jumper's, at the rim, by default)."""
    distance = max(distance, 1.0)
    flight = math.sqrt(2 * max(0.1, rise + distance * math.tan(angle)) / G)
    across = distance / flight
    return across, across * math.tan(angle)


def banked(shot_from: Point, rim: Point, jumper: float, rng: random.Random) -> bool:
    """He uses the glass: from the bank zone, a finish always, a jumper never, a short shot
    in between (by its jumper share)."""
    off_normal = math.atan2(abs(shot_from.y - rim.y), abs(shot_from.x - rim.x))
    if not BANK_ANGLES[0] <= off_normal <= BANK_ANGLES[1] or jumper >= 1.0:
        return False
    return rng.random() >= jumper


def bank_spot(shot_from: Point, rim: Point,
              jumper: float) -> tuple[float, float, float, float, float, float]:
    """Where a bank shot from `shot_from` meets the glass so that, off it, it drops through
    the centre of the rim: (y, z) of the ball's centre then (x is a radius off the face),
    its speed (across, down) coming in, and, from there, its speed across the floor and
    down at the rim (to turn an aiming error at the rim into one on the glass).

    Off the glass the ball keeps E_BOARD of its speed into the board and SLIDE_KEEP along
    it, so the spot is where the shot's line and the line back out to the rim meet those
    shares (a closed form across the board), and its height is what the ball drops on the
    way back out to the rim. The incoming speed depends on that height (its rise), so the
    two are solved together, a few rounds."""
    release, angle = arrival(jumper)
    toward = 1.0 if rim.x > board_x(rim) else -1.0
    face = board_x(rim) + toward * BALL_RADIUS  # the ball's centre on the glass
    w, run = abs(rim.x - face), max(abs(shot_from.x - face), 0.1)
    k = w * SLIDE_KEEP / (E_BOARD * run)
    y = (rim.y + k * shot_from.y) / (1.0 + k)
    distance = math.hypot(run, y - shot_from.y)
    z = RIM_HEIGHT + 1.0
    for _ in range(8):
        across, down = entry(distance, z - release, angle)
        out_across = across * math.hypot(E_BOARD * run, SLIDE_KEEP * (y - shot_from.y)) / distance
        t = math.hypot(w, rim.y - y) / out_across
        z = RIM_HEIGHT + SLIDE_KEEP * down * t + G * t * t / 2
    return y, z, across, down, out_across, SLIDE_KEEP * down + G * t


def step_off(rim: Point, p: list[float], v: list[float],
             t: float) -> tuple[list[Arc], float, str, list[float], list[float], float]:
    """Step the ball from `p`, `v` at `t` against the rim and board until it is free of them
    (falling below the rim, and away from or under the board) or MAX_STEPPED. Returns the
    arcs (one per contact, the first from the start), the last contact's time, how it
    ended ("made": it dropped through the rim; "over": it passed over the board, out of
    bounds, NBA rule 8; "free"), and the ball's position, velocity and time then."""
    arcs = [Arc(t, *p, *v)]
    last = t
    face = board_x(rim)
    end = t + MAX_STEPPED
    while t < end:
        before_z = p[2]
        p = [p[0] + v[0] * STEP, p[1] + v[1] * STEP, p[2] + v[2] * STEP - G * STEP * STEP / 2]
        v = [v[0], v[1], v[2] - G * STEP]
        t += STEP
        rho = math.hypot(p[0] - rim.x, p[1] - rim.y)
        if before_z >= RIM_HEIGHT > p[2] and rho < RIM_RADIUS:
            return arcs, last, "made", p, v, t
        toward = 1.0 if rim.x > face else -1.0
        if (p[0] - face) * toward < 0 <= (p[0] - v[0] * STEP - face) * toward \
                and abs(p[1] - rim.y) <= BOARD_HALF_WIDTH and p[2] > BOARD_TOP:
            return arcs, last, "over", p, v, t
        hit = None
        n = _rim_normal(p, rim)
        if n is not None and v[0] * n[0] + v[1] * n[1] + v[2] * n[2] < 0:
            hit = _reflect(tuple(v), n, E_RIM)
        elif _on_board(p, rim):
            if v[0] * toward < 0:
                hit = _reflect(tuple(v), (toward, 0.0, 0.0), E_BOARD)
        if hit is not None:
            v = list(hit)
            arcs.append(Arc(t, *p, *v))
            last = t
        falling_past_rim = p[2] < RIM_HEIGHT - BALL_RADIUS - RIM_ROD and v[2] < 0
        if falling_past_rim and past_the_board(p, v, rim):
            break
    return arcs, last, "free", p, v, t


def in_front(shot_from: Point, rim: Point) -> Point:
    """Where a shot from `shot_from` comes at `rim` from: from behind the rim's line (under
    the board, a reverse) the board is in the way, so it comes up on the court side, as from
    his spot mirrored across that line."""
    toward = 1.0 if rim.x > board_x(rim) else -1.0
    if (shot_from.x - rim.x) * toward >= 0.0:
        return shot_from
    return Point(2.0 * rim.x - shot_from.x, shot_from.y)


def off_the_rim(shot_from: Point, rim: Point, rng: random.Random,
                jumper: float = 1.0) -> BallPath:
    """A missed shot from `shot_from`, `jumper` of the way from a finish to a jumper
    (shooting.jumper_share; a free throw is a jumper): its path from the rim (t = 0 as it
    reaches the rim's height, or the glass on a bank) to rest or out of bounds. See the
    module notes."""
    shot_from = in_front(shot_from, rim)
    distance = shot_from.distance_to(rim)
    release, angle = arrival(jumper)
    across, down = entry(distance, RIM_HEIGHT - release, angle)
    a = shot_from.angle_to(rim) if distance > 0 else 0.0
    ux, uy = math.cos(a), math.sin(a)
    bank = banked(shot_from, rim, jumper, rng)
    if bank:
        by, bz, across, down, out_across, out_down = bank_spot(shot_from, rim, jumper)
        face = board_x(rim) + (1.0 if rim.x > board_x(rim) else -1.0) * BALL_RADIUS
        a = shot_from.angle_to(Point(face, by))
        ux, uy = math.cos(a), math.sin(a)
    for _ in range(AIMS):
        long = rng.gauss(0.0, AIM_LONG[0] + AIM_LONG[1] * distance)
        side = rng.gauss(0.0, AIM_SIDE[0] + AIM_SIDE[1] * distance)
        if bank:  # off the glass: long at the rim is high on the glass, side is across it
            cx, cy, cz = face, by + side, bz + long * out_down / out_across
        else:
            cx, cy, cz = rim.x + long * ux - side * uy, rim.y + long * uy + side * ux, RIM_HEIGHT
        p = [cx - across * ux * LEAD_IN, cy - across * uy * LEAD_IN,
             cz + down * LEAD_IN - G * LEAD_IN * LEAD_IN / 2]
        v = [across * ux, across * uy, -down + G * LEAD_IN]  # back up the arc
        arcs, last, ended, p, v, t = step_off(rim, p, v, -LEAD_IN)
        if ended == "over":
            return BallPath(rim, tuple(arcs), max(last, 0.0), t)
        if ended == "free":
            rest, out = falling(t, *p, *v)
            return BallPath(rim, tuple(arcs + rest), max(last, 0.0), out)
    # every aim dropped through (rare): it comes off the back of the rim, back at him
    back = RIM_RADIUS + BALL_RADIUS
    rest, out = falling(0.0, rim.x + back * ux, rim.y + back * uy, RIM_HEIGHT,
                        -across * ux * E_RIM, -across * uy * E_RIM, down * E_RIM)
    return BallPath(rim, tuple(rest), 0.0, out)


def off_the_block(shot_from: Point, rim: Point, blocker: Point, reach: float, jumper: float,
                  rng: random.Random, release: float | None = None) -> BallPath:
    """A shot from `shot_from` at `rim` (`jumper` of the way from a finish to a jumper)
    blocked by a man at `blocker` who can reach `reach` feet off the shooter: its path off
    his hand (t = 0) to rest or out of bounds. `release`: feet up it left the shooter's
    hand (default the shot's own, ARRIVALS). See the module notes."""
    shot_from = in_front(shot_from, rim)
    distance = shot_from.distance_to(rim)
    usual, angle = arrival(jumper)
    release = usual if release is None else release
    across, down = entry(distance, RIM_HEIGHT - release, angle)
    rise = -down + G * max(distance, 1.0) / across  # up, as it leaves his hand
    a = shot_from.angle_to(rim) if distance > 0 else 0.0
    ux, uy = math.cos(a), math.sin(a)
    along = (blocker.x - shot_from.x) * ux + (blocker.y - shot_from.y) * uy
    top = across * max(rise, 0.0) / G  # feet out to the top of its arc
    s = min(max(along, 0.5), reach, max(top, 0.5))
    t = s / across
    x, y, z = shot_from.x + ux * s, shot_from.y + uy * s, release + rise * t - G * t * t / 2
    v = (across * ux, across * uy, rise - G * t)
    square = math.atan2(y - blocker.y, x - blocker.x) if blocker.distance_to(Point(x, y)) > 0.1 \
        else a + math.pi  # on top of the ball: back at the shooter
    for _ in range(AIMS):
        out = square + rng.gauss(0.0, SWAT_SPRAY)
        n = (math.cos(out) * math.cos(SWAT_DOWN), math.sin(out) * math.cos(SWAT_DOWN),
             -math.sin(SWAT_DOWN))
        off = v
        if off[0] * n[0] + off[1] * n[1] + off[2] * n[2] < 0:  # into his hand: back off it
            off = _reflect(off, n, E_HAND)
        off = [c + HAND_SPEED * k for c, k in zip(off, n)]
        # near the rim it may still meet the rim or the board
        arcs, last, ended, p, w, t = step_off(rim, [x, y, z], off, 0.0)
        if ended == "over":
            return BallPath(rim, tuple(arcs), last, t)
        if ended == "free":
            rest, gone = falling(t, *p, *w)
            return BallPath(rim, tuple(arcs + rest), last, gone)
    # every swat dropped it through the rim (rare): it is knocked straight down
    arcs, gone = falling(0.0, x, y, z, 0.0, 0.0, -HAND_SPEED)
    return BallPath(rim, tuple(arcs), 0.0, gone)


def off_the_strip(holder: Point, stripper: Point, rim: Point, clear: float,
                  rng: random.Random) -> BallPath:
    """The ball knocked from the hands of a man at `holder` by one at `stripper`: its path
    (t = 0 at the strip) to rest or out of bounds, not to be had before `clear`. See the
    module notes."""
    away = math.atan2(holder.y - stripper.y, holder.x - stripper.x) \
        if holder.distance_to(stripper) > 0.1 else rng.uniform(-math.pi, math.pi)
    away += rng.gauss(0.0, STRIP_SPRAY)
    flat = STRIP_SPEED * math.cos(STRIP_DOWN)
    arcs, gone = falling(0.0, holder.x, holder.y, STRIP_HEIGHT, flat * math.cos(away),
                         flat * math.sin(away), -STRIP_SPEED * math.sin(STRIP_DOWN))
    return BallPath(rim, tuple(arcs), clear, gone)


def off_the_hand(at: Point, z: float, v: tuple[float, float, float], defender: Point,
                 rim: Point, clear: float, rng: random.Random) -> BallPath:
    """A pass at `at`, `z` feet up, flying at `v`, tipped by a man at `defender`: its path
    (t = 0 at the tip) to rest or out of bounds, not to be had before `clear`. See the
    module notes."""
    square = math.atan2(defender.y - at.y, defender.x - at.x) if at.distance_to(defender) > 0.1 \
        else math.atan2(-v[1], -v[0])  # on top of him: square back along the pass
    out = square + rng.gauss(0.0, TIP_SPRAY)
    n = (math.cos(out), math.sin(out), 0.0)  # his palm, facing the ball's way into him
    off = _reflect(v, n, E_HAND) if v[0] * n[0] + v[1] * n[1] < 0 else v
    arcs, gone = falling(0.0, at.x, at.y, max(z, BALL_RADIUS), *off)
    return BallPath(rim, tuple(arcs), clear, gone)
