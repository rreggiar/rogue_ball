"""Off-ball screens: the cutter's read coming off one.

A play sets an off-ball screen at a spot on the floor (`screen_at`: a pin-down, a stagger,
floppy) and sends its cutter off it (`use_screen`): past the screener's hip, then out
`straight` to the arc. How he comes off it is his read (`ComeOff`, the user's key or the
autopilot's), against where his defender is:

    curl      around the screener, tight to him and toward the rim and the middle: beats
              a defender trailing on his hip
    straight  on out to the arc: beats a defender held up on the screen
    fade      away from the screen, toward the corner, the screener between him and his
              man: beats a defender who cheated under it
    back      a back-cut: turns back to the rim behind his man, before the screen: beats
              a defender who top-locked him

Every read spot is set off the screener's spot from the rim (`read_spot`), so a read works
the same on either side of the floor and at either end.
"""

import logging
import math

from rogue_ball import court
from rogue_ball.court import Point
from rogue_ball.fastcopy import replace
from rogue_ball.sim.alignments import ARC_SPOT
from rogue_ball.sim.commands import ComeOff
from rogue_ball.sim.driving import CUT_STOP
from rogue_ball.sim.events import CameOff, CommandRejected, Event
from rogue_ball.sim.setup import spot_from_rim
from rogue_ball.sim.state import GameState, Player

log = logging.getLogger(__name__)

READS = ("curl", "straight", "fade", "back")
ARC = ARC_SPOT  # feet from the rim: straight and fade end behind the three-point line, his
# foot clear of it after he steps to the pass (23.5 ft put him on the line at the top: a two)
CURL_IN = 4.0  # feet a curl comes in from the screener, toward the rim...
CURL_TURN = 40.0  # ... and degrees toward the middle
FADE_TURN = 25.0  # degrees a fade drifts away from the middle (to the corner)
PAST = 6.0  # feet a cutter runs beyond his screener's hip before his read takes him on


def rim_polar(rim: Point, at: Point) -> tuple[float, float]:
    """`at` as (feet from the rim, degrees), the inverse of `setup.spot_from_rim`."""
    toward_center = 1.0 if rim.x < court.HALF_LENGTH else -1.0
    dx, dy = (at.x - rim.x) * toward_center, (at.y - rim.y) * toward_center
    return math.hypot(dx, dy), math.degrees(math.atan2(dy, dx))


def read_spot(state: GameState, screener: Player, read: str) -> Point:
    """Where `read` takes a cutter coming off `screener` (module docstring)."""
    distance, angle = rim_polar(state.basket, screener.screen_at or screener.position)
    side = 1.0 if angle >= 0 else -1.0  # the middle is toward 0 degrees
    if read == "curl":
        return spot_from_rim(state.basket, max(distance - CURL_IN, CUT_STOP + 2.0),
                             angle - side * CURL_TURN)
    if read == "back":
        return spot_from_rim(state.basket, CUT_STOP, angle)
    if read == "fade":
        return spot_from_rim(state.basket, max(distance + PAST, ARC),
                             side * min(abs(angle) + FADE_TURN, 90.0))
    return spot_from_rim(state.basket, max(distance + PAST, ARC), angle)


def past_hip(cutter: Player, screener: Player) -> Point:
    """PAST feet beyond the screener on the line the cutter runs at him: off his hip."""
    at, me = screener.position, cutter.position
    d = me.distance_to(at) or 1.0
    return Point(at.x + (at.x - me.x) / d * PAST, at.y + (at.y - me.y) / d * PAST)


def off_ball_screener(state: GameState, cutter: Player) -> Player | None:
    """The set off-ball screener `cutter` is coming off: of those set for him at a spot,
    the nearest."""
    screeners = [p for p in state.team(cutter.team) if p.screen_for == cutter.id
                 and p.screen_set and p.screen_at is not None]
    return min(screeners, key=lambda s: s.position.distance_to(cutter.position), default=None)


def come_off(state: GameState, cutter_id: str, screener: Player, read: str) -> GameState:
    """Send the cutter off `screener` on `read`: a curl straight to its spot round the
    screener's hip, a back-cut straight to the rim, a straight or fade off his hip first,
    then on to the spot."""
    cutter = state.player(cutter_id)
    spot = read_spot(state, screener, read)
    if read in ("curl", "back"):
        target, route = spot, ()
    else:
        target, route = past_hip(cutter, screener), (spot,)
    return replace(state, players=tuple(replace(p, target=target, route=route)
                                        if p.id == cutter_id else p for p in state.players))


def launch_come_off(state: GameState, cmd: ComeOff) -> tuple[GameState, Event]:
    """The `ComeOff` command: his read off the off-ball screen he is coming off."""
    if cmd.read not in READS:
        return state, CommandRejected(state.tick, repr(cmd), f"unknown read {cmd.read!r}")
    cutter = next((p for p in state.players if p.id == cmd.player), None)
    if cutter is None or cutter.team is not state.offense:
        return state, CommandRejected(state.tick, repr(cmd), "not an offensive player")
    screener = (state.player(cmd.screener) if cmd.screener is not None
                else off_ball_screener(state, cutter))
    if screener is None or screener.screen_for != cutter.id or screener.screen_at is None:
        return state, CommandRejected(state.tick, repr(cmd), "no off-ball screen to come off")
    log.debug("tick %d %s comes off %s: %s", state.tick, cutter.id, screener.id, cmd.read)
    state = come_off(state, cutter.id, screener, cmd.read)
    read = replace(state.player(cutter.id), came_off=screener.id)  # his read is made
    return (replace(state, players=tuple(read if p.id == read.id else p for p in state.players)),
            CameOff(state.tick, cutter.id, screener.id, cmd.read))
