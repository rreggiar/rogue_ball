"""Relocating behind the help: an off-ball man whose defender has left him to help on a
drive (sim/help.py) moves to where the helper, his eyes on the ball, loses him and the
driver can still find him (`Relocate`; the user's shift + the cut key, the autopilot's
read a reaction time after the help).

    drift  a man out on the floor (OUT_FROM feet or more from the rim) slides DRIFT feet
           along the arc, away from the driver, and ends behind it (out to ARC_SPOT if
           his foot would be on the line; a drift is for the kick-out three): a wing
           drifts to the corner behind a drive down the middle; a man on the side of a baseline drive (BASELINE_DRIVE off the
           line out of the rim, or more) lifts toward the wing behind it. No farther than
           the corner (the line through the rim along the baseline): a corner man behind
           any other drive is where he wants to be.
    dive   a man inside dives to the dunker spot on the side away from the driver, along
           the baseline just outside the lane: the paint is the driver's, and a dive into
           it would only bring the helper back.

Where he goes is geometry; whether the pass finds him is the driver's read (autopilot).
"""

import logging
import math

from rogue_ball import court
from rogue_ball.court import Point, keep_inside
from rogue_ball.fastcopy import replace
from rogue_ball.sim.alignments import ARC_SPOT
from rogue_ball.sim.commands import Relocate
from rogue_ball.sim.events import CommandRejected, Event, Relocated
from rogue_ball.sim.spacing import OUT_FROM
from rogue_ball.sim.state import BallHeld, GameState, Player

log = logging.getLogger(__name__)

DRIFT = 8.0  # feet along the arc a drift slides. Placeholder
BASELINE_DRIVE = math.radians(60.0)  # a drive this far off the line out of the rim is baseline
SETTLED = 1.0  # feet: a drift shorter than this leaves him where he is
DUNKER_OUT = 1.0  # feet out from the rim, along the court, of the dunker spot
DUNKER_WIDE = court.LANE_WIDTH / 2 + 1.0  # feet off the rim's line: just outside the lane
INSIDE = 1.0  # feet inside the lines a relocation stops


def left_by_help(state: GameState, player: Player) -> bool:
    """His defender is the helper on the drive in progress."""
    h = state.helping
    return (h is not None and h.helper is not None
            and state.player(h.helper).assignment == player.id)


def _toward(rim: Point) -> float:
    """+1 if the court runs +x out of `rim`, -1 if -x."""
    return 1.0 if rim.x < court.HALF_LENGTH else -1.0


def _angle(at: Point, rim: Point) -> float:
    """Degrees, in radians, of `at` about `rim` off the line out of it along the court:
    0 straight out, +/- pi/2 along the baseline."""
    return math.atan2(at.y - rim.y, (at.x - rim.x) * _toward(rim))


def _at(rim: Point, angle: float, r: float) -> Point:
    return Point(rim.x + _toward(rim) * r * math.cos(angle), rim.y + r * math.sin(angle))


def relocation_spot(state: GameState, player: Player, driver: Player) -> Point | None:
    """Where `player` relocates behind the help on `driver`'s drive (drift or dive), or
    None if he is already there."""
    rim = state.basket
    r = player.position.distance_to(rim)
    mine, his = _angle(player.position, rim), _angle(driver.position, rim)
    if r < OUT_FROM:  # dive: the baseline on the driver's far side (his own, the drive dead on)
        side = -math.copysign(1.0, his) if his else math.copysign(1.0, mine or 1.0)
        spot = keep_inside(Point(rim.x + _toward(rim) * DUNKER_OUT, rim.y + side * DUNKER_WIDE),
                           INSIDE)
    else:  # drift: along the arc, away from the driver, no farther than the corner
        away = math.copysign(1.0, mine - his) if mine != his else math.copysign(1.0, mine or 1.0)
        if mine * his > 0.0 and abs(his) >= BASELINE_DRIVE:
            away = -math.copysign(1.0, mine)  # a baseline drive on his side: he lifts
        turned = max(-math.pi / 2, min(math.pi / 2, mine + away * DRIFT / r))
        spot = _at(rim, turned, r)
        if not court.is_three_point(spot, rim):  # on or inside the line: back behind the arc
            spot = _at(rim, turned, max(r, ARC_SPOT))
        spot = keep_inside(spot, INSIDE)
    return None if spot.distance_to(player.position) < SETTLED else spot


def launch_relocate(state: GameState, cmd: Relocate) -> tuple[GameState, Event]:
    """Send `cmd.player` behind the help, if his man has left him to help on a drive."""
    ball = state.ball
    if cmd.player not in {p.id for p in state.players}:
        return state, CommandRejected(state.tick, repr(cmd), "unknown player")
    player = state.player(cmd.player)
    if player.team is not state.offense or not isinstance(ball, BallHeld) \
            or ball.holder == player.id:
        return state, CommandRejected(state.tick, repr(cmd), "not an off-ball man on offense")
    if not left_by_help(state, player):
        return state, CommandRejected(state.tick, repr(cmd), "his man has not left to help")
    spot = relocation_spot(state, player, state.player(ball.holder))
    if spot is None:
        return state, CommandRejected(state.tick, repr(cmd), "already behind the help")
    dive = player.position.distance_to(state.basket) < OUT_FROM
    log.debug("tick %d %s %s behind the help to (%.1f, %.1f)", state.tick, player.id,
              "dives" if dive else "drifts", spot.x, spot.y)
    moved = replace(player, target=spot, route=(), sent=True)
    players = tuple(moved if p.id == player.id else p for p in state.players)
    return replace(state, players=players), Relocated(state.tick, player.id, dive)
