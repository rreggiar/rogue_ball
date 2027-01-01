"""Player locomotion: "arrive" steering under speed and acceleration limits.

A player reads the bodies around him, opponents and teammates, HORIZON seconds ahead: if
the way he wants to go would meet one (`time_to_contact`, from both men's velocities), he
sidesteps across the closing line to the side the prediction puts him on, keeping his speed
(`anticipate`), so two men crossing each give a little and pass instead of colliding. What
the dodge does not clear, body contact (contact.py) resolves as a collision, and a man
touching a body does not run on into it (`_into_bodies`): he slides along it. A body he
means to hit he does not dodge: a screener heads straight at his man (`in_the_way`).

A route's waypoints are run through, not stopped at: a player slows into a waypoint only
as much as the turn there needs (`corner_speed`: none going straight on, to a stop for an
about-face), and takes the next waypoint once within PASS_THROUGH of the current one, so a
cut through the lane is one motion while a cut back out the way he came still stops. One
bodied off his line goes on once within MISSED_BY of it and already past it (moving away):
he does not circle back to touch it.

How fast he goes is his gait (sim/gait.py), a share of his pace. A defender far from his
spot (over RECOVER_FROM: back to his man after helping, or a closeout across the floor)
sprints to it, as one behind the play in transition does, unless he is in transition ahead of the ball
(`transition.ahead_of_play`: he runs); arriving at full tilt leaves him unset
(readiness.py), so the sprint buys ground, not a good contest. A push or a get-back call
makes the sprint available, not forced (`racing`): the ball takes it, and a man in a race
takes it when his lead is thinner than his motor's cushion (`takes_sprint`: motor picks who
sprints as well as how fast); the rest go on time or run.

A real burst goes at his pace (`bursting`): a run at the rim (a drive, a cut, a dive, a
back read), a roll, coming off a screen set for him (`using_screen`), a screener running to
screen for a man who is bursting (Spain's back screen on the roll), a handler's move; on
defense the ball's man (mirroring him, and the closeout while the pass is in the air),
help, a trap, a load, a lane jump, clearing the lane on a three-seconds count, and the man
of anyone bursting (trailing a cutter); while a shot or a loose ball is up, only the men
in its race (`in_the_race`: the crashers, the box-outs, the men going after it; the rest
run); and a pass's receiver who would not meet it at his run. A burst in a duel with the
ball (`in_duel`: the ball's man, his defender, help, a trap, a load) is his pace; any other
burst, and a man boxing out (sim/boxout.py), goes at his pace tilted by his motor (sim/gait.py
`effort`). Every other job runs (RUN of his pace,
12.5 ft/s at 16): a screen, a post-up, a hand-off run, a relocation, a play's move,
off-ball defense, bringing it up without a push (the wings and the ball run alike, so the
outlet's receiver still catches it past half court, sim/breaks.py `wants_outlet`). A man
with no job jogs (`jogging`, JOG of his pace): an offensive player off the ball re-aligning
to a spot of the shape (sim/spacing.py) while a teammate holds the ball in the half court.
A man the offense's action needs goes on time (`deadline`, sim/gait.py `on_time`): the
play's next step waiting on him, or the ball up and him a step off the shape, now, at his
pace; on the bring-up, timed to the handler's arrival; so only a drift within a step jogs.
In games players spend most of their time standing, walking and jogging, ~6% above 11.6
ft/s (ACB tracking, Ibanez et al. 2023); the sim ran every job at its full pace, 14.5-17.5
ft/s, the tracking sprint band (feature/realistic-movement, docs/working_plan.md).

Everyone minds the lines (`steer`, `inside`): he heads for his target kept INSIDE_LINES
inside them, and never runs at a line faster than he could stop INSIDE_LINES short of it
(the arrive rule again, against the line), so he slides along it rather than over it. A
foot on a line is out of bounds (court.FOOT): with the ball, a turnover (sim/bounds.py).
Only the inbounder, taking the ball out, means to cross; and a bump (contact.py) can
still put a man over.
"""

import itertools
import math

from rogue_ball import court
from rogue_ball.court import Point
from rogue_ball.fastcopy import replace
from rogue_ball.sim.breaks import SPRINT_MOTOR_K, _lane, pushing, sprint_multiple
from rogue_ball.sim.defense import chop
from rogue_ball.sim.dribble import dribbling, footwork
from rogue_ball.sim.driving import INSIDE_LINES
from rogue_ball.sim.gait import (
    RECOVER_FROM,
    effort,
    jog_share,
    on_time,
    run_share,
    run_speed,
    sprint_speed,
)
from rogue_ball.sim.glass import glass_roles
from rogue_ball.sim.hips import BACKPEDAL, SLIDE, in_gait, in_stance, stance_gait
from rogue_ball.sim.possession import SETTLED_WITHIN
from rogue_ball.sim.profile import tilt
from rogue_ball.sim.screens import knows_of, round_screen
from rogue_ball.sim.spacing import _busy, still_cast
from rogue_ball.sim.state import (
    BallDead,
    BallHeld,
    BallInFlight,
    BallLoose,
    BallOut,
    BallShot,
    GameState,
    Player,
)
from rogue_ball.sim.three_seconds import INSIDE_HOLD
from rogue_ball.sim.transition import ahead_of_play, getting_back, running_back
from rogue_ball.sim.vision import sees

ARRIVE_EPS = 0.1  # feet: within this, and slow enough, a player is snapped onto the target
HORIZON = 1.0  # seconds ahead a player reads a body coming at him. Placeholder
AVOID_MARGIN = 0.3  # feet of daylight kept when going around a body
TOUCHING = 1e-6  # feet between bodies: contact.py leaves met bodies just touching
PASS_THROUGH = 1.0  # feet: this close to a waypoint, a player on a route turns for the next
MISSED_BY = 3.0  # feet: this close and moving away from it, he has gone by the waypoint
A_STEP = 3.0  # placeholder: feet: a free man farther than this off his spot is out of the offense
CLOSING = 1.0  # feet per second: a handler closing on the rim slower than this is not bringing it up
RACE_CUSHION = 0.5  # placeholder seconds: a lead thinner than this (by his motor) takes the sprint
RIM_RUN = 5.0  # feet from the rim: a run to a spot this close is a run at the rim (CUT_STOP 4,
#   DRIVE_STOP 3; the blocks, 9 ft, are not)


def _length(v: Point) -> float:
    return math.hypot(v.x, v.y)


def time_to_contact(p: Player, v: Point, o: Player) -> float | None:
    """Seconds until `p`, going at `v`, would touch `o` going on as he is (within the summed
    radii and AVOID_MARGIN); 0 if already that close and closing; None if never."""
    rx, ry = o.position.x - p.position.x, o.position.y - p.position.y
    wx, wy = v.x - o.velocity.x, v.y - o.velocity.y  # p's velocity relative to o
    reach = p.body.radius + o.body.radius + AVOID_MARGIN
    closing = rx * wx + ry * wy
    c = rx * rx + ry * ry - reach * reach
    if c <= 0.0:
        return 0.0 if closing > 0.0 else None
    a = wx * wx + wy * wy
    disc = closing * closing - a * c
    if a == 0.0 or closing <= 0.0 or disc < 0.0:
        return None
    return (closing - math.sqrt(disc)) / a


def _reading_time(p: Player, now: Point, stop: Point) -> float:
    """How far ahead p reads bodies coming: HORIZON, or less if he stops at `stop` (the spot
    he steers to, inside the lines) before then with no route on from it, since he will not
    be where he would meet a man beyond it."""
    pace = _length(now)
    if p.route or pace == 0.0:
        return HORIZON
    return min(HORIZON, p.position.distance_to(stop) / pace)


def anticipate(p: Player, v: Point, bodies: tuple[Player, ...], stop: Point) -> Point:
    """`v`, p's desired velocity, turned off every one of the `bodies` he would meet
    before he stops or within HORIZON seconds (`_reading_time`, `time_to_contact`), going
    on as both are moving now (his momentum, not his wish, says where he will be: a man
    turning round still carries his run). Each turn is the least that misses that body
    (`_off_the_cone`), the soonest applied last so it wins. Passing behind a man crossing
    his path, in front of one moving away, around a man standing: all are where the
    prediction puts him, so no side is a rule. Everyone moving does this, so two players
    closing share the dodge. A defender does not swerve round the man he guards: that is
    the body he means to meet (`separate` takes the contact), as a screener heads at the
    defender he means to hit (`in_the_way`), and a man posting up backs into the man on
    him and spins round him on his body (sim/post.py)."""
    speed = _length(v)
    if speed == 0.0:
        return v
    now = p.velocity
    reading = _reading_time(p, now, stop)
    coming = sorted((t, i) for i, o in enumerate(bodies)
                    if o.id != p.assignment  # the man he guards: he means to meet him
                    and not ((p.posting or p.drop_step is not None)  # nor a post man
                             and o.team is not p.team)  # the man on him, backing in or spinning
                    and (t := time_to_contact(p, now, o)) is not None and t < reading)
    for _, i in reversed(coming):
        v = _off_the_cone(p, v, bodies[i], now)
    return v


def _off_the_cone(p: Player, v: Point, o: Player, now: Point) -> Point:
    """`v` kept out of the cone of velocities that would carry p into `o` (relative to o,
    the directions within the angle his reach subtends; a half-plane once they are that
    close): unchanged if it already misses, else turned onto the cone's edge nearer it (on
    his momentum's side if he wants to go dead at o), the least change that clears, at the
    speed he wants if that edge allows it. A man alongside only stops closing and slides along;
    one dead ahead is gone round just wide enough. p takes the whole dodge: sharing it (the
    reciprocal velocity obstacle) assumes the other man gives way half, and when he does
    not, both under-dodge into each other."""
    speed = _length(v)
    rx, ry = o.position.x - p.position.x, o.position.y - p.position.y
    r = math.hypot(rx, ry)
    if r < 1e-9:
        return v
    ax, ay = rx / r, ry / r  # toward o
    reach = p.body.radius + o.body.radius  # touching: where `free_spot` lets him stand
    half = math.asin(reach / r) if r > reach else math.pi / 2
    ox, oy = o.velocity.x, o.velocity.y  # the cone's apex
    wx, wy = v.x - ox, v.y - oy  # what he wants, relative to the apex
    w = math.hypot(wx, wy)
    if w < 1e-9 or math.acos(max(-1.0, min(1.0, (wx * ax + wy * ay) / w))) >= half:
        return v
    cross = ax * wy - ay * wx  # the edge nearer his wish: the least change
    if abs(cross) < 1e-9:  # wished dead on: the side his momentum takes him, left for a tie
        cross = ax * (now.y - oy) - ay * (now.x - ox)
    turn = half if cross >= 0.0 else -half
    ex = ax * math.cos(turn) - ay * math.sin(turn)  # the cone's edge on that side
    ey = ax * math.sin(turn) + ay * math.cos(turn)
    b = ox * ex + oy * ey
    disc = b * b - (ox * ox + oy * oy) + speed * speed
    along = -b + math.sqrt(disc) if disc >= 0.0 else -1.0  # along the edge at his speed
    if along <= 0.0:
        along = max(0.0, wx * ex + wy * ey)  # o too quick that way: the nearest miss
    return Point(ox + ex * along, oy + ey * along)


def corner_speed(p: Player) -> float:
    """The speed p can carry through his target onto the next leg of his route: his top
    speed scaled by how little he turns there (cosine of the turn; 0 past a right angle)."""
    if not p.route:
        return 0.0
    ax, ay = p.target.x - p.position.x, p.target.y - p.position.y
    bx, by = p.route[0].x - p.target.x, p.route[0].y - p.target.y
    a, b = math.hypot(ax, ay), math.hypot(bx, by)
    if a == 0 or b == 0:
        return 0.0
    return p.max_speed * max(0.0, (ax * bx + ay * by) / (a * b))


def _short_of_lines(at: Point, v: Point, acceleration: float, dt: float) -> Point:
    """`v` with its run at each line cut to the speed from which, after this step's
    stride, he can still stop INSIDE_LINES short of it (v*dt + v^2/2a = room)."""
    def cap(room: float) -> float:
        room = max(room, 0.0)
        return acceleration * (math.sqrt(dt * dt + 2.0 * room / acceleration) - dt)

    vx = max(v.x, -cap(at.x - INSIDE_LINES)) if v.x < 0 else \
        min(v.x, cap(court.LENGTH - INSIDE_LINES - at.x))
    vy = max(v.y, -cap(at.y - INSIDE_LINES)) if v.y < 0 else \
        min(v.y, cap(court.WIDTH - INSIDE_LINES - at.y))
    return Point(vx, vy)


def _within(dvx: float, dvy: float, max_dv: float,
            first_x: bool, first_y: bool) -> tuple[float, float]:
    """The change of velocity (dvx, dvy) cut to max_dv; the axes braking for a line
    (`first_x`, `first_y`) are served first, so a turn does not eat the braking."""
    bx, by = (dvx if first_x else 0.0), (dvy if first_y else 0.0)
    b = math.hypot(bx, by)
    if b >= max_dv:
        return bx / b * max_dv, by / b * max_dv
    rx, ry = dvx - bx, dvy - by
    r, left = math.hypot(rx, ry), math.sqrt(max_dv * max_dv - b * b)
    if r > left:
        rx, ry = rx / r * left, ry / r * left
    return bx + rx, by + ry


def _into_bodies(p: Player, v: Point, bodies: tuple[Player, ...]) -> Point:
    """`v`, p's desired velocity, not run on into any of the `bodies` he is touching: along
    the line to each, he closes no faster than that body gives (moves away along it). Across
    the line he is free, so he slides along him."""
    for o in bodies:
        rx, ry = o.position.x - p.position.x, o.position.y - p.position.y
        d = math.hypot(rx, ry)
        if d == 0.0 or d > p.body.radius + o.body.radius + TOUCHING:
            continue
        nx, ny = rx / d, ry / d
        limit = max(o.velocity.x * nx + o.velocity.y * ny, 0.0)
        closing = v.x * nx + v.y * ny
        if closing > limit:
            v = Point(v.x - nx * (closing - limit), v.y - ny * (closing - limit))
    return v


def _at_most(v: Point, top: float) -> Point:
    """`v` no faster than `top`."""
    s = _length(v)
    return v if s <= top else Point(v.x / s * top, v.y / s * top)


def _cut_to(v: Point, dvx: float, dvy: float, most: float) -> tuple[float, float]:
    """The change of velocity (dvx, dvy) to `v` with the part that turns or stops his run
    cut to `most`; the part that speeds him up along it is free (the dribble costs the cut,
    not the burst: sim/dribble.py `footwork`). A man standing still has no run to turn."""
    s = _length(v)
    if s == 0.0:
        return dvx, dvy
    ux, uy = v.x / s, v.y / s
    gain = max(dvx * ux + dvy * uy, 0.0)
    rx, ry = dvx - gain * ux, dvy - gain * uy
    r = math.hypot(rx, ry)
    if r > most:
        rx, ry = rx / r * most, ry / r * most
    return gain * ux + rx, gain * uy + ry


def free_spot(p: Player, spot: Point, bodies: tuple[Player, ...]) -> Point:
    """`spot`, or, if one of the `bodies` stands on it (nearer than their summed radii), the
    nearest place to it he can stand: that body's edge on the spot's side (his own side if
    the body stands dead on it). No one stands where another man is; he arrives beside him
    instead of running into him, going round him if the spot lies beyond (`anticipate`)."""
    for o in bodies:
        reach = p.body.radius + o.body.radius
        if o.position.distance_to(spot) < reach:
            away = spot if o.position.distance_to(spot) > 1e-9 else p.position
            gap = o.position.distance_to(away)
            if gap == 0.0:
                return spot
            return Point(o.position.x + (away.x - o.position.x) / gap * reach,
                         o.position.y + (away.y - o.position.y) / gap * reach)
    return spot


def steer(p: Player, dt: float, inside: bool = False,
          bodies: tuple[Player, ...] = (), back: float = BACKPEDAL,
          cut: float = 1.0, slide: float = SLIDE, plan: float = 1.0) -> tuple[Point, Point]:
    """Next (position, velocity): head for the target, slowing for his route's next turn,
    or to stop at its end (beside a body standing on it: `free_spot`), stepping round the
    `bodies` he sees coming (`anticipate`) and
    not running on into any he is touching (`_into_bodies`), neither faster than he could
    still stop at the target (a dodge turns his run; it does not undo his braking). Minding the
    lines (`inside`), the target is kept INSIDE_LINES inside them and he runs
    at no line faster than he can stop short of it (`_short_of_lines`), braking for it
    before turning. He runs in his gait (sim/hips.py `in_gait`), backpedalling at `back`
    of his pace and sliding at `slide` of it. Only `cut` of his acceleration turns or stops his run (`_cut_to`: a
    dribbler's handle), so he brakes at that share for his stop and the lines. He plans his stop
    at `plan` of that braking (a closer's chop steps, sim/defense.py `chop`): below 1 he
    slows sooner than he must and arrives balanced."""
    target = free_spot(p, p.target, bodies)
    target = court.keep_inside(target, INSIDE_LINES) if inside else target
    dx, dy = target.x - p.position.x, target.y - p.position.y
    dist = math.hypot(dx, dy)
    max_dv, brake = p.acceleration * dt, p.acceleration * cut
    if dist <= ARRIVE_EPS and _length(p.velocity) <= brake * dt:
        return target, Point(0.0, 0.0)
    # fastest speed from which the player can still brake to a stop within `dist`
    speed = min(p.max_speed, math.sqrt(corner_speed(p) ** 2 + 2 * brake * plan * dist))
    desired = Point(dx / dist * speed, dy / dist * speed) if dist > 0 else Point(0.0, 0.0)
    desired = _into_bodies(p, anticipate(p, desired, bodies, target), bodies)
    desired = _at_most(desired, speed)  # a dodge turns his run, it does not undo his braking
    desired = in_gait(p.squared, desired, p.max_speed, back, slide)
    braked, going = desired, p.velocity
    if inside:
        braked = _short_of_lines(p.position, desired, brake, dt)
        going = _short_of_lines(p.position, p.velocity, brake, dt)
    dvx, dvy = _within(braked.x - p.velocity.x, braked.y - p.velocity.y, max_dv,
                       going.x != p.velocity.x, going.y != p.velocity.y)
    dvx, dvy = _cut_to(p.velocity, dvx, dvy, brake * dt)
    vel = Point(p.velocity.x + dvx, p.velocity.y + dvy)
    pos = Point(min(max(p.position.x + vel.x * dt, -court.BASELINE_APRON),
                    court.LENGTH + court.BASELINE_APRON),
                min(max(p.position.y + vel.y * dt, -court.SIDELINE_APRON),
                    court.WIDTH + court.SIDELINE_APRON))
    return pos, vel


def in_the_way(state: GameState, p: Player) -> tuple[Player, ...]:
    """Bodies p steers around: everyone else on the floor, except a set screen of the
    other side's that he neither sees (`sees`) nor knows is there (`knows_of`): a defender
    with his back to it runs into it, and that contact is the screen. A screener on his way
    to set a screen heads straight at the defender he means to hit."""
    return tuple(o for o in state.players
                 if o.id != p.id
                 and (not o.screen_set or o.team is p.team or sees(p, o.position)
                      or knows_of(state, p, o))
                 and (p.screen_for is None or o.team is p.team
                      or o.assignment != p.screen_for))


def recovering(state: GameState, p: Player) -> bool:
    """`p` is a defender over RECOVER_FROM from his spot: he sprints to it, unless he is
    ahead of the ball in transition (`ahead_of_play`)."""
    return p.team is state.offense.opponent \
        and p.position.distance_to(p.target) > RECOVER_FROM and not ahead_of_play(state, p)


def rim_run(state: GameState, p: Player) -> bool:
    """`p` is running at the rim (his target or a waypoint is within RIM_RUN of it), or out
    from under it (he is within RIM_RUN: a cut through goes on at speed)."""
    rim = state.basket
    return any(q.distance_to(rim) <= RIM_RUN for q in (p.position, p.target, *p.route))


def _misses_at_a_run(state: GameState, p: Player, ball: BallInFlight, dt: float) -> bool:
    """`p`, the receiver, would not reach his target by the catch at his run."""
    left = max(0, ball.arrival_tick - state.tick) * dt
    return p.position.distance_to(p.target) > run_speed(p) * left


def _bursting_offense(state: GameState, p: Player, dt: float) -> bool:
    ball = state.ball
    if isinstance(ball, BallInFlight) and ball.receiver == p.id:
        return rim_run(state, p) or _misses_at_a_run(state, p, ball, dt)
    if isinstance(ball, BallHeld) and ball.holder == p.id and (
            p.moved_at is not None or p.drop_step is not None):  # a move, or the spin (sim/post.py)
        return True
    return (p.rolling or p.came_off is not None or using_screen(state, p)
            or rim_run(state, p))


def using_screen(state: GameState, p: Player) -> bool:
    """A screen is set for `p`, on the ball or off it (a pin-down, a stagger, floppy): he
    comes off it, the play's timed burst (sim/screens.py, sim/offscreens.py)."""
    return any(q.screen_for == p.id and q.screen_set for q in state.team(p.team))


def in_the_race(state: GameState) -> set[str]:
    """Who races for a ball that is up: on a shot, the shooting team's crashers under its
    glass call (sim/glass.py); loose, the men going after it (`BallLoose.chasing`); and
    either way, each box-out's two men. The rest have other jobs and run them."""
    ball = state.ball
    racing = {m for b in state.boxing for m in (b.defender, b.man)}
    if isinstance(ball, BallShot):
        racing |= {p.id for p in glass_roles(state, ball.shooter, ball.start.distance_to(ball.end))[0]}
    elif isinstance(ball, BallLoose):
        racing |= ball.chasing
    return racing


def in_duel(state: GameState) -> set[str | None]:
    """Who is in a duel with the ball: its man (the holder, or the man it is thrown to) and
    the defense stopping him (his man, help, a trap, a load). Their bursts are their pace
    whatever their motor; the rest of the bursts are as hard as his motor takes him."""
    ball = state.ball
    on_ball = (ball.holder if isinstance(ball, BallHeld)
               else ball.receiver if isinstance(ball, BallInFlight) else None)
    if on_ball is None:
        return set()
    duel = {on_ball} | {d.id for d in state.team(state.offense.opponent) if d.assignment == on_ball}
    if state.helping is not None:
        duel |= {state.helping.helper, state.helping.rotator, state.helping.backfill,
                 state.helping.low}
    if state.trapping is not None:
        duel |= {state.trapping.trapper, state.trapping.rotator}
    if state.loading is not None:
        duel |= {state.loading.low, state.loading.splitter}
    return duel


def bursting(state: GameState, dt: float) -> set[str | None]:
    """Who goes at his pace this tick, a real burst: see the module docstring."""
    ball = state.ball
    if isinstance(ball, BallShot | BallLoose):
        return set(in_the_race(state))
    burst = {p.id for p in state.team(state.offense) if _bursting_offense(state, p, dt)}
    burst |= {q.id for q in state.team(state.offense)  # a screen timed to a burst (Spain's)
              if q.screen_for in burst and not q.screen_set}
    on_ball = (ball.holder if isinstance(ball, BallHeld)
               else ball.receiver if isinstance(ball, BallInFlight) else None)
    jobs = {on_ball, *burst}
    if isinstance(ball, BallInFlight) and ball.read is not None:
        burst.add(ball.read.defender)
    if state.helping is not None:
        burst |= {state.helping.helper, state.helping.rotator, state.helping.backfill,
                  state.helping.low}
    if state.trapping is not None:
        burst |= {state.trapping.trapper, state.trapping.rotator}
    if state.loading is not None:
        burst |= {state.loading.low, state.loading.splitter}
    burst |= {d.id for d in state.team(state.offense.opponent)  # beating his count out
              if d.cleared_on is not None and d.in_lane_since is not None}
    burst |= {d.id for d in state.team(state.offense.opponent) if d.assignment in jobs}
    return burst


def jogging(state: GameState, p: Player, cast: set[str]) -> bool:
    """`p` jogs: on offense in the half court, off the ball while a teammate holds it,
    with no job (`spacing._busy`, the play's `cast`)."""
    ball = state.ball
    return (p.team is state.offense and not state.transition and isinstance(ball, BallHeld)
            and ball.holder != p.id and not _busy(state, p, cast))


def way_left(p: Player) -> float:
    """Feet `p` has still to go: to his target and on along his route."""
    stops = (p.position, p.target, *p.route)
    return sum(a.distance_to(b) for a, b in itertools.pairwise(stops))


def deadline(state: GameState, p: Player, dt: float, cast: set[str]) -> float | None:
    """Seconds until the offense's action needs `p`, off the ball, where he is going; None
    if nothing waits on him. The running play's next step waiting on him (its trigger is
    his) needs him now; one waiting on the clock (`after`) needs the play's men moving by
    the time it runs out. Bringing the ball up (held short of SETTLED_WITHIN), everyone's
    spot is needed when the handler gets there, at the speed he is closing on the rim; once
    it is up, a man going to a spot of the shape (free, or sent there by an alignment call or
    a relocation, not by the play) more than A_STEP off it is out of the offense and is
    needed now, while one within a step drifts (`jogging`). A man with a job the play is not
    waiting on runs it (sim/gait.py)."""
    ball = state.ball
    if p.team is not state.offense or not isinstance(ball, BallHeld) or ball.holder == p.id:
        return None
    running = state.play
    if running is not None and running.index < len(running.play.steps) and p.id in running.cast:
        trigger = running.play.steps[running.index].trigger
        by = running.cast[trigger.by - 1] if trigger.by and trigger.by <= len(running.cast) else None
        if by == p.id:
            return 0.0
        if trigger.kind == "after":
            return max(0.0, trigger.seconds - (state.tick - running.step_tick) * dt)
    handler = state.player(ball.holder)
    to_rim = handler.position.distance_to(state.basket)
    if to_rim <= SETTLED_WITHIN:  # the ball is up: the shape is needed now
        shape = not _busy(state, p, cast) or (p.sent and p.id not in cast)
        return 0.0 if shape and way_left(p) > A_STEP else None
    ux, uy = ((state.basket.x - handler.position.x) / to_rim,
              (state.basket.y - handler.position.y) / to_rim)
    closing = handler.velocity.x * ux + handler.velocity.y * uy
    return (to_rim - SETTLED_WITHIN) / closing if closing > CLOSING else None


def gait_shares(state: GameState, dt: float) -> dict[str, float]:
    """Each man's top speed this tick as a share of his pace (sim/gait.py): a sprint (a
    race the team's push or get-back call needs him to win, `racing`; getting back behind
    the play; recovering), a box-out or a loose ball he is after at his effort, a
    burst (`bursting`: a duel with the ball at his pace, any other at his effort), on time for a man the action needs (`deadline`, `on_time`), else a
    jog (`jogging`) or a run, by his effort. A
    defender chasing a man on time keeps up with him: he goes at the man's share, if more."""
    cast = still_cast(state)
    burst = bursting(state, dt)
    duel = in_duel(state)
    boxers = {b.defender for b in state.boxing}
    chasers = state.ball.chasing if isinstance(state.ball, BallLoose) else frozenset()
    shares: dict[str, float] = {}
    timed: dict[str, float] = {}  # men on time, and their shares
    for p in sorted(state.players, key=lambda q: q.team is not state.offense):
        if racing(state, p) or running_back(state, p) or recovering(state, p):
            shares[p.id] = sprint_multiple(p)
        elif p.id in boxers or p.id in chasers:
            shares[p.id] = effort(p)  # boxing out, or after a loose ball: as hard as his motor takes him
        elif p.id in burst:  # a duel with the ball at his pace; the rest by his motor
            shares[p.id] = 1.0 if p.id in duel else effort(p)
        else:
            eta = deadline(state, p, dt, cast)
            if eta is not None:
                timed[p.id] = on_time(p, way_left(p), eta)
            share = timed.get(p.id) or (jog_share(p) if jogging(state, p, cast) else run_share(p))
            shares[p.id] = max(share, timed.get(p.assignment, 0.0) if p.assignment else 0.0)
    return shares


def takes_sprint(p: Player, lead: float) -> bool:
    """`p`, a sprint on offer, takes it: his lead in his race (seconds he would beat his rival
    by at a run) is thinner than his motor's cushion (RACE_CUSHION, tilted by motor as the
    sprint is): a big motor keeps sprinting a lead a small one would coast."""
    return lead < RACE_CUSHION * tilt(p.profile.motor, SPRINT_MOTOR_K)


def _lead(p: Player, spot: Point, rival: Player) -> float:
    """Seconds `p`, at his run, beats `rival`, at his sprint, to `spot` by."""
    return rival.position.distance_to(spot) / sprint_speed(rival) \
        - p.position.distance_to(spot) / run_speed(p)


def racing(state: GameState, p: Player) -> bool:
    """`p` takes the sprint his team's call offers, for a race that needs it. On a push: the
    ball (its holder, or the man it is thrown to), and a lane filler ahead of his defender
    (nearer the rim; with no man on him, the defender nearest his lane) whose lead to his
    lane is thin (`takes_sprint`). On a get-back call: a defender ahead of the ball whose
    lead to his spot over his man (else the ball) is thin. Men behind the play sprint whatever
    the call (`running_back`); the rest go on time or run (`gait_shares`)."""
    ball, rim = state.ball, state.basket
    if p.team is state.offense and pushing(state):
        if (isinstance(ball, BallHeld) and ball.holder == p.id) \
                or (isinstance(ball, BallInFlight) and ball.receiver == p.id):
            return True
        lane = _lane(state, p, ball.holder if isinstance(ball, BallHeld) else None)
        if lane is None or p.target != lane:
            return False
        defense = state.team(p.team.opponent)
        rival = next((d for d in defense if d.assignment == p.id), None) \
            or min(defense, key=lambda d: d.position.distance_to(lane))
        return p.position.distance_to(rim) < rival.position.distance_to(rim) \
            and takes_sprint(p, _lead(p, lane, rival))
    if p.team is state.offense.opponent and getting_back(state):
        rival = state.player(p.assignment) if p.assignment is not None else (
            state.player(ball.holder) if isinstance(ball, BallHeld) else None)
        return rival is not None and takes_sprint(p, _lead(p, p.target, rival))
    return False


def passed(p: Player) -> bool:
    """He is through his waypoint: within PASS_THROUGH, or within MISSED_BY and moving away."""
    gap = p.position.distance_to(p.target)
    if gap <= PASS_THROUGH:
        return True
    away = (p.position.x - p.target.x) * p.velocity.x + (p.position.y - p.target.y) * p.velocity.y
    return gap <= MISSED_BY and away > 0


def update_movement(state: GameState, dt: float,
                    only: frozenset[str] | None = None) -> GameState:
    """Move everyone one step; a player who has arrived takes the next waypoint of his route.
    A man still reacting (`held_until`: beaten on the ball, faked) takes no new step: he
    brakes on the run he had, wherever it carries him; one off his feet (`aloft_until`,
    biting on a fake) cannot even brake, and flies on at the speed he left the floor. A handler who has
    picked up his dribble, unless he is gathering a shot in stride (`gather.in_stride`),
    takes no step but the ones that stop him: he brakes at his acceleration, his target
    where he is each tick, and comes to rest his braking distance on (`Player.pull_up`,
    v^2 / 2a: 5.5 ft for a slot-1 guard at 17.5 ft/s). A stop is never instant. A push or a get-back
    call offers the sprint to the men whose race needs it (`racing`), and any defender behind the play in
    transition (the ball or his man) sprints (harder with more motor); a man backing down in the post closes on the man on his back
    only as fast as that man gives (`_into_bodies`; the push is sim/post.py `back_down`).
    Every step runs in
    the man's gait (sim/hips.py: slower across and backward than ahead of his hips, and
backward slower still for the ball's defender in stance).
    A real burst goes at his pace (`bursting`), a man the action needs on time goes as fast
    as that takes (`deadline`), a man with no job jogs (`jogging`), and every other job
    runs (sim/gait.py, `gait_shares`). A dribbler turns and stops his run with only his
    handle's share of his acceleration (sim/dribble.py `footwork`); a closer stopping short
    plans his stop at CHOP of his (sim/defense.py `chop`: chop steps, braking sooner).
    Everyone but an inbounder taking the ball out minds the lines (`steer`). `only`: move
    just these men, the rest standing as they are (a what-if run, sim/autopilot.py)."""
    ball = state.ball
    stopped = (ball.holder if isinstance(ball, BallHeld) and ball.picked_up and not ball.stride
               else None)
    taking_out = ball.inbounder if isinstance(ball, BallDead | BallOut) else None
    shares = gait_shares(state, dt)
    players = []
    for p in state.players:
        if only is not None and p.id not in only:
            players.append(p)
            continue
        if p.aloft_until > state.tick:  # off his feet: nothing to push against
            pos = Point(min(max(p.position.x + p.velocity.x * dt, -court.BASELINE_APRON),
                            court.LENGTH + court.BASELINE_APRON),
                        min(max(p.position.y + p.velocity.y * dt, -court.SIDELINE_APRON),
                            court.WIDTH + court.SIDELINE_APRON))
            players.append(replace(p, position=pos))
            continue
        if p.held_until > state.tick:  # beaten, faked, sealed: no new step, no base
            pos, vel = steer(replace(p, target=p.position, route=()), dt,
                             inside=p.id != taking_out)  # he brakes on the run he had
            players.append(replace(p, position=pos, velocity=vel))
            continue
        if p.id == stopped:  # no step but the ones that stop him: he brakes where he is
            p = replace(p, target=p.position, route=())
        mover = replace(p, max_speed=p.max_speed * shares[p.id])
        way = round_screen(state, p)
        if way != p.target:  # round a screen on the way, carrying his speed through it
            mover = replace(mover, target=way, route=(p.target, *p.route))
        bodies = in_the_way(state, p)
        slide, back = stance_gait(p) if in_stance(state, p) is not None else (SLIDE, BACKPEDAL)
        cut = footwork(p) if dribbling(state, p) else 1.0
        pos, vel = steer(mover, dt, inside=p.id != taking_out, bodies=bodies, back=back,
                         cut=cut, slide=slide, plan=chop(p))
        p = replace(p, position=pos, velocity=vel)
        if p.route and passed(p):
            p = replace(p, target=p.route[0], route=p.route[1:])
        elif p.rolling and pos == p.target:
            p = replace(p, rolling=False)
            if court.foot_in_paint(p.target, state.basket):  # a roll that ends in the lane
                p = replace(p, inside=p.target, inside_until=state.tick + round(INSIDE_HOLD / dt))
        players.append(p)
    return replace(state, players=tuple(players))
