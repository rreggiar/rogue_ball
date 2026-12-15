"""Transition defense: getting back after the ball changes hands.

Until the new offense has settled (`possession.settled`) with every defender back, the
defense plays it by the old rule of transition: protect the rim, stop the ball, then match up.

A defender is back once he is as close to his rim as the ball is. A defender who is not
back sprints to the rim. Of those who are back, the first back (nearest the rim) stays home
at the rim while anyone is still running; the rest take the ball first, then the
unguarded men nearest the rim, each going to the nearest free defender. A matched
defender does not run out to meet his man: he waits for him at most PICKUP_DEPTH from the
rim (the ball's defender at BALL_PICKUP_DEPTH, about half court). That is where
cross-matches come from: a guard can end up on a big. Once all five are back nobody
stays home and everyone has a man. When the offense settles, anyone still without a man
takes an unguarded one, and the matchups made in transition are kept into the half
court; a zone keeps its spots and only uses the sprint back.
"""

import math
from dataclasses import replace

from rogue_ball.court import Point
from rogue_ball.sim.defense import man_targets
from rogue_ball.sim.possession import settled
from rogue_ball.sim.state import (
    BallDead,
    BallHeld,
    BallInFlight,
    BallOut,
    GameState,
    Player,
    Scheme,
    ball_position,
)

PROTECT_DEPTH = 4.0  # feet in front of the rim, toward the ball
STICKY = 4.0  # feet: a defender keeps his man unless a free defender is this much closer
PICKUP_DEPTH = 30.0  # feet from the rim: a matched defender waits here for his man
BALL_PICKUP_DEPTH = 40.0  # feet from the rim: the ball is stopped about at half court


def protect_spot(rim: Point, ball: Point) -> Point:
    """PROTECT_DEPTH in front of the rim on the line to the ball."""
    a = rim.angle_to(ball)
    return Point(rim.x + PROTECT_DEPTH * math.cos(a), rim.y + PROTECT_DEPTH * math.sin(a))


def no_deeper(target: Point, rim: Point, depth: float) -> Point:
    """`target`, pulled in along its line to the rim to at most `depth` feet out."""
    out = target.distance_to(rim)
    if out <= depth:
        return target
    return Point(rim.x + (target.x - rim.x) * depth / out, rim.y + (target.y - rim.y) * depth / out)


def is_back(defender: Player, ball: Point, rim: Point) -> bool:
    return defender.position.distance_to(rim) <= ball.distance_to(rim)


def ball_man(state: GameState) -> str | None:
    """The player the ball is with or headed to (after a make: the inbound receiver)."""
    ball = state.ball
    if isinstance(ball, BallHeld):
        return ball.holder
    if isinstance(ball, BallInFlight | BallDead | BallOut):
        return ball.receiver
    return None


def _threat_order(state: GameState) -> list[Player]:
    """The offense, ball first, then nearest the rim first."""
    first = ball_man(state)
    return sorted(state.team(state.offense),
                  key=lambda p: (p.id != first, p.position.distance_to(state.basket)))


def match_up(state: GameState, free: list[Player],
             men: list[Player] | None = None) -> dict[str, str]:
    """Defender id -> man id, greedily over `men` (default: the whole offense) by threat;
    a defender's current man counts as STICKY feet closer so matchups do not flicker
    between ticks."""
    matches: dict[str, str] = {}
    free = list(free)
    for man in _threat_order(state) if men is None else men:
        if not free:
            break
        d = min(free, key=lambda d: d.position.distance_to(man.position)
                - (STICKY if d.assignment == man.id else 0.0))
        free.remove(d)
        matches[d.id] = man.id
    return matches


def get_back(state: GameState) -> GameState:
    """Override the defense's targets while in transition; end it once the offense has
    settled and every defender is back."""
    if not state.transition or ball_man(state) is None:  # a shot or loose ball: the glass
        return state
    rim, ball = state.basket, ball_position(state)
    defenders = state.team(state.offense.opponent)
    back = sorted((d for d in defenders if is_back(d, ball, rim)),
                  key=lambda d: d.position.distance_to(rim))
    if settled(state) and len(back) == len(defenders):
        return replace(pick_up_the_rest(state), transition=False)
    home = protect_spot(rim, ball)
    targets = {d.id: home for d in defenders if d not in back}
    if state.calls[state.offense.opponent] is not Scheme.MAN:
        return _retarget(state, targets, {})
    free = list(back)
    assignments: dict[str, str | None] = {d.id: None for d in defenders if d not in back}
    if len(back) < len(defenders) and free:
        protector = free.pop(0)
        targets[protector.id], assignments[protector.id] = home, None
    assignments.update(match_up(state, free))
    state = _retarget(state, {}, assignments)
    matched = tuple(state.player(d.id) for d in free if assignments.get(d.id))
    first = ball_man(state)
    for d_id, spot in man_targets(state, matched).items():
        depth = BALL_PICKUP_DEPTH if assignments[d_id] == first else PICKUP_DEPTH
        targets[d_id] = no_deeper(spot, rim, depth)
    return _retarget(state, targets, {})


def pick_up_the_rest(state: GameState) -> GameState:
    """Defenders still without a man (the one at the rim, any still running) take the
    unguarded men."""
    defenders = state.team(state.offense.opponent)
    taken = {d.assignment for d in defenders}
    free = [d for d in defenders if d.assignment is None]
    men = [m for m in _threat_order(state) if m.id not in taken]
    return _retarget(state, {}, match_up(state, free, men))


def _retarget(state: GameState, targets: dict[str, Point],
              assignments: dict[str, str | None]) -> GameState:
    players = []
    for p in state.players:
        if p.id in assignments:
            p = replace(p, assignment=assignments[p.id])
        if p.id in targets:
            p = replace(p, target=targets[p.id])
        players.append(p)
    return replace(state, players=tuple(players))
