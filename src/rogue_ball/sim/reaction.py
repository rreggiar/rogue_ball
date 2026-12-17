"""Reaction time: how long a defender takes to notice what the offense did, from his
awareness. Help, rotations and screen coverages all react on this clock."""

from rogue_ball.sim.profile import tilt
from rogue_ball.sim.state import Player

REACT_TIME = 0.3  # seconds an average defender takes to notice the drive (or the help)
REACT_K = 2.0  # reaction: x0.55 (0.16 s) for the most aware, x1.8 (0.55 s) for the least


def reaction_ticks(defender: Player, hz: int) -> int:
    """Ticks `defender` takes to notice: REACT_TIME, shorter the more aware he is."""
    return round(REACT_TIME / tilt(defender.profile.awareness, REACT_K) * hz)
