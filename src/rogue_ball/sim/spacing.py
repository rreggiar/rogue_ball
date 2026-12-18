"""Keeping the floor spaced: the offense holds its alignment as a living shape.

In the half court, every offensive player without a job keeps re-aligning to his team's
alignment spots. A job is the ball (or the throw-in), a part still to come in a running
play (`still_cast`) or the run it sent him on (`Player.sent`: a move or pop, until he
gets there), a screen, a roll, a post-up, a hand-off run or a cut (a route). The rest
drift, lift and fill: as teammates vacate spots, the free men rotate into them, and when
a man's job ends he rejoins the shape (user, 2026-12-18: "the offensive alignments always
re-aligning, based on awareness, to maintain the alignment spacing and formation"). A
free man running somewhere off the set (the end of an off-ball read, out of the lane)
finishes that run first, then rejoins it.

Each free man looks up on his own clock, every REFILL_EVERY seconds for an average
player, sooner the more aware he is (awareness, REFILL_K: x1.28 to x0.78), so a roller or
driver lingers a beat where he ended up, a careless one longer (user, 2026-12-17). On a
look:

- A man with a job claims the spot nearest where his job ends (his last waypoint), if it
  is within CLAIM_NEAR: a popper's corner, a cutter's exit, the ball-handler's spot. A
  free man not looking keeps the spot he is on or heading to.
- A looking man misreads the floor with odds MISREAD x (1 - awareness): he heads for the
  spot nearest him that nobody stands on, blind to where teammates are going and to the
  action, and so is late or clogs a spot a teammate is taking.
- The others read it: together they take the open spots that make the sum of their
  squared walks least, so the outs slide one spot each rather than one man crossing the
  floor. A spot within LANE_WIDTH of a running action's path (a job's route, a screen's
  user's run to his screener) costs IN_THE_WAY feet more: they space around the action,
  out of its lanes, and never touch the cast.

Spots are the alignment's (sim/alignments.py, `slot_spot`); the computer's players use
this same rule.

A cutter comes back to the alignment spot nearest where he left (`home_spot`). One who
cuts through (`cut_through`) comes out instead at the far end of the outs (the perimeter
spots, OUT_FROM feet or more from the rim) on the other side of the rim from where he
left, and each out between slides one spot back toward the spot he left, skipping the
ball-handler and anyone busy. An inside cutter just comes back.
"""

import logging
import random
from dataclasses import replace
from itertools import pairwise, permutations

from rogue_ball.court import Point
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
LANE_WIDTH = 5.0  # feet either side of an action's path: a spot there is in its way
IN_THE_WAY = 20.0  # feet of walk a spot in the action's way is worth avoiding
MISREAD = 0.5  # a look misreads with odds MISREAD x (1 - awareness): placeholder


def still_cast(state: GameState) -> set[str]:
    """Players a running play still has a part for: their role acts, is screened for, or
    triggers a step yet to come, or comes for a hand-off a step still waits on."""
    running = state.play
    if running is None:
        return set()
    roles = set()
    for step in running.play.steps[running.index:]:
        if step.trigger.by is not None:
            roles.add(step.trigger.by)
        if step.trigger.kind == "handed_off":  # and the man coming for that hand-off
            roles |= {a.screen_for for s in running.play.steps for a in s.actions
                      if a.do == "handoff" and a.role == step.trigger.by}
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
    roll, post, hand-off or cut."""
    cast = still_cast(state) if cast is None else cast
    return (p.id in cast or _has_ball(state, p) or p.screen_for is not None or p.rolling
            or p.posting or p.handoff_from is not None or bool(p.route)
            or (p.sent and p.position.distance_to(p.target) > ON_SPOT))


def looks_up(p: Player, tick: int, tick_hz: int) -> bool:
    """This is a tick he looks for a spot: every REFILL_EVERY seconds, sooner if aware."""
    every = round(REFILL_EVERY * tick_hz / tilt(p.profile.awareness, REFILL_K))
    return tick % max(1, every) == 0


def _off_segment(at: Point, a: Point, b: Point) -> float:
    """Feet from `at` to the segment from `a` to `b`."""
    dx, dy = b.x - a.x, b.y - a.y
    span = dx * dx + dy * dy
    t = 0.0 if span == 0 else max(0.0, min(1.0, ((at.x - a.x) * dx + (at.y - a.y) * dy) / span))
    return at.distance_to(Point(a.x + dx * t, a.y + dy * t))


def action_paths(state: GameState, busy: list[Player]) -> list[tuple[Point, Point]]:
    """The running action's lanes: each busy man's way on through his target and route,
    and each screen's user's run to his screener."""
    paths = []
    for p in busy:
        paths += pairwise([_ahead(p.position, p.target), p.target, *p.route])
        if p.screen_for is not None:
            user = state.player(p.screen_for).position
            paths.append((_ahead(user, p.position), p.position))
    return paths


def _ahead(at: Point, to: Point) -> Point:
    """LANE_WIDTH feet from `at` toward `to` (or `to`, if nearer): a lane starts a step
    ahead of the man running it, not on the spot he is leaving."""
    d = at.distance_to(to)
    if d <= LANE_WIDTH:
        return to
    return Point(at.x + (to.x - at.x) * LANE_WIDTH / d, at.y + (to.y - at.y) * LANE_WIDTH / d)


def _spot_at(spots: list[Point], at: Point, within: float) -> Point | None:
    near = min(spots, key=at.distance_to, default=None)
    return near if near is not None and near.distance_to(at) <= within else None


def keep_spacing(state: GameState, rng: random.Random, tick_hz: int) -> GameState:
    """Free offensive players re-align to the open spots (module docstring)."""
    if state.transition or not isinstance(state.ball, BallHeld):
        return state
    team = state.team(state.offense)
    if not any(looks_up(p, state.tick, tick_hz) for p in team):
        return state
    spots = [slot_spot(state, state.offense, slot) for slot in range(1, len(team) + 1)]
    cast = still_cast(state)
    busy = [p for p in team if _busy(state, p, cast)]
    open_spots = list(spots)
    for p in busy:
        claim = _spot_at(open_spots, p.route[-1] if p.route else p.target, CLAIM_NEAR)
        if claim is not None:
            open_spots.remove(claim)
    paths = action_paths(state, busy)

    def in_the_way(s: Point) -> bool:
        return any(_off_segment(s, a, b) <= LANE_WIDTH for a, b in paths)

    readers = []
    free = sorted((p for p in team if p not in busy),  # nearest a spot, then nearest there
                  key=lambda p: (min(p.target.distance_to(s) for s in spots),
                                 p.position.distance_to(p.target)))
    for p in free:
        looking = looks_up(p, state.tick, tick_hz)
        mine = _spot_at(open_spots, p.target, ON_SPOT)
        if mine is not None and not (looking and in_the_way(mine)):
            open_spots.remove(mine)  # he keeps the open spot he is on or heading to
        elif looking and (mine is not None or _spot_at(spots, p.target, ON_SPOT) is not None
                          or p.position.distance_to(p.target) <= ON_SPOT):
            readers.append(p)  # not one on an errand: running somewhere off the set
    go: dict[str, Point] = {}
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
        return walk * walk + (IN_THE_WAY * IN_THE_WAY if in_the_way(s) else 0.0)

    if readers:
        best = min(permutations(open_spots, len(readers)),
                   key=lambda pick: sum(cost(p, s) for p, s in zip(readers, pick, strict=True)))
        go |= {p.id: s for p, s in zip(readers, best, strict=True)}
    moved = {pid: s for pid, s in go.items() if state.player(pid).target != s}
    for pid, s in moved.items():
        log.debug("tick %d %s re-aligns to (%.1f, %.1f)", state.tick, pid, s.x, s.y)
    return replace(state, players=tuple(replace(p, target=moved[p.id], sent=False) if p.id in moved else p
                                        for p in state.players))


def home_spot(state: GameState, at: Point) -> Point:
    """The offense's alignment spot nearest `at`: where a cutter who left it comes back."""
    spots = [slot_spot(state, state.offense, slot)
             for slot in range(1, len(ALIGNMENTS[state.alignment[state.offense]]) + 1)]
    return min(spots, key=at.distance_to)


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
