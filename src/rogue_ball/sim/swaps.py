"""Swap-backs: crossed defenders trading back to better matchups in the half court.

A scramble (a late get-back, a switch on a screen) leaves defenders on men who suit them
badly: a guard on a big, a big on a guard. Once the ball is elsewhere, two such defenders
can call it out and trade. A trade is on the table when it saves at least SWAP_MIN of
matchup cost (sim/transition.py `matchup_cost`: lateness to the man plus mismatch) and
neither man has the ball; it happens at SWAP_RATE per second for an average pair, faster
for an aware one (they see it and talk), slower for an unaware one. One trade a tick. A
trade means both are briefly running to new men, which readiness (sim/readiness.py)
already charges for. No trades while help is on (sim/help.py): that scramble settles first.

A crossed pair (sim/mismatch.py) does not wait for the talk: when their men's paths cross
(within CROSS_GAP of each other) they switch on the spot, as they would on a screen.

A crossed pair also scrams: with both their men out of the action (at least AWAY from the
ball) they trade at the same rate, whatever the run. The run is paid once, and readiness
charges for it if the ball swings their way mid-trade; the mismatch would be paid every
touch for the rest of the trip. Pricing it by `saving` kept most cross-matches from the
break all trip (men 20-30 ft apart cost more seconds to reach than the inches saved).
"""

import random
import statistics
from itertools import combinations

from rogue_ball.fastcopy import replace
from rogue_ball.sim.events import Event, SwappedBack, Switched
from rogue_ball.sim.mismatch import crossed
from rogue_ball.sim.profile import tilt
from rogue_ball.sim.state import BallHeld, GameState, Player, Scheme
from rogue_ball.sim.transition import matchup_cost

SWAP_MIN = 0.5  # seconds of matchup cost a trade must save to be worth calling
SWAP_RATE = 0.5  # trades per second for an average pair that has one (about 2 s)
AWARENESS_K = 1.0  # rate: x0.61 for the least aware pair, x1.65 for the most
CROSS_GAP = 6.0  # feet between a crossed pair's men: their paths cross, and they switch
AWAY = 15.0  # placeholder feet from the ball: a man this far is out of the action


def saving(state: GameState, a: Player, b: Player) -> float:
    """Seconds of matchup cost saved if `a` and `b` trade men."""
    x, y = state.player(a.assignment), state.player(b.assignment)
    return (matchup_cost(state, a, x) + matchup_cost(state, b, y)
            - matchup_cost(state, a, y) - matchup_cost(state, b, x))


def swap_back(state: GameState, rng: random.Random, hz: int) -> tuple[GameState, list[Event]]:
    """In the half court, man to man, with the ball held: maybe trade one crossed pair."""
    defense = state.offense.opponent
    if state.transition or state.calls[defense] is not Scheme.MAN \
            or not isinstance(state.ball, BallHeld) or state.helping is not None:
        return state, []
    holder = state.ball.holder
    matched = [d for d in state.team(defense) if d.assignment not in (None, holder)]
    for a, b in combinations(matched, 2):
        x, y = state.player(a.assignment), state.player(b.assignment)
        is_crossed = crossed(a, x, b, y)
        if is_crossed and x.position.distance_to(y.position) <= CROSS_GAP:
            return _trade(state, a, b), [Switched(state.tick, a.id, b.id)]
        if not (is_crossed and _away(state, x, y)) and saving(state, a, b) < SWAP_MIN:
            continue
        aware = statistics.mean((a.profile.awareness, b.profile.awareness))
        if rng.random() >= SWAP_RATE * tilt(aware, AWARENESS_K) / hz:
            continue
        return _trade(state, a, b), [SwappedBack(state.tick, a.id, b.id)]
    return state, []


def _away(state: GameState, *men: Player) -> bool:
    """Every one of `men` is out of the action: AWAY from the ball."""
    ball = state.player(state.ball.holder).position
    return all(m.position.distance_to(ball) >= AWAY for m in men)


def _trade(state: GameState, a: Player, b: Player) -> GameState:
    traded = {a.id: replace(a, assignment=b.assignment, man_seen=None),
              b.id: replace(b, assignment=a.assignment, man_seen=None)}
    return replace(state, players=tuple(traded.get(p.id, p) for p in state.players))
