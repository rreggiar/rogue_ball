"""What a player can see: a cone around the heading. Placeholder width until ratings exist."""

import math

from rogue_ball.court import Point
from rogue_ball.fastcopy import replace
from rogue_ball.sim.profile import tilt
from rogue_ball.sim.state import GameState, Player, Scheme

VISION_HALF_ANGLE = math.radians(75)  # 150 deg of useful view
GLANCE_AFTER_TICKS = 15  # 0.75 s at 20 Hz: an average defender who lost his man turns to find him
AWARENESS_K = 1.0  # glance: 0.6x to 1.6x GLANCE_AFTER_TICKS across the rating range


def glance_after(player: Player) -> int:
    """Ticks without seeing his man before this defender turns to find him: sooner the more
    aware he is (the back-cut window)."""
    return max(1, round(GLANCE_AFTER_TICKS / tilt(player.profile.awareness, AWARENESS_K)))


def bearing_off(player: Player, point: Point) -> float:
    """Unsigned angle (radians) between the player's heading and the direction to `point`."""
    a = player.position.angle_to(point) - player.heading
    return abs((a + math.pi) % (2 * math.pi) - math.pi)


def sees(player: Player, point: Point) -> bool:
    if player.position.distance_to(point) < 1e-9:
        return True
    return bearing_off(player, point) <= VISION_HALF_ANGLE


def pistols_heading(position: Point, ball: Point, man: Point) -> float | None:
    """Heading that keeps both ball and man in view, or None if they are too far apart."""
    a_ball, a_man = position.angle_to(ball), position.angle_to(man)
    spread = (a_man - a_ball + math.pi) % (2 * math.pi) - math.pi
    if abs(spread) > 2 * VISION_HALF_ANGLE:
        return None
    return a_ball + spread / 2


def plays_man(state: GameState, player: Player) -> bool:
    return (player.assignment is not None and player.team is not state.offense
            and state.calls[player.team] is Scheme.MAN)


def update_memory(state: GameState) -> GameState:
    """Man defenders refresh `man_seen` only while their man is in view, or rolling to
    the rim (the roll is what a screener's defender watches)."""
    players = []
    for p in state.players:
        if plays_man(state, p):
            man = state.player(p.assignment)
            if p.man_seen is None or man.rolling or sees(p, man.position):
                p = replace(p, man_seen=man.position, unseen_ticks=0)
            else:
                p = replace(p, unseen_ticks=p.unseen_ticks + 1)
        elif p.man_seen is not None:
            p = replace(p, man_seen=None, unseen_ticks=0)
        players.append(p)
    return replace(state, players=tuple(players))
