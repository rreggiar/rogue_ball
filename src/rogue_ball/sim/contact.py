"""Body contact: players take up room on the floor.

After everyone moves, any two opponents closer than the sum of their body radii are pushed
apart along the line between them; each gives ground in proportion to the other's weight,
so the lighter player moves more. A player held on a screen is planted and gives none.
The part of each one's velocity driving into the other
is removed, so a player cannot run through an opponent, only slide off him.

The exception is a defender just beaten on the ball (frozen, sim/onball.py) and the handler
who beat him: the handler goes by. For as long as the defender is frozen the two do not
collide, so a beat is not a wall that the driver must steer around (nor one he shoves ahead
of him).

Teammates do not collide yet: plays route the ball-handler straight past his screener's
spot, and spacing between teammates is a later concern.
"""

from dataclasses import replace

from rogue_ball.court import Point
from rogue_ball.sim.state import BallHeld, GameState, Player

SEPARATE_PASSES = 32  # a squeeze against a planted player halves its overlap each pass


def _unit(a: Point, b: Point) -> Point:
    """Unit vector from a to b (a fixed direction if they coincide, for determinism)."""
    d = a.distance_to(b)
    if d == 0.0:
        return Point(1.0, 0.0)
    return Point((b.x - a.x) / d, (b.y - a.y) / d)


def _without_push(v: Point, n: Point) -> Point:
    """Velocity with any component along `n` (toward the opponent) removed."""
    into = v.x * n.x + v.y * n.y
    return Point(v.x - n.x * into, v.y - n.y * into) if into > 0.0 else v


def _shares(a: Player, b: Player, tick: int) -> tuple[float, float]:
    """Fractions of the overlap each gives up: by the other's weight; a held player none."""
    a_held, b_held = a.held_until > tick, b.held_until > tick
    if a_held != b_held:
        return (0.0, 1.0) if a_held else (1.0, 0.0)
    wa, wb = a.body.weight_lb, b.body.weight_lb
    return wb / (wa + wb), wa / (wa + wb)


def _going_by(a: Player, b: Player, tick: int, holder: str | None) -> bool:
    """One of them has the ball and has just beaten the other on it: frozen, his duelist."""
    return any(x.id == holder and x.dueled_by == y.id and y.held_until > tick
               for x, y in ((a, b), (b, a)))


def _resolve(a: Player, b: Player, tick: int) -> tuple[Player, Player]:
    reach = a.body.radius + b.body.radius
    gap = a.position.distance_to(b.position)
    if gap >= reach:
        return a, b
    n = _unit(a.position, b.position)
    overlap = reach - gap
    a_share, b_share = _shares(a, b, tick)
    a_gives, b_gives = overlap * a_share, overlap * b_share
    a = replace(a, position=Point(a.position.x - n.x * a_gives, a.position.y - n.y * a_gives),
                velocity=_without_push(a.velocity, n))
    b = replace(b, position=Point(b.position.x + n.x * b_gives, b.position.y + n.y * b_gives),
                velocity=_without_push(b.velocity, Point(-n.x, -n.y)))
    return a, b


def _overlap(a: Player, b: Player) -> bool:
    return a.position.distance_to(b.position) < a.body.radius + b.body.radius - 1e-9


def separate(state: GameState) -> GameState:
    """Push overlapping opponents apart: passes in player order, up to SEPARATE_PASSES,
    until none overlap (one pass can push a player back into someone planted)."""
    players = list(state.players)
    holder = state.ball.holder if isinstance(state.ball, BallHeld) else None
    for _ in range(SEPARATE_PASSES):
        moved = False
        for i in range(len(players)):
            for j in range(i + 1, len(players)):
                a, b = players[i], players[j]
                if b.team is a.team or not _overlap(a, b) \
                        or _going_by(a, b, state.tick, holder):
                    continue
                players[i], players[j] = _resolve(a, b, state.tick)
                moved = True
        if not moved:
            break
    return replace(state, players=tuple(players))
