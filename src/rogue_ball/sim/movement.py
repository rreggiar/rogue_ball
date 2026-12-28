"""Player locomotion: "arrive" steering under speed and acceleration limits.

A player whose straight path to his target runs into an opponent's body steers for that
opponent's shoulder instead (the side he is already on), keeping his speed for the real
target. Whether he gets by is then a race: the opponent's own steering may cut him off,
and body contact (contact.py) stops him running through.

A route's waypoints are run through, not stopped at: a player slows into a waypoint only
as much as the turn there needs (`corner_speed`: none going straight on, to a stop for an
about-face), and takes the next waypoint once within PASS_THROUGH of the current one, so a
cut through the lane is one motion while a cut back out the way he came still stops. One
bodied off his line goes on once within MISSED_BY of it and already past it (moving away):
he does not circle back to touch it.

A defender far from his spot (over RECOVER_FROM: back to his man after helping, or a
closeout across the floor) sprints to it, as one getting back does; arriving at full tilt
leaves him unset (readiness.py), so the sprint buys ground, not a good contest.

A man with no job jogs (`jogging`, JOG of his pace): an offensive player off the ball
re-aligning to a spot of the shape (sim/spacing.py) while a teammate holds the ball in the
half court. Bringing it up (transition) he runs at his pace: the wings beat the ball up, so
the outlet's receiver catches it past half court (sim/breaks.py `wants_outlet`). Every job
runs at his pace: a cut, a screen, a roll, a post-up, a hand-off run, a relocation, a
play's part, meeting a pass, crashing the glass; a push sprints. In games, players spend
most of their time standing, walking and jogging, ~6% above 11.6 ft/s (ACB tracking,
Ibanez et al. 2023); the sim walked every man to his spot at his full pace, 14.5-17.5 ft/s
(user logs pickup03, tpe02, threat: 29% of the off-ball offense's half-court time above 11.6 ft/s).

Everyone minds the lines (`steer`, `inside`): he heads for his target kept INSIDE_LINES
inside them, and never runs at a line faster than he could stop INSIDE_LINES short of it
(the arrive rule again, against the line), so he slides along it rather than over it. A
foot on a line is out of bounds (court.FOOT): with the ball, a turnover (sim/bounds.py).
Only the inbounder, taking the ball out, means to cross; and a bump (contact.py) can
still put a man over.
"""

import math

from rogue_ball import court
from rogue_ball.court import Point
from rogue_ball.fastcopy import replace
from rogue_ball.sim.breaks import pushing, sprint_multiple
from rogue_ball.sim.driving import INSIDE_LINES
from rogue_ball.sim.spacing import _busy, still_cast
from rogue_ball.sim.state import BallDead, BallHeld, BallOut, GameState, Player
from rogue_ball.sim.transition import getting_back, running_back

ARRIVE_EPS = 0.1  # feet: within this, and slow enough, a player is snapped onto the target
LOOKAHEAD = 8.0  # feet: opponents farther along the path than this are not avoided yet
AVOID_MARGIN = 0.3  # feet of daylight kept when going around a body
PASS_THROUGH = 1.0  # feet: this close to a waypoint, a player on a route turns for the next
MISSED_BY = 3.0  # feet: this close and moving away from it, he has gone by the waypoint
RECOVER_FROM = 10.0  # feet: a defender this far from his spot sprints to it
JOG = 0.6  # of his pace: a man with no job jogs to his spot


def _length(v: Point) -> float:
    return math.hypot(v.x, v.y)


def detour(p: Player, opponents: tuple[Player, ...]) -> Point | None:
    """The shoulder of the nearest opponent blocking p's straight path, or None if clear."""
    dx, dy = p.target.x - p.position.x, p.target.y - p.position.y
    length = math.hypot(dx, dy)
    if length < ARRIVE_EPS:
        return None
    ux, uy = dx / length, dy / length
    blocker, blocker_along, blocker_side = None, math.inf, 0.0
    for o in opponents:
        rx, ry = o.position.x - p.position.x, o.position.y - p.position.y
        along = rx * ux + ry * uy
        side = ux * ry - uy * rx  # > 0: the opponent is left of the path
        clear = p.body.radius + o.body.radius + AVOID_MARGIN
        if 0.0 < along <= min(length, LOOKAHEAD) and abs(side) < clear and along < blocker_along:
            blocker, blocker_along, blocker_side = o, along, side
    if blocker is None:
        return None
    clear = p.body.radius + blocker.body.radius + AVOID_MARGIN
    away = -1.0 if blocker_side > 0 else 1.0  # pass on the side p is already on
    return Point(blocker.position.x - uy * clear * away, blocker.position.y + ux * clear * away)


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


def steer(p: Player, dt: float, aim: Point | None = None,
          inside: bool = False) -> tuple[Point, Point]:
    """Next (position, velocity): head for the target (via `aim`, if going around someone),
    slowing for his route's next turn, or to stop at its end. Minding the lines (`inside`),
    the target and the aim are kept INSIDE_LINES inside them and he runs at no line faster
    than he can stop short of it (`_short_of_lines`), braking for it before turning."""
    target = court.keep_inside(p.target, INSIDE_LINES) if inside else p.target
    dx, dy = target.x - p.position.x, target.y - p.position.y
    dist = math.hypot(dx, dy)
    max_dv = p.acceleration * dt
    if dist <= ARRIVE_EPS and _length(p.velocity) <= max_dv:
        return target, Point(0.0, 0.0)
    # fastest speed from which the player can still brake to a stop within `dist`
    speed = min(p.max_speed, math.sqrt(corner_speed(p) ** 2 + 2 * p.acceleration * dist))
    if aim is not None:
        aim = court.keep_inside(aim, INSIDE_LINES) if inside else aim
        dx, dy = aim.x - p.position.x, aim.y - p.position.y
        dist = math.hypot(dx, dy)
    desired = Point(dx / dist * speed, dy / dist * speed) if dist > 0 else Point(0.0, 0.0)
    braked, going = desired, p.velocity
    if inside:
        braked = _short_of_lines(p.position, desired, p.acceleration, dt)
        going = _short_of_lines(p.position, p.velocity, p.acceleration, dt)
    dvx, dvy = _within(braked.x - p.velocity.x, braked.y - p.velocity.y, max_dv,
                       going.x != p.velocity.x, going.y != p.velocity.y)
    vel = Point(p.velocity.x + dvx, p.velocity.y + dvy)
    pos = Point(min(max(p.position.x + vel.x * dt, -court.BASELINE_APRON),
                    court.LENGTH + court.BASELINE_APRON),
                min(max(p.position.y + vel.y * dt, -court.SIDELINE_APRON),
                    court.WIDTH + court.SIDELINE_APRON))
    return pos, vel


def in_the_way(state: GameState, p: Player) -> tuple[Player, ...]:
    """Opponents p steers around: all of them, except that a screener on his way to set a
    screen heads straight at the defender he means to hit."""
    return tuple(o for o in state.team(p.team.opponent)
                 if p.screen_for is None or o.assignment != p.screen_for)


def hold_ground(start: Point, vel: Point, rim: Point, pace: float, acceleration: float,
                dt: float) -> tuple[Point, Point]:
    """A contained handler's step from `start`: his velocity toward `rim` cut to `pace`,
    the ground his defender gives; across the floor or away from the rim he is free, but
    not over a line (`_short_of_lines`: cutting his run at the rim can turn it outward)."""
    to_rim = rim.distance_to(start)
    if to_rim == 0.0:
        return start, Point(0.0, 0.0)
    ux, uy = (rim.x - start.x) / to_rim, (rim.y - start.y) / to_rim
    excess = vel.x * ux + vel.y * uy - pace
    if excess > 0.0:
        vel = _short_of_lines(start, Point(vel.x - excess * ux, vel.y - excess * uy),
                              acceleration, dt)
    pos = Point(min(max(start.x + vel.x * dt, -court.BASELINE_APRON),
                    court.LENGTH + court.BASELINE_APRON),
                min(max(start.y + vel.y * dt, -court.SIDELINE_APRON),
                    court.WIDTH + court.SIDELINE_APRON))
    return pos, vel


def recovering(state: GameState, p: Player) -> bool:
    """`p` is a defender over RECOVER_FROM from his spot: he sprints to it."""
    return p.team is state.offense.opponent and p.position.distance_to(p.target) > RECOVER_FROM


def jogging(state: GameState, p: Player, cast: set[str]) -> bool:
    """`p` jogs: on offense in the half court, off the ball while a teammate holds it,
    with no job (`spacing._busy`, the play's `cast`)."""
    ball = state.ball
    return (p.team is state.offense and not state.transition and isinstance(ball, BallHeld)
            and ball.holder != p.id and not _busy(state, p, cast))


def passed(p: Player) -> bool:
    """He is through his waypoint: within PASS_THROUGH, or within MISSED_BY and moving away."""
    gap = p.position.distance_to(p.target)
    if gap <= PASS_THROUGH:
        return True
    away = (p.position.x - p.target.x) * p.velocity.x + (p.position.y - p.target.y) * p.velocity.y
    return gap <= MISSED_BY and away > 0


def update_movement(state: GameState, dt: float) -> GameState:
    """Move everyone one step; a player who has arrived takes the next waypoint of his route.
    A player held on a screen (or beaten on the ball), or a handler who has picked up his
    dribble, does not move, unless he is gathering a shot in stride (`gather.in_stride`); a pushing offense and
    a defense getting back sprint, as does any defender behind the play in transition (the ball or his man)
    (harder with more motor); a contained handler gains ground
    toward the rim only as fast as his defender gives it (`hold_ground`, `onball`).
    A man with no job jogs (`jogging`).
    Everyone but an inbounder taking the ball out minds the lines (`steer`)."""
    sprint = {team for team, on in ((state.offense, pushing(state)),
                                    (state.offense.opponent, getting_back(state))) if on}
    ball = state.ball
    stopped = (ball.holder if isinstance(ball, BallHeld) and ball.picked_up and not ball.stride
               else None)
    taking_out = ball.inbounder if isinstance(ball, BallDead | BallOut) else None
    cast = still_cast(state)
    players = []
    for p in state.players:
        if p.held_until > state.tick or p.id == stopped:
            players.append(replace(p, velocity=Point(0.0, 0.0)))
            continue
        sprints = p.team in sprint or running_back(state, p) or recovering(state, p)
        top = p.max_speed * (sprint_multiple(p) if sprints
                             else JOG if jogging(state, p, cast) else 1.0)
        mover = replace(p, max_speed=top)
        pos, vel = steer(mover, dt, detour(p, in_the_way(state, p)), inside=p.id != taking_out)
        if p.contained_until > state.tick:
            pos, vel = hold_ground(p.position, vel, state.basket, p.contain_pace,
                                   p.acceleration, dt)
        p = replace(p, position=pos, velocity=vel)
        if p.route and passed(p):
            p = replace(p, target=p.route[0], route=p.route[1:])
        elif p.rolling and pos == p.target:
            p = replace(p, rolling=False)
        players.append(p)
    return replace(state, players=tuple(players))
