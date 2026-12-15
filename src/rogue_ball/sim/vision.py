"""What a player can see: a cone around the heading. Placeholder width until ratings exist."""

import math

from rogue_ball.court import Point
from rogue_ball.sim.state import Player

VISION_HALF_ANGLE = math.radians(75)  # 150 deg of useful view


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
