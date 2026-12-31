"""Body contact: players take up room on the floor, and running into one is a collision.

After everyone moves, any two players closer than the sum of their body radii, teammates or
opponents, meet along the line between them:

- Their velocities along that line become one (a perfectly inelastic collision), weighted by
  mass, so momentum is conserved: a man running into a lighter, still man carries him along
  and slows, and neither stops dead. Velocity across the line (sliding off) is untouched.
- The overlap is undone in proportion to each one's inverse mass: the lighter gives more.

Mass is body weight, made heavier or lighter by his strength (`braced_mass`, STRENGTH_K): a
strong man holds his ground against a heavier weak one and moves a man he leans on. The force
is each player's own steering (sim/movement.py `steer`): next tick he accelerates back toward
where he wants to go within his acceleration, so a stronger push takes longer to recover from
and a bigger body is harder to move.

Some bodies are immovable for a contact (infinite mass): they take no velocity and give no
ground, and the other takes all of both.

- A set screener is braced: he meets a man with STANCE times his weight, more for a better
  screener (`_inverse_mass`). Not infinite: a runner at full tilt moves him a little.
- A line backs a man up: one whose share of the overlap would push him nearer a sideline or
  baseline than INSIDE_LINES, the room players keep from them (sim/movement.py), has his back
  to it and is immovable; the other gives it all. Otherwise a scrum under the rim would shove
  a rebounder to the baseline faster than he can stop there (sim/bounds.py makes a holder pay
  for a foot over). Nor does a contact leave a man running at the nearer line, on either
  axis, faster than both his run at it before and what he can stop from short of it
  (`_no_faster_out`).

A defender who cannot see the offensive man he touches (`sees`: his back to him, say, a help
man watching the ball) is not braced against him: he meets him with BLIND_MASS of his weight,
is bumped aside and the offensive man runs on past. The exception is the man he is holding on
a box-out (sim/boxout.py): his back is to him on purpose, and they meet by weight. A screener
is never bumped this way: his contact is the screen.

A man still reacting (`held_until`: beaten on the ball, faked, sold; sim/onball.py) has no
new step yet and no base under him: he meets a man with BLIND_MASS of his weight, so the
driver who beat him bumps him aside and goes by. Where the beat leaves him is his own
momentum, not a rule.
"""

import math

from rogue_ball import court
from rogue_ball.court import Point
from rogue_ball.fastcopy import replace
from rogue_ball.sim.driving import INSIDE_LINES
from rogue_ball.sim.profile import AVERAGE, edge, tilt
from rogue_ball.sim.state import GameState, Player, Team
from rogue_ball.sim.vision import sees

SEPARATE_PASSES = 32  # a squeeze against a planted player halves its overlap each pass
STANCE = 3.0  # placeholder: a set screener braced meets a man with this many times his weight
STRENGTH_K = 1.0  # placeholder: strength against the league: he meets a man with x0.74 his
#   weight at 0.2, x1.35 at 0.8
STANCE_K = 2.0  # his screening against an average one's moves it x0.55 to x1.8 (as SCREEN_K)
BLIND_MASS = 0.3 / 0.7  # share of his weight an unbraced (blind) defender meets a man with:
#   an even man running into a still one he cannot see keeps 0.7 of his speed into him


def _unit(a: Point, b: Point) -> Point:
    """Unit vector from a to b (a fixed direction if they coincide, for determinism)."""
    d = a.distance_to(b)
    if d == 0.0:
        return Point(1.0, 0.0)
    return Point((b.x - a.x) / d, (b.y - a.y) / d)


def _no_faster_out(before: float, after: float, at: float, across: float, a: float) -> float:
    """`after`, the velocity on one axis after a contact at `at` on a floor `across` long,
    unless it runs at the nearer line faster than both his run at it `before` and the
    speed he can stop from INSIDE_LINES short of it: then the faster of those two."""
    low = at < across / 2
    out = -1.0 if low else 1.0
    room = (at if low else across - at) - INSIDE_LINES
    can_stop = math.sqrt(2.0 * a * max(room, 0.0))
    if after * out <= max(before * out, can_stop):
        return after
    return out * max(before * out, can_stop)


def _kept_in(p: Player, v: Point) -> Point:
    """`v`, `p`'s velocity after a contact, with no faster run at a line (`_no_faster_out`)."""
    at, a = p.position, p.acceleration
    return Point(_no_faster_out(p.velocity.x, v.x, at.x, court.LENGTH, a),
                 _no_faster_out(p.velocity.y, v.y, at.y, court.WIDTH, a))


def _blind(defender: Player, man: Player, offense: Team, tick: int,
           boxing: frozenset[tuple[str, str]] = frozenset()) -> bool:
    """`defender` is touching offensive `man` without seeing him. A screener is not: his
    contact is the screen (sim/screens.py), and he may not move it.
    Nor is a defender holding `man` on a box-out: his back is to him on purpose
    (sim/boxout.py)."""
    return (man.team is offense and defender.team is not offense and man.screen_for is None
            and (defender.id, man.id) not in boxing
            and not sees(defender, man.position))


def braced_mass(p: Player) -> float:
    """The mass `p` meets a man with, braced: his weight by his strength (STRENGTH_K)."""
    return p.body.weight_lb * tilt(p.profile.strength, STRENGTH_K)


def _inverse_mass(p: Player, other: Player, tick: int, offense: Team,
                  boxing: frozenset[tuple[str, str]]) -> float:
    """1 / the mass `p` meets `other` with: a braced screener's stance on his `braced_mass`,
    BLIND_MASS of his weight if he is blind to him or caught off balance (`held_until`:
    beaten, faked, still reacting: no base for his strength to work from), else his
    `braced_mass`."""
    if p.screen_set:  # set and braced: his stance multiplies his strength (`STANCE`)
        return 1.0 / (braced_mass(p) * STANCE * edge(p.profile.screening, AVERAGE, STANCE_K))
    if p.held_until > tick or _blind(p, other, offense, tick, boxing):
        return 1.0 / (p.body.weight_lb * BLIND_MASS)
    return 1.0 / braced_mass(p)


def _against_the_line(p: Player, away: Point, overlap: float) -> bool:
    """Pushed `overlap` along `away`, `p` would go nearer a line, within INSIDE_LINES of it."""
    pushed = Point(p.position.x + away.x * overlap, p.position.y + away.y * overlap)
    room = court.to_lines(pushed)
    return room < INSIDE_LINES and room < court.to_lines(p.position)


def _resolve(a: Player, b: Player, tick: int, offense: Team,
             boxing: frozenset[tuple[str, str]] = frozenset()) -> tuple[Player, Player]:
    """The collision of overlapping `a` and `b`: see the module docstring."""
    reach = a.body.radius + b.body.radius
    gap = a.position.distance_to(b.position)
    if gap >= reach:
        return a, b
    n = _unit(a.position, b.position)
    overlap = reach - gap
    wa = _inverse_mass(a, b, tick, offense, boxing)
    wb = _inverse_mass(b, a, tick, offense, boxing)
    if wa == wb == 0.0:  # both planted: they meet braced
        wa, wb = 1.0 / braced_mass(a), 1.0 / braced_mass(b)
    a_wall = _against_the_line(a, Point(-n.x, -n.y), overlap * wa / (wa + wb))
    b_wall = _against_the_line(b, n, overlap * wb / (wa + wb))
    if a_wall != b_wall:  # the line backs him: the other gives it all, planted or not
        wa, wb = ((0.0, wb or 1.0 / braced_mass(b)) if a_wall
                  else (wa or 1.0 / braced_mass(a), 0.0))
    a_gives, b_gives = overlap * wa / (wa + wb), overlap * wb / (wa + wb)
    closing = (a.velocity.x - b.velocity.x) * n.x + (a.velocity.y - b.velocity.y) * n.y
    j = max(closing, 0.0) / (wa + wb)  # the impulse that leaves them moving together on n
    va = Point(a.velocity.x - n.x * j * wa, a.velocity.y - n.y * j * wa)
    vb = Point(b.velocity.x + n.x * j * wb, b.velocity.y + n.y * j * wb)
    a = replace(a, position=Point(a.position.x - n.x * a_gives, a.position.y - n.y * a_gives),
                velocity=_kept_in(a, va))
    b = replace(b, position=Point(b.position.x + n.x * b_gives, b.position.y + n.y * b_gives),
                velocity=_kept_in(b, vb))
    return a, b


def _overlap(a: Player, b: Player) -> bool:
    return a.position.distance_to(b.position) < a.body.radius + b.body.radius - 1e-9


def separate(state: GameState) -> GameState:
    """Resolve every overlapping pair (`_resolve`): passes in player order, up to
    SEPARATE_PASSES, until none overlap (one pass can push a player back into someone)."""
    players = list(state.players)
    boxing = frozenset((b.defender, b.man) for b in state.boxing if b.held)
    for _ in range(SEPARATE_PASSES):
        moved = False
        for i in range(len(players)):
            for j in range(i + 1, len(players)):
                a, b = players[i], players[j]
                if not _overlap(a, b):
                    continue
                players[i], players[j] = _resolve(a, b, state.tick, state.offense, boxing)
                moved = True
        if not moved:
            break
    return replace(state, players=tuple(players))
