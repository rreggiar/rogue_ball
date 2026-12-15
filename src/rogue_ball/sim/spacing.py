"""Keeping the floor spaced: idle offensive players refill the alignment.

In the half court, with no play running, an offensive player who has finished what he
was doing (no ball, screen, roll or route) and has got (within ON_SPOT) where he was going, away from every spot,
heads for an open spot of his team's alignment. A spot is taken by a teammate standing
on it, then by the busy or moving teammates, each taking the free spot nearest where he
is headed; the rest are open, and the idle players take the open spots that make their
total walk shortest, so they rotate into whatever spot is free rather than each going
back to his own slot's. They look up only every REFILL_EVERY seconds, so a roller or
driver lingers a beat where he ended up.
"""

import logging
from dataclasses import replace
from itertools import permutations

from rogue_ball.court import Point
from rogue_ball.sim.possession import slot_spot
from rogue_ball.sim.state import BallHeld, GameState, Player

log = logging.getLogger(__name__)

REFILL_EVERY = 1.0  # seconds between looks
ON_SPOT = 2.0  # feet: this close to a spot is on it, to his target is there


def _busy(state: GameState, p: Player) -> bool:
    return (p.id == state.ball.holder or p.screen_for is not None or p.rolling
            or bool(p.route) or p.position.distance_to(p.target) > ON_SPOT)


def _claim(spots: list[Point], at: Point) -> None:
    spots.remove(min(spots, key=at.distance_to))


def refill_spots(state: GameState, tick_hz: int) -> GameState:
    """Idle offensive players head for the open spots nearest them (module docstring)."""
    if (state.transition or state.play is not None or not isinstance(state.ball, BallHeld)
            or state.tick % round(REFILL_EVERY * tick_hz)):
        return state
    team = state.team(state.offense)
    spots = [slot_spot(state, state.offense, slot) for slot in range(1, len(team) + 1)]
    busy = [p for p in team if _busy(state, p)]
    idle = []
    for p in team:
        if p in busy:
            continue
        if min(p.position.distance_to(s) for s in spots) <= ON_SPOT:
            _claim(spots, p.position)
        else:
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
