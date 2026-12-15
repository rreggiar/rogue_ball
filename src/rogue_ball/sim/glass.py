"""Crash or get back: what the shooting team does while the shot is up.

A team's glass call (`SetGlass`) says how many of its players chase the miss and how many
get back on defense (`GLASS_SENDS`). On the release, the players nearest the rim crash:
they head in to CRASH_DEPTH feet of the rim on their own side, to be first to the carom.
The players farthest from it get back to safety spots at their own end. The rest hold.

The trade is risk / reward / miss, as with pressure. Crashing wins more offensive
rebounds (reward). Each crasher is a man not back when the other team gets the ball
(risk). Getting back gives up the offensive glass even when the carom comes long (miss).

While the ball is loose the safeties keep going back; the crashers are left to
`crash_boards`, which sends whoever is near the landing spot.
"""

from dataclasses import replace

from rogue_ball.court import Point
from rogue_ball.sim.commands import SetGlass
from rogue_ball.sim.events import GlassSet
from rogue_ball.sim.setup import BASKETS, spot_from_rim
from rogue_ball.sim.state import GLASS_SENDS, BallLoose, BallShot, GameState, Team

CRASH_DEPTH = 6.0  # feet from the rim a crasher heads to while the shot is up
# Safety spots (feet from his own rim, degrees off the line to centre court), in order.
BACK_SPOTS = ((14.0, 0.0), (24.0, 35.0), (24.0, -35.0), (34.0, 0.0))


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


def send_to_glass(state: GameState) -> GameState:
    """Point the shooting team's crashers at the rim and its safeties back."""
    ball = state.ball
    if not isinstance(ball, BallShot | BallLoose):
        return state
    crash, back = GLASS_SENDS[state.glass[state.offense]]
    ranked = sorted(state.team(state.offense), key=lambda p: p.position.distance_to(state.basket))
    targets: dict[str, Point] = {}
    if isinstance(ball, BallShot):
        targets |= {p.id: crash_spot(p.position, state.basket) for p in ranked[:crash]}
    safeties = ranked[len(ranked) - back:] if back else []
    # deepest safety to the man already farthest back
    for n, p in enumerate(reversed(safeties)):
        targets[p.id] = back_spot(state.offense, n)
    players = tuple(replace(p, target=targets[p.id], route=()) if p.id in targets else p
                    for p in state.players)
    return replace(state, players=players)

