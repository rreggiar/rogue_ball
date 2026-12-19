"""Keeping the floor spaced: idle offensive players refill the alignment.

In the half court, an offensive player whom a running play has nothing more for
(`still_cast`), who has finished what he was doing (no ball, screen, roll or route) and
has got (within ON_SPOT) where he was going, away from every spot, heads for an open spot of his team's alignment. A spot is taken by a teammate standing
on it, then by the busy or moving teammates, each taking the free spot nearest where he
is headed; the rest are open, and the idle players take the open spots that make their
total walk shortest, so they rotate into whatever spot is free rather than each going
back to his own slot's. Each looks up on his own clock, every REFILL_EVERY seconds for
an average player, sooner the more aware he is (awareness, REFILL_K: x1.28 to x0.78), so a
roller or driver lingers a beat where he ended up, a careless one longer (user, 2026-12-17).

A cutter comes back to the alignment spot nearest where he left (`home_spot`). One who
cuts through (`cut_through`) comes out instead at the far end of the outs (the perimeter
spots, OUT_FROM feet or more from the rim) on the other side of the rim from where he
left, and each out between slides one spot back toward the spot he left, skipping the
ball-handler and anyone busy. An inside cutter just comes back.
"""

import logging
from itertools import permutations

from rogue_ball.court import Point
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


def still_cast(state: GameState) -> set[str]:
    """Players a running play still has a part for: their role acts, is screened for, or
    triggers a step yet to come."""
    running = state.play
    if running is None:
        return set()
    roles = set()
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


def _busy(state: GameState, p: Player) -> bool:
    return (p.id in still_cast(state) or _has_ball(state, p) or p.screen_for is not None or p.rolling or p.posting
            or bool(p.route) or p.position.distance_to(p.target) > ON_SPOT)


def _claim(spots: list[Point], at: Point) -> None:
    spots.remove(min(spots, key=at.distance_to))


def looks_up(p: Player, tick: int, tick_hz: int) -> bool:
    """This is a tick he looks for a spot: every REFILL_EVERY seconds, sooner if aware."""
    every = round(REFILL_EVERY * tick_hz / tilt(p.profile.awareness, REFILL_K))
    return tick % max(1, every) == 0


def refill_spots(state: GameState, tick_hz: int) -> GameState:
    """Idle offensive players head for the open spots nearest them (module docstring)."""
    if state.transition or not isinstance(state.ball, BallHeld):
        return state
    team = state.team(state.offense)
    if not any(looks_up(p, state.tick, tick_hz) for p in team):
        return state
    spots = [slot_spot(state, state.offense, slot) for slot in range(1, len(team) + 1)]
    busy = [p for p in team if _busy(state, p)]
    idle = []
    for p in team:
        if p in busy:
            continue
        if min(p.position.distance_to(s) for s in spots) <= ON_SPOT:
            _claim(spots, p.position)
        elif looks_up(p, state.tick, tick_hz):
            idle.append(p)
    for p in busy:
        _claim(spots, p.target)
    if not idle:
        return state
    best = min(permutations(spots, len(idle)),
               key=lambda pick: sum(p.position.distance_to(s) for p, s in zip(idle, pick)))
    go = {p.id: s for p, s in zip(idle, best)}
    for pid, s in go.items():
        log.debug("%s refills the spot at (%.1f, %.1f)", pid, s.x, s.y)
    return replace(state, players=tuple(replace(p, target=go[p.id]) if p.id in go else p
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
