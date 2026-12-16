"""Readiness: how set a defender is against the man he is playing.

A set defender has arrived where his defense wants him (his target) and is not carrying
speed at his man. His "unset distance" adds the two:

- arrival: how far he still is from his target, beyond SET_SLACK (a man guarding a moving
  player always trails his ideal spot by a step or two; that is guarding, not unset);
- closing momentum: his speed toward his man, as the distance he needs to shed it (speed
  squared over twice his acceleration). A closeout at full tilt is unset; sliding with a
  driver or backpedaling in front of him costs nothing.

Readiness falls linearly from 1 (set) to 0 at UNSET_FULL feet; a more aware defender loses
less of it (he reads the play and gets set sooner).

Nothing is a rule about transition: getting back early leaves a defender at his spot, so
set; a scrambled defense is defenders still running to their spots. Readiness sets how much
a contest bothers a shot (sim/shooting.py) and how often the ball beats its defender
(sim/onball.py).
"""

from rogue_ball.sim.profile import tilt
from rogue_ball.sim.state import Player

SET_SLACK = 3.0  # feet behind his target that still count as set
UNSET_FULL = 12.0  # feet of unset distance at which readiness reaches 0
AWARENESS_K = 1.0  # readiness lost: x1.65 for the least aware, x0.61 for the most


def unset_distance(defender: Player, man: Player) -> float:
    """Feet from being set: still to cover to his target, plus closing momentum at `man`."""
    arrival = max(0.0, defender.position.distance_to(defender.target) - SET_SLACK)
    gap = defender.position.distance_to(man.position)
    if gap == 0.0:
        return arrival
    ux = (man.position.x - defender.position.x) / gap
    uy = (man.position.y - defender.position.y) / gap
    closing = max(0.0, defender.velocity.x * ux + defender.velocity.y * uy)
    return arrival + closing * closing / (2.0 * defender.acceleration)


def readiness(defender: Player, man: Player) -> float:
    """1.0 set, down to 0.0 at UNSET_FULL feet unset; awareness scales the loss."""
    lost = min(1.0, unset_distance(defender, man) / UNSET_FULL)
    return max(0.0, 1.0 - lost / tilt(defender.profile.awareness, AWARENESS_K))
