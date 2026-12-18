"""Player locomotion: "arrive" steering under speed and acceleration limits.

A player whose straight path to his target runs into an opponent's body steers for that
opponent's shoulder instead (the side he is already on), keeping his speed for the real
target. Whether he gets by is then a race: the opponent's own steering may cut him off,
and body contact (contact.py) stops him running through.

A route's waypoints are run through, not stopped at: a player slows into a waypoint only
as much as the turn there needs (`corner_speed`: none going straight on, to a stop for an
about-face), and takes the next waypoint once within PASS_THROUGH of the current one, so a
cut through the lane is one motion while a cut back out the way he came still stops.

A defender far from his spot (over RECOVER_FROM: back to his man after helping, or a
closeout across the floor) sprints to it, as one getting back does; arriving at full tilt
leaves him unset (readiness.py), so the sprint buys ground, not a good contest.
"""

import math
from dataclasses import replace

from rogue_ball import court
from rogue_ball.court import Point
from rogue_ball.sim.breaks import pushing, sprint_multiple
from rogue_ball.sim.state import BallHeld, GameState, Player
from rogue_ball.sim.transition import getting_back, running_back

ARRIVE_EPS = 0.1  # feet: within this, and slow enough, a player is snapped onto the target
LOOKAHEAD = 8.0  # feet: opponents farther along the path than this are not avoided yet
AVOID_MARGIN = 0.3  # feet of daylight kept when going around a body
PASS_THROUGH = 1.0  # feet: this close to a waypoint, a player on a route turns for the next
RECOVER_FROM = 10.0  # feet: a defender this far from his spot sprints to it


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


def steer(p: Player, dt: float, aim: Point | None = None) -> tuple[Point, Point]:
    """Next (position, velocity): head for the target (via `aim`, if going around someone),
    slowing for his route's next turn, or to stop at its end."""
    dx, dy = p.target.x - p.position.x, p.target.y - p.position.y
    dist = math.hypot(dx, dy)
    max_dv = p.acceleration * dt
    if dist <= ARRIVE_EPS and _length(p.velocity) <= max_dv:
        return p.target, Point(0.0, 0.0)
    # fastest speed from which the player can still brake to a stop within `dist`
    speed = min(p.max_speed, math.sqrt(corner_speed(p) ** 2 + 2 * p.acceleration * dist))
    if aim is not None:
        dx, dy = aim.x - p.position.x, aim.y - p.position.y
        dist = math.hypot(dx, dy)
    desired = Point(dx / dist * speed, dy / dist * speed) if dist > 0 else Point(0.0, 0.0)
    dvx, dvy = desired.x - p.velocity.x, desired.y - p.velocity.y
    dv = math.hypot(dvx, dvy)
    if dv > max_dv:
        dvx, dvy = dvx / dv * max_dv, dvy / dv * max_dv
    vel = Point(p.velocity.x + dvx, p.velocity.y + dvy)
    pos = Point(min(max(p.position.x + vel.x * dt, -court.BASELINE_APRON),
                    court.LENGTH + court.BASELINE_APRON),
                min(max(p.position.y + vel.y * dt, 0.0), court.WIDTH))
    return pos, vel


def in_the_way(state: GameState, p: Player) -> tuple[Player, ...]:
    """Opponents p steers around: all of them, except that a screener on his way to set a
    screen heads straight at the defender he means to hit."""
    return tuple(o for o in state.team(p.team.opponent)
                 if p.screen_for is None or o.assignment != p.screen_for)


def hold_ground(start: Point, vel: Point, rim: Point, pace: float, dt: float) -> tuple[Point, Point]:
    """A contained handler's step from `start`: his velocity toward `rim` cut to `pace`,
    the ground his defender gives; across the floor or away from the rim he is free."""
    to_rim = rim.distance_to(start)
    if to_rim == 0.0:
        return start, Point(0.0, 0.0)
    ux, uy = (rim.x - start.x) / to_rim, (rim.y - start.y) / to_rim
    excess = vel.x * ux + vel.y * uy - pace
    if excess > 0.0:
        vel = Point(vel.x - excess * ux, vel.y - excess * uy)
    pos = Point(min(max(start.x + vel.x * dt, -court.BASELINE_APRON),
                    court.LENGTH + court.BASELINE_APRON),
                min(max(start.y + vel.y * dt, 0.0), court.WIDTH))
    return pos, vel


def recovering(state: GameState, p: Player) -> bool:
    """`p` is a defender over RECOVER_FROM from his spot: he sprints to it."""
    return p.team is state.offense.opponent and p.position.distance_to(p.target) > RECOVER_FROM


def update_movement(state: GameState, dt: float) -> GameState:
    """Move everyone one step; a player who has arrived takes the next waypoint of his route.
    A player held on a screen (or beaten on the ball), or a handler who has picked up his
    dribble, does not move, unless he is gathering a shot in stride (`gather.in_stride`); a pushing offense and
    a defense getting back sprint, as does any defender behind the play in transition (the ball or his man)
    (harder with more motor); a contained handler gains ground
    toward the rim only as fast as his defender gives it (`hold_ground`, `onball`)."""
    sprint = {team for team, on in ((state.offense, pushing(state)),
                                    (state.offense.opponent, getting_back(state))) if on}
    ball = state.ball
    stopped = (ball.holder if isinstance(ball, BallHeld) and ball.picked_up and not ball.stride
               else None)
    players = []
    for p in state.players:
        if p.held_until > state.tick or p.id == stopped:
            players.append(replace(p, velocity=Point(0.0, 0.0)))
            continue
        sprints = p.team in sprint or running_back(state, p) or recovering(state, p)
        top = p.max_speed * (sprint_multiple(p) if sprints else 1.0)
        mover = replace(p, max_speed=top)
        pos, vel = steer(mover, dt, detour(p, in_the_way(state, p)))
        if p.contained_until > state.tick:
            pos, vel = hold_ground(p.position, vel, state.basket, p.contain_pace, dt)
        p = replace(p, position=pos, velocity=vel)
        if p.route and pos.distance_to(p.target) <= PASS_THROUGH:
            p = replace(p, target=p.route[0], route=p.route[1:])
        elif p.rolling and pos == p.target:
            p = replace(p, rolling=False)
        players.append(p)
    return replace(state, players=tuple(players))
