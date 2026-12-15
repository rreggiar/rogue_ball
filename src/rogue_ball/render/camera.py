"""A camera that follows the play: pure math, no pygame.

It looks at a point between the ball and the rim the offense attacks, so in the half
court the rim stays in view and on a break the view leads the ball; after a make it stays
on the ball until it is thrown in. It eases toward that
point (exponential, time constant EASE_SECONDS) instead of snapping, and keeps its centre
on the court.
"""

import math
from dataclasses import dataclass

from rogue_ball import court
from rogue_ball.court import Point
from rogue_ball.render.iso import IsoProjection
from rogue_ball.sim.state import BallDead, BallOut, GameState, ball_position

ZOOM = 1.5  # times the whole-court fit
EASE_SECONDS = 0.35  # time constant: the camera covers ~63% of the way in this long
LEAD_TO_RIM = 0.35  # how far from the ball toward the attacked rim the camera looks


def look_at(state: GameState) -> Point:
    """Where the camera wants to be for this state: on the ball itself while it is dead
    (a make dropping and being thrown in), else leading it toward the rim."""
    ball, rim = ball_position(state), state.basket
    if isinstance(state.ball, BallDead | BallOut):
        return ball
    return Point(ball.x + (rim.x - ball.x) * LEAD_TO_RIM, ball.y + (rim.y - ball.y) * LEAD_TO_RIM)


def _on_court(p: Point) -> Point:
    return Point(min(max(p.x, 0.0), court.LENGTH), min(max(p.y, 0.0), court.WIDTH))


@dataclass(frozen=True)
class Camera:
    centre: Point

    def follow(self, target: Point, dt: float) -> "Camera":
        """Ease toward `target` over `dt` seconds."""
        k = 1.0 - math.exp(-dt / EASE_SECONDS)
        c = self.centre
        return Camera(_on_court(Point(c.x + (target.x - c.x) * k, c.y + (target.y - c.y) * k)))

    def projection(self, width: int, height: int) -> IsoProjection:
        scale = IsoProjection.fit(width, height).scale * ZOOM
        return IsoProjection.centred_on(self.centre, scale, width, height)
