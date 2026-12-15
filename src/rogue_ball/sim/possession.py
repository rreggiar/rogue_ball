"""Changing possession on a continuous court.

Nobody is teleported: the ball changes hands where it is, and both teams play on from
where they stand. The new offense heads for its five-out spots at the other end (the
bring-up); the new defense starts from its natural matchups (slot i on slot i) and is in
transition (sim/transition.py) until the offense settles.
"""

from dataclasses import replace

from rogue_ball import court
from rogue_ball.court import Point
from rogue_ball.sim.setup import BASKETS, FIVE_OUT, spot_from_rim
from rogue_ball.sim.state import BallHeld, GameState, Player, Team

SETTLED_WITHIN = 30.0  # feet: a handler this close to the rim has brought the ball up


def _slot(p: Player) -> int:
    return int(p.id.split("-")[1])


def _fresh(p: Player) -> Player:
    """A player with nothing left over from the last possession (screens, routes, reads)."""
    return replace(p, route=(), screen_for=None, screen_set=False, rolling=False,
                   held_until=0, screened_by=None, man_seen=None, unseen_ticks=0,
                   assignment=None)


def spot_for(p: Player) -> Point:
    """The five-out spot a player of the offense spreads to (slot i -> spot i)."""
    distance, angle = FIVE_OUT[_slot(p) - 1]
    return spot_from_rim(BASKETS[p.team], distance, angle)


def change_possession(state: GameState, offense: Team, holder: str) -> GameState:
    """`offense` now has the ball, held by `holder` where he stands."""
    basket = BASKETS[offense]
    players = []
    for p in state.players:
        p = _fresh(p)
        if p.team is offense:
            p = replace(p, target=spot_for(p))
        else:
            p = replace(p, assignment=f"{offense}-{_slot(p)}")
        players.append(p)
    return replace(state, players=tuple(players), ball=BallHeld(holder), offense=offense,
                   basket=basket, possession=state.possession + 1, play=None,
                   transition=True)


def in_frontcourt(state: GameState, p: Player) -> bool:
    """On the offense's half of the floor."""
    return (p.position.x < court.HALF_LENGTH) == (state.basket.x < court.HALF_LENGTH)


def settled(state: GameState) -> bool:
    """The ball has been brought up: its handler is within SETTLED_WITHIN of the rim."""
    if not isinstance(state.ball, BallHeld):
        return False
    return state.player(state.ball.holder).position.distance_to(state.basket) <= SETTLED_WITHIN
