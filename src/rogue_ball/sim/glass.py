"""Crash or get back: what the shooting team does while the shot is up.

A team's glass call (`SetGlass`) says who chases the miss and who gets back on defense:

- crash the glass: all five crash;
- balance the floor: the bigs (slots BIGS) crash and everyone else gets back. A shooter
  from closer than FOLLOW_WITHIN feet follows his shot; from mid-range or deeper he gets
  back. Which players crash will be the coach's choice later;
- get back: all five get back, the shooter too, wherever he shot from.

Crashers head in to CRASH_DEPTH feet of the rim on their own side, to be first to the
carom, once each has read the miss (sim/miss_read.py), as the boxers do. Safeties get back to spots at their own end: the shooter takes the spot nearest
the rim he shot at, and the man already farthest back takes the deepest.

The trade is risk / reward / miss, as with pressure. Crashing wins more offensive
rebounds (reward). Each crasher is a man not back when the other team gets the ball
(risk). Getting back gives up the offensive glass even when the carom comes long (miss).

Once the ball comes off the rim, `crash_boards` (sim/rebounding.py) reads the carom: a
crasher it does not send after the ball gets back with the safeties.
"""

from rogue_ball.court import Point
from rogue_ball.fastcopy import replace
from rogue_ball.sim.commands import SetGlass
from rogue_ball.sim.events import GlassSet
from rogue_ball.sim.miss_read import has_read
from rogue_ball.sim.setup import BASKETS, spot_from_rim
from rogue_ball.sim.state import BallShot, GameState, Glass, Player, Team

CRASH_DEPTH = 6.0  # feet from the rim a crasher heads to while the shot is up
FOLLOW_WITHIN = 14.0  # feet: balancing, a shooter from closer follows (shooting.SHORT_WITHIN)
BIGS = (4, 5)  # slots that crash when balancing the floor
# Safety spots (feet from his own rim, degrees off the line to centre court), in order.
BACK_SPOTS = ((14.0, 0.0), (24.0, 35.0), (24.0, -35.0), (34.0, 0.0), (40.0, 0.0))


def apply_glass_call(state: GameState, cmd: SetGlass) -> tuple[GameState, GlassSet]:
    state = replace(state, glass=state.glass.set(cmd.team, cmd.glass))
    return state, GlassSet(state.tick, str(cmd.team), str(cmd.glass))


def back_spot(team: Team, n: int) -> Point:
    """The n-th safety spot (from 0) at `team`'s own end."""
    return spot_from_rim(BASKETS[team.opponent], *BACK_SPOTS[n])


def crash_spot(position: Point, rim: Point) -> Point:
    """CRASH_DEPTH feet from the rim, on the side of `position` (or `position` if closer)."""
    away = position.distance_to(rim)
    if away <= CRASH_DEPTH:
        return position
    f = CRASH_DEPTH / away
    return Point(rim.x + (position.x - rim.x) * f, rim.y + (position.y - rim.y) * f)


def glass_roles(state: GameState, shooter: str | None,
                shot_distance: float) -> tuple[list[Player], list[Player]]:
    """The shooting team's (crashers, safeties) under its glass call (module docstring),
    each nearest the rim first; the shooter, if a safety, leads the safeties."""
    glass = state.glass[state.offense]
    ranked = sorted(state.team(state.offense), key=lambda p: p.position.distance_to(state.basket))
    follows = shot_distance < FOLLOW_WITHIN

    def crashes(p: Player) -> bool:
        if glass is Glass.CRASH:
            return True
        if glass is Glass.BACK:
            return False
        if p.id == shooter:
            return follows
        return int(p.id.split("-")[1]) in BIGS

    crashers = [p for p in ranked if crashes(p)]
    safeties = sorted((p for p in ranked if not crashes(p)), key=lambda p: p.id != shooter)
    return crashers, safeties


def back_targets(state: GameState, safeties: list[Player], shooter: str | None) -> dict[str, Point]:
    """Each safety's spot: the shooter leads, then nearest the rim first; the deepest spot
    goes to the man already farthest back."""
    ordered = sorted(safeties, key=lambda p: (p.id != shooter, p.position.distance_to(state.basket)))
    return {p.id: back_spot(state.offense, n) for n, p in enumerate(reversed(ordered))}


def send_to_glass(state: GameState) -> GameState:
    """While the shot is up, point the shooting team's crashers at the rim once each has
    read the miss (sim/miss_read.py), and its safeties back."""
    ball = state.ball
    if not isinstance(ball, BallShot):
        return state
    crashing, safeties = glass_roles(state, ball.shooter, ball.start.distance_to(ball.end))
    targets = {p.id: crash_spot(p.position, state.basket) for p in crashing if has_read(state, p)}
    targets |= back_targets(state, safeties, ball.shooter)
    players = tuple(replace(p, target=targets[p.id], route=()) if p.id in targets else p
                    for p in state.players)
    return replace(state, players=players)

