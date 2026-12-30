"""Keeping the floor spaced: the offense holds its alignment as a living shape.

In the half court, every offensive player without a job keeps re-aligning to his team's
alignment spots. A job is the ball (or the throw-in), a part still to come in a running
play (`still_cast`) or the run it sent him on (`Player.sent`: a move or pop, or his run to
a newly called alignment's spot, until he gets there), a screen, a roll, a post-up, a hand-off run or a cut (a route), or the end
of a roll in the lane, held while a teammate keeps the ball (`Player.inside`, sim/three_seconds.py). The rest
drift, lift and fill: as teammates vacate spots, the free men rotate into them, and when
a man's job ends he rejoins the shape (user, 2026-12-18: "the offensive alignments always
re-aligning, based on awareness, to maintain the alignment spacing and formation"). A
free man headed somewhere off the set re-aligns on his next look: a run that is a job has
a route or a play part.

Each free man looks up on his own clock, every REFILL_EVERY seconds for an average
player, sooner the more aware he is (awareness, REFILL_K: x1.28 to x0.78), so a roller or
driver lingers a beat where he ended up, a careless one longer (user, 2026-12-17). On a
look:

- A man with a job claims the spot nearest where his job ends (his last waypoint), if it
  is within CLAIM_NEAR: a popper's corner, a cutter's exit. A free man not looking keeps
  the spot he is on or heading to.
- The ball-handler is different: his target is where he is dribbling toward, and a steer
  points him at the boundary, so it is a direction, not a place he is going to stand.
  He claims the spot he stands on, or one within CLAIM_NEAR of the point DRIBBLE_AHEAD
  feet ahead of him, and his lane runs only that far. Shooters wait for the kick-out:
  the corner man does not leave because the ball is pointed at his corner from 30 ft.
  He leaves when the drive comes at him, on a cut, or when a play sends him (coordinator,
  2026-12-21, from the user's "corner man too eager to rotate when he needed to stay
  there to get the pass and shoot"). In the NBA the corners are the last spots to empty.
- So a looking man standing in an open corner (within CLAIM_NEAR of a corner spot: an
  out within the corner three's straight line) holds it, whatever spot he was heading
  for, and he is read first so a teammate on his way there re-reads instead. Only the man
  nearest the corner holds it: one passing near a corner a teammate stands in, on a tick
  the teammate is not looking, does not (user log overnight.jsonl, 2026-12-22: two men
  in one corner). He leaves it
  on a read: when it is in the way of the action (the drive or a job's run comes at him),
  when a play or cut sends him (a job), or when a teammate's job claims it.
- A looking man misreads the floor with odds MISREAD x (1 - awareness): he heads for the
  spot nearest him that nobody stands on, blind to where teammates are going and to the
  action, and so is late or clogs a spot a teammate is taking.
- The others read it: together they take the open spots that make the sum of their
  squared walks least, so the outs slide one spot each rather than one man crossing the
  floor. A spot within ACTION_LANE_HALF_WIDTH of a running action's path (a job's route,
  a screen's user's run to his screener) costs IN_THE_WAY feet more: they space around the
  action, out of its lanes, and never touch the cast. A walk across the ball (passing in front
  of the handler or a man whose screen for him is set, within AROUND, or anywhere within CLEAR,
  nearer than he already is) costs CROSS feet more, so a man re-aligns away from the ball,
  to a spot on his own side, even if the shape is briefly off (user, 2026-12-21: "players
  should re-align away from the action whenever possible"). A man heading for a spot
  re-reads it once the ball is in his way.
- One who must still cross goes round the back (so does a man a play sends to a spot): BEHIND feet behind the handler, on the
  far side from the rim (a man in front of the ball on the other side goes out beside it
  first), then on to his spot. This is checked every tick (`steer_clear`), not only on his look: when a
  pass makes a new handler or the handler comes into a man's way, he turns at once.

Spots are the alignment's (sim/alignments.py, `slot_spot`); the computer's players use
this same rule.

A cutter comes back to the alignment spot nearest where he left (`home_spot`), or, if a
teammate stands on it (a corner man who held his corner), to the empty spot nearest it
(`come_back`): the man on the spot does not clear it for him. One who
cuts through (`cut_through`) comes out instead at the far end of the outs (the perimeter
spots, OUT_FROM feet or more from the rim) on the other side of the rim from where he
left, and each out between slides one spot back toward the spot he left, skipping the
ball-handler and anyone busy. An inside cutter just comes back.
"""

import logging
import math
import random
from itertools import pairwise, permutations

from rogue_ball import court
from rogue_ball.court import Point, keep_inside
from rogue_ball.fastcopy import replace
from rogue_ball.sim.alignments import ALIGNMENTS
from rogue_ball.sim.possession import slot_spot
from rogue_ball.sim.profile import tilt
from rogue_ball.sim.state import BallHeld, BallOut, GameState, Player

log = logging.getLogger(__name__)

REFILL_EVERY = 1.0  # seconds between looks
REFILL_K = 0.5  # awareness: an aware man looks up sooner
ON_SPOT = 2.0  # feet: this close to a spot is on it, to his target is there
OUT_FROM = 20.0  # feet from the rim: a spot this far out is on the perimeter
CLAIM_NEAR = 6.0  # feet: a man with a job ending this near a spot will stand on it
ACTION_LANE_HALF_WIDTH = 5.0  # feet either side of an action's path: a spot there is in its way
LANE_EDGE = 1e-6  # feet: the spot a man leaves is exactly ACTION_LANE_HALF_WIDTH from his
# lane's start (`_ahead`), and float rounding decided whether it was in his way (moving the
# corner spot from 23.0 to 23.5 ft made it 4.999999999999997 ft: in). It is not.
IN_THE_WAY = 20.0  # feet of walk a spot in the action's way is worth avoiding
MISREAD = 0.5  # a look misreads with odds MISREAD x (1 - awareness): placeholder
DRIBBLE_AHEAD = 12.0  # feet: how far ahead of the ball-handler his run claims and clears
AROUND = 6.0  # feet: a walk passing this near the ball's rim side (handler or screen) crosses it
CLEAR = 3.0  # feet: a walk passing this near the ball anywhere, even round its back, crosses it
CROSS = 40.0  # feet of walk a walk across the ball is worth avoiding: placeholder
BEHIND = 8.0  # feet behind the handler (away from the rim) a man goes round the ball


def still_cast(state: GameState) -> set[str]:
    """Players a running play still has a part for: their role acts, is screened for, or
    triggers a step yet to come, or receives (comes for a hand-off or off its off-ball
    screens: he holds where he got to for the catch until the play ends)."""
    running = state.play
    if running is None:
        return set()
    roles = set(running.play.receiver_roles)
    for step in running.play.steps[running.index:]:
        if step.trigger.by is not None:
            roles.add(step.trigger.by)
        for action in step.actions:
            roles.add(action.role)
            if action.screen_for is not None:
                roles.add(action.screen_for)
    return {running.cast[r - 1] for r in roles if r <= len(running.cast)}


def _has_ball(state: GameState, p: Player) -> bool:
    """He holds it, or is taking it out to throw it in."""
    ball = state.ball
    return ((isinstance(ball, BallHeld) and ball.holder == p.id)
            or (isinstance(ball, BallOut) and ball.inbounder == p.id))


def _busy(state: GameState, p: Player, cast: set[str] | None = None) -> bool:
    """He has a job: the ball, a part in the play (or the run it sent him on), a screen,
    roll, post, hand-off or cut, or the spot his roll ended on (`Player.inside`)."""
    cast = still_cast(state) if cast is None else cast
    return (p.id in cast or _has_ball(state, p) or p.screen_for is not None or p.rolling
            or p.inside is not None
            or p.posting or p.handoff_from is not None or bool(p.route)
            or (p.sent and p.position.distance_to(p.target) > ON_SPOT))


def _walking(state: GameState, p: Player) -> bool:
    """He is only walking to a spot: no ball, screen, roll (or its end), post, hand-off or
    route."""
    return not (_has_ball(state, p) or p.screen_for is not None or p.rolling
                or p.inside is not None or p.posting or p.handoff_from is not None or p.route)


def looks_up(p: Player, tick: int, tick_hz: int) -> bool:
    """This is a tick he looks for a spot: every REFILL_EVERY seconds, sooner if aware."""
    every = round(REFILL_EVERY * tick_hz / tilt(p.profile.awareness, REFILL_K))
    return tick % max(1, every) == 0


def _nearest_on(at: Point, a: Point, b: Point) -> Point:
    """The point of the segment from `a` to `b` nearest `at`."""
    dx, dy = b.x - a.x, b.y - a.y
    span = dx * dx + dy * dy
    t = 0.0 if span == 0 else max(0.0, min(1.0, ((at.x - a.x) * dx + (at.y - a.y) * dy) / span))
    return Point(a.x + dx * t, a.y + dy * t)


def _off_segment(at: Point, a: Point, b: Point) -> float:
    """Feet from `at` to the segment from `a` to `b`."""
    return at.distance_to(_nearest_on(at, a, b))


def action_paths(state: GameState, busy: list[Player]) -> list[tuple[Point, Point]]:
    """The running action's lanes: each busy man's way on through his target and route,
    and each screen's user's run to his screener."""
    paths = []
    for p in busy:
        if _has_ball(state, p):
            paths.append((_ahead(p.position, p.target), _dribble_to(p)))
            continue
        paths += pairwise([_ahead(p.position, p.target), p.target, *p.route])
        if p.screen_for is not None:
            user = state.player(p.screen_for).position
            paths.append((_ahead(user, p.position), p.position))
    return paths


def _dribble_to(p: Player) -> Point:
    """Where the ball-handler's run gets to soon: DRIBBLE_AHEAD feet toward his target (or
    his target, if nearer). His target is a direction (a steer runs to the boundary)."""
    d = p.position.distance_to(p.target)
    if d <= DRIBBLE_AHEAD:
        return p.target
    k = DRIBBLE_AHEAD / d
    return Point(p.position.x + (p.target.x - p.position.x) * k,
                 p.position.y + (p.target.y - p.position.y) * k)


def _ahead(at: Point, to: Point) -> Point:
    """ACTION_LANE_HALF_WIDTH feet from `at` toward `to` (or `to`, if nearer): a lane starts a
    step ahead of the man running it, not on the spot he is leaving."""
    d = at.distance_to(to)
    if d <= ACTION_LANE_HALF_WIDTH:
        return to
    return Point(at.x + (to.x - at.x) * ACTION_LANE_HALF_WIDTH / d,
                 at.y + (to.y - at.y) * ACTION_LANE_HALF_WIDTH / d)


def ball_zone(state: GameState, busy: list[Player]) -> list[Point]:
    """Where the ball's action is: the handler, and any man whose screen for him is set.
    One still on his way up is not at the ball yet (user, 2026-12-29: Spain's back
    screener, sent past the 5 coming up from the paint, went round the back of the ball)."""
    holder = state.ball.holder
    return [state.player(holder).position] + [p.position for p in busy
                                              if p.screen_for == holder and p.screen_set]


def _round(state: GameState, ball: Point) -> dict[str, Point]:
    """The points BEHIND feet round the ball a man walks by to go round it: straight
    behind it (away from the rim), behind it to either side, and beside it either side."""
    rim = state.basket
    d = ball.distance_to(rim) or 1.0
    ux, uy = (ball.x - rim.x) / d, (ball.y - rim.y) / d  # out, away from the rim
    lx, ly = -uy, ux  # across
    k = math.sqrt(0.5)

    def at(out: float, across: float) -> Point:
        return keep_inside(Point(ball.x + (ux * out + lx * across) * BEHIND,
                                 ball.y + (uy * out + ly * across) * BEHIND), ON_SPOT)
    return {"back": at(1, 0), "back+": at(k, k), "back-": at(k, -k), "side+": at(0, 1), "side-": at(0, -1)}


def _out_across(state: GameState, ball: Point, at: Point) -> tuple[float, float]:
    """`at` from the ball: feet out (away from the rim) and across."""
    rim = state.basket
    d = ball.distance_to(rim) or 1.0
    ux, uy = (ball.x - rim.x) / d, (ball.y - rim.y) / d
    dx, dy = at.x - ball.x, at.y - ball.y
    return dx * ux + dy * uy, -dx * uy + dy * ux


def crosses(state: GameState, zone: list[Point], at: Point, to: Point) -> bool:
    """The walk from `at` to `to` runs into the ball's action: it passes a point of it
    within CLEAR, or within AROUND on its rim side, nearer it than he already is (walking
    away from the ball does not cross it). A man on his way round the ball (at one of its
    `_round` points) walks on."""
    if any(at.distance_to(w) <= ON_SPOT for w in _round(state, zone[0]).values()):
        return False
    for q in zone:
        near = _nearest_on(q, at, to)
        gap = q.distance_to(near)
        if gap > min(AROUND, q.distance_to(at) - 0.5):
            continue
        if gap <= CLEAR or _out_across(state, q, near)[0] < 0:
            return True
    return False


def round_the_back(state: GameState, at: Point, to: Point,
                   zone: list[Point]) -> tuple[Point, tuple[Point, ...]]:
    """His target and route to `to`: straight there, or, if that crosses the ball, round
    its back (away from the rim). A man behind it, or on the spot's side, goes behind it on
    the spot's side; a man in front of it on the other side goes out beside it, then
    straight behind it. Then on to his spot."""
    if not crosses(state, zone, at, to):
        return to, ()
    ball = zone[0]
    ways = _round(state, ball)
    out, across = _out_across(state, ball, at)
    side = "+" if _out_across(state, ball, to)[1] >= 0 else "-"
    if out >= 0 or (across >= 0) == (side == "+"):
        return ways["back" + side], (to,)
    return ways["side" + ("+" if across >= 0 else "-")], (ways["back"], to)


def steer_clear(state: GameState) -> GameState:
    """Every tick, not only on a look: a man walking to a spot whose walk now crosses the
    ball (a pass made a new handler, or the handler came into his way) goes round the back
    to it. That is a free man or one a play sent to a spot (a move or pop): he still gets
    there, the long way. A screen, roll, post, hand-off or cut keeps its own path."""
    team = state.team(state.offense)
    zone = ball_zone(state, team)
    crossing = [p for p in team if not p.route and crosses(state, zone, p.position, p.target)]
    if not crossing:
        return state
    turn = {p.id: round_the_back(state, p.position, p.target, zone)
            for p in crossing if _walking(state, p)}
    for pid in turn:
        log.debug("tick %d %s goes round the ball", state.tick, pid)
    return replace(state, players=tuple(
        replace(p, target=turn[p.id][0], route=turn[p.id][1]) if p.id in turn else p
        for p in state.players))


def _is_corner(state: GameState, s: Point) -> bool:
    """An out on the corner three's straight line, not out past the arc's break."""
    return (s.distance_to(state.basket) >= OUT_FROM
            and abs(s.x - state.basket.x) <= court.CORNER_THREE_ALONG)


def _spot_at(spots: list[Point], at: Point, within: float) -> Point | None:
    near = min(spots, key=at.distance_to, default=None)
    return near if near is not None and near.distance_to(at) <= within else None


def _nearest(team: tuple[Player, ...], at: Point) -> Player:
    return min(team, key=lambda q: q.position.distance_to(at))


def keep_spacing(state: GameState, rng: random.Random, tick_hz: int) -> GameState:
    """Free offensive players re-align to the open spots, and none walks across the ball
    (module docstring)."""
    if state.transition or not isinstance(state.ball, BallHeld):
        return state
    return steer_clear(re_align(state, rng, tick_hz))


def re_align(state: GameState, rng: random.Random, tick_hz: int) -> GameState:
    """The men looking up re-read the floor and take open spots (module docstring)."""
    team = state.team(state.offense)
    if not any(looks_up(p, state.tick, tick_hz) for p in team):
        return state
    spots = [slot_spot(state, state.offense, slot) for slot in range(1, len(team) + 1)]
    cast = still_cast(state)
    busy = [p for p in team if _busy(state, p, cast)]
    open_spots = list(spots)
    for p in busy:
        if _has_ball(state, p):  # the spot he stands on, or the one he is about to reach
            claim = (_spot_at(open_spots, p.position, CLAIM_NEAR)
                     or _spot_at(open_spots, _dribble_to(p), CLAIM_NEAR))
        else:
            claim = _spot_at(open_spots, p.route[-1] if p.route else p.target, CLAIM_NEAR)
        if claim is not None:
            open_spots.remove(claim)
    paths = action_paths(state, busy)
    zone = ball_zone(state, busy)

    def in_the_way(s: Point) -> bool:
        return any(_off_segment(s, a, b) < ACTION_LANE_HALF_WIDTH - LANE_EDGE
                   for a, b in paths)

    readers, go = [], {}  # go: player id -> the spot he heads for
    free = sorted((p for p in team if p not in busy),  # nearest a spot, then nearest there
                  key=lambda p: (min(p.target.distance_to(s) for s in spots),
                                 p.position.distance_to(p.target)))
    corners = [s for s in open_spots if _is_corner(state, s)]
    holding = {p.id: c for p in free if looks_up(p, state.tick, tick_hz)
               and (c := _spot_at(corners, p.position, CLAIM_NEAR)) is not None
               and _nearest(team, c) is p}  # not one a teammate stands nearer
    free.sort(key=lambda p: (p.id not in holding,  # the corners empty last; nearest holds
                             p.position.distance_to(holding.get(p.id, p.position))))
    for p in free:
        looking = looks_up(p, state.tick, tick_hz)
        mine = holding.get(p.id) if holding.get(p.id) in open_spots else None
        mine = mine or _spot_at(open_spots, p.target, ON_SPOT)
        if mine is not None and not (looking and (in_the_way(mine)
                                                  or crosses(state, zone, p.position, mine))):
            open_spots.remove(mine)  # he keeps the open spot he is on or heading to
            if mine.distance_to(p.target) > ON_SPOT:
                go[p.id] = mine  # he holds the corner he stands in
        elif looking:
            readers.append(p)
    for p in list(readers):
        if rng.random() < MISREAD * (1.0 - p.profile.awareness):
            stood_on = [q.position for q in team if q.id != p.id]
            empty = [s for s in spots if all(s.distance_to(q) > ON_SPOT for q in stood_on)]
            go[p.id] = min(empty or spots, key=p.position.distance_to)
            if go[p.id] in open_spots:
                open_spots.remove(go[p.id])
            readers.remove(p)
            log.debug("tick %d %s misreads the floor", state.tick, p.id)

    def cost(p: Player, s: Point) -> float:
        walk = p.position.distance_to(s)
        return (walk * walk + (IN_THE_WAY * IN_THE_WAY if in_the_way(s) else 0.0)
                + (CROSS * CROSS if crosses(state, zone, p.position, s) else 0.0))

    if readers:
        best = min(permutations(open_spots, len(readers)),
                   key=lambda pick: sum(cost(p, s) for p, s in zip(readers, pick, strict=True)))
        go |= {p.id: s for p, s in zip(readers, best, strict=True)}
    moved = {}
    for pid, s in go.items():
        p = state.player(pid)
        target, route = round_the_back(state, p.position, s, zone)
        if (target, route) != (p.target, p.route):
            moved[pid] = target, route
            log.debug("tick %d %s re-aligns to (%.1f, %.1f)%s", state.tick, pid, s.x, s.y,
                      " round the back" if route else "")
    return replace(state, players=tuple(
        replace(p, target=moved[p.id][0], route=moved[p.id][1], sent=False) if p.id in moved
        else p for p in state.players))


def home_spot(state: GameState, at: Point) -> Point:
    """The offense's alignment spot nearest `at`: where a cutter who left it comes back."""
    spots = [slot_spot(state, state.offense, slot)
             for slot in range(1, len(ALIGNMENTS[state.alignment[state.offense]]) + 1)]
    return min(spots, key=at.distance_to)


def come_back(state: GameState, cutter: Player, left: Point) -> Point:
    """Where a cutter who left the spot `left` comes back to (module docstring)."""
    others = [p.position for p in state.team(state.offense) if p.id != cutter.id]
    spots = [slot_spot(state, state.offense, slot)
             for slot in range(1, len(ALIGNMENTS[state.alignment[state.offense]]) + 1)]
    empty = [s for s in spots if all(s.distance_to(q) > ON_SPOT for q in others)]
    return left if left in empty or not empty else min(empty, key=left.distance_to)


def cut_through(state: GameState, cutter: Player, left: Point) -> tuple[Point, dict[str, Point]]:
    """Where a cutter who left the spot `left` comes out, and who slides where to fill
    behind him (module docstring)."""
    table = ALIGNMENTS[state.alignment[state.offense]]
    outs = sorted((angle, slot_spot(state, state.offense, slot))
                  for slot, (distance, angle) in enumerate(table, start=1) if distance >= OUT_FROM)
    at = [i for i, (_, s) in enumerate(outs) if s == left]
    if not at:
        return left, {}
    i, angle = at[0], outs[at[0]][0]
    if angle == 0:  # from the top: away from the ball
        ball = state.player(state.ball.holder).position if isinstance(state.ball, BallHeld) else left
        angle = 1 if outs[0][1].distance_to(ball) > outs[-1][1].distance_to(ball) else -1
    path = outs[i - 1::-1] if angle > 0 and i > 0 else outs[i + 1:] if angle < 0 else []
    free = [p for p in state.team(state.offense) if p.id != cutter.id and not _busy(state, p)]
    vacancy, moves = left, {}
    for _, spot in path:
        on = [p for p in free if p.position.distance_to(spot) <= ON_SPOT]
        if on:
            moves[on[0].id] = vacancy
            vacancy = spot
    return vacancy, moves
