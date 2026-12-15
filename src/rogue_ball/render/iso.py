"""Isometric (2:1 dimetric) projection between court feet and screen pixels.

Pure math, no pygame. Court +x runs to screen lower-right, court +y to screen upper-right,
so the near sideline (y = 0) sits at the bottom of the diamond. Height goes straight up
the screen.
"""

from dataclasses import dataclass

from rogue_ball import court
from rogue_ball.court import Point

VERTICAL = 1.0  # screen pixels per foot of height, per pixel per foot along the floor


@dataclass(frozen=True)
class IsoProjection:
    scale: float  # screen pixels per court foot, horizontally
    origin_x: float  # screen position of court point (0, 0)
    origin_y: float

    def to_screen(self, p: Point, z: float = 0.0) -> tuple[float, float]:
        """Screen point of court point `p` at height `z` feet (straight up the screen)."""
        sx = self.origin_x + (p.x + p.y) * self.scale
        sy = self.origin_y + (p.x - p.y) * self.scale / 2 - z * self.scale * VERTICAL
        return sx, sy

    def to_court(self, sx: float, sy: float) -> Point:
        u = (sx - self.origin_x) / self.scale  # = x + y
        v = 2 * (sy - self.origin_y) / self.scale  # = x - y
        return Point((u + v) / 2, (u - v) / 2)

    @classmethod
    def fit(cls, width: int, height: int, margin: int = 20) -> "IsoProjection":
        """Largest projection that fits the whole court inside a width x height window."""
        span_x = court.LENGTH + court.WIDTH  # diamond width in feet-units
        span_y = (court.LENGTH + court.WIDTH) / 2
        scale = min((width - 2 * margin) / span_x, (height - 2 * margin) / span_y)
        return cls.centred_on(Point(court.LENGTH / 2, court.WIDTH / 2), scale, width, height)

    @classmethod
    def centred_on(cls, centre: Point, scale: float, width: int, height: int) -> "IsoProjection":
        """Projection at `scale` that puts court point `centre` at the window centre."""
        cx = (centre.x + centre.y) * scale
        cy = (centre.x - centre.y) * scale / 2
        return cls(scale=scale, origin_x=width / 2 - cx, origin_y=height / 2 - cy)
