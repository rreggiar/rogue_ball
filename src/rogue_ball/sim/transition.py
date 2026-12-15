"""Transition defense: getting back after the ball changes hands.

Until the new offense has settled (`possession.settled`) with every defender in his own
half, the defense plays it by the old rule of transition: protect the rim, stop the ball,
then match up. (Not "every defender nearer the rim than the ball": in the half court the
ball goes to the corner, the post and the rim, and the break would never end.) A handler
still driving at the rim has not settled: a rush is the break until it stops.

Within the break, a defender is back once he is as close to his rim as the ball is. A defender who is not
back sprints to the rim. Of those who are back, the first back (nearest the rim) stays home
at the rim while anyone is still running; the rest take the ball first, then the
unguarded men nearest the rim, each going to the nearest free defender. A matched
defender does not run out to meet his man: he waits for him at most PICKUP_DEPTH from the
rim (the ball's defender at BALL_PICKUP_DEPTH, about half court). That is where
cross-matches come from: a guard can end up on a big. Once all five are back nobody
stays home and everyone has a man. When the offense settles, anyone still without a man
takes an unguarded one, and the matchups made in transition are kept into the half
court; a zone keeps its spots and only uses the sprint back.

The break defense call (`SetBreakDefense`) changes that. Normal is the above. Get back:
the defense sprints (`sprint_multiple`, as a pushing offense does) while in transition. Full-court
press: while the ball is held in the offense's backcourt, the defender nearest it picks it
up there, goal side, instead of waiting at half court; and while the outlet is on, the
defender nearest the outlet man fronts him on the ball side. After a make, the press
starts on the throw-in: the defender nearest the inbound spot stands in bounds in front of
the inbounder, and the next nearest fronts the receiver. The rest get back as normal,
so a beaten press leaves fewer men back. Matchups are not changed: only where they stand.
"""

import math
from dataclasses import replace

from rogue_ball.court import Point
from rogue_ball.sim.breaks import outlet_man, wants_outlet
from rogue_ball.sim.commands import SetBreakDefense
from rogue_ball.sim.defense import man_targets
from rogue_ball.sim.driving import DRIVE_STOP
from rogue_ball.sim.events import BreakDefenseSet
from rogue_ball.sim.possession import in_frontcourt, settled
from rogue_ball.sim.state import (
    BallDead,
    BallHeld,
    BallInFlight,
    BallOut,
    BreakDefense,
    GameState,
    Player,
    Scheme,
    ball_position,
)

PROTECT_DEPTH = 4.0  # feet in front of the rim, toward the ball
STICKY = 4.0  # feet: a defender keeps his man unless a free defender is this much closer
PICKUP_DEPTH = 30.0  # feet from the rim: a matched defender waits here for his man
BALL_PICKUP_DEPTH = 40.0  # feet from the rim: the ball is stopped about at half court
PRESS_GAP = 3.0  # feet: a pressing defender picks up the ball this far in front of it
DENY_GAP = 3.0  # feet: the outlet man's denier stands this far off him, toward the ball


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


def driving_at_rim(state: GameState) -> bool:
    """The ball handler is on a drive to the rim (his target is the drive's stop)."""
    holder = state.player(state.ball.holder)
    return holder.target.distance_to(state.basket) <= DRIVE_STOP + 0.5


def get_back(state: GameState) -> GameState:
    """Override the defense's targets while in transition; end it once the offense has
    settled and every defender is back."""
    if not state.transition or ball_man(state) is None:  # a shot or loose ball: the glass
        return state
    rim, ball = state.basket, ball_position(state)
    defenders = state.team(state.offense.opponent)
    back = sorted((d for d in defenders if is_back(d, ball, rim)),
                  key=lambda d: d.position.distance_to(rim))
    if settled(state) and not driving_at_rim(state) \
            and all(in_frontcourt(state, d) for d in defenders):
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


def apply_break_call(state: GameState, cmd: SetBreakDefense) -> tuple[GameState, BreakDefenseSet]:
    state = replace(state, calls=state.calls.set_break_defense(cmd.team, cmd.call))
    return state, BreakDefenseSet(state.tick, str(cmd.team), str(cmd.call))


def getting_back(state: GameState) -> bool:
    """The defense is sprinting back: in transition with a get-back call."""
    return state.transition \
        and state.calls.break_defense(state.offense.opponent) is BreakDefense.GET_BACK


def _toward(start: Point, end: Point, gap: float) -> Point:
    d = start.distance_to(end) or 1.0
    return Point(start.x + (end.x - start.x) / d * gap, start.y + (end.y - start.y) / d * gap)


def press_break(state: GameState) -> GameState:
    """A full-court press, while the ball is held in the offense's backcourt in transition:
    the nearest defender picks up the ball goal side; the nearest other defender fronts
    the outlet man while the outlet is on. After a make it presses the throw-in
    (`press_inbound`). Runs after `get_back` and overrides it."""
    defense = state.offense.opponent
    ball = state.ball
    if state.calls.break_defense(defense) is not BreakDefense.PRESS:
        return state
    if isinstance(ball, BallDead | BallOut):
        return press_inbound(state)
    if not (state.transition and isinstance(ball, BallHeld)):
        return state
    holder = state.player(ball.holder)
    if in_frontcourt(state, holder):
        return state
    defenders = list(state.team(defense))
    on_ball = min(defenders, key=lambda d: d.position.distance_to(holder.position))
    targets = {on_ball.id: _toward(holder.position, state.basket, PRESS_GAP)}
    if wants_outlet(state):
        man = state.player(outlet_man(state.offense))
        rest = [d for d in defenders if d.id != on_ball.id]
        denier = min(rest, key=lambda d: d.position.distance_to(man.position))
        targets[denier.id] = _toward(man.position, holder.position, DENY_GAP)
    return _retarget(state, targets, {})


def press_inbound(state: GameState) -> GameState:
    """Press the throw-in: the defender nearest the inbound spot stands in bounds in front
    of it, PRESS_GAP toward the court; the nearest other defender fronts the receiver,
    DENY_GAP off him toward the spot."""
    ball = state.ball
    defenders = list(state.team(state.offense.opponent))
    on_ball = min(defenders, key=lambda d: d.position.distance_to(ball.spot))
    receiver = state.player(ball.receiver)
    rest = [d for d in defenders if d.id != on_ball.id]
    denier = min(rest, key=lambda d: d.position.distance_to(receiver.position))
    targets = {on_ball.id: _toward(ball.spot, state.basket, PRESS_GAP),
               denier.id: _toward(receiver.position, ball.spot, DENY_GAP)}
    return _retarget(state, targets, {})
