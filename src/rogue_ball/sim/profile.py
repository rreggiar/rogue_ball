"""Player profiles: the skill and mental ratings every mechanic's odds draw on.

Physical traits stay on `Player` in real units (body, speed, acceleration, turn rate).
Skill and mental ratings are league percentiles in 0..1: AVERAGE (0.5) is a league-average
player, which is what the Basketball Reference mapping (working plan item 7) will produce.
Everyone is average until then, and at average every mechanic reproduces its constant.

Rule (user, 2026-12-15): calls set how often a contest happens; profiles set who wins it.
Mechanics turn ratings into odds with `edge` (one player against another) or `tilt` (one
player against the league), so the curve is the same everywhere: a multiplier of 1.0 when
even, e**k at the extremes.
"""

import math
import random
from dataclasses import dataclass, fields

AVERAGE = 0.5
RATING_SD = 0.15  # spread of sampled ratings: about 1 in 20 players is above 0.8 in a given rating


@dataclass(frozen=True)
class Profile:
    # skill
    handle: float = AVERAGE  # keeping the ball and getting by a defender off the dribble
    on_ball_d: float = AVERAGE  # staying in front of the ball
    hands: float = AVERAGE  # strips and steals
    passing: float = AVERAGE  # speed and placement of a pass
    three: float = AVERAGE  # shooting from three
    mid: float = AVERAGE  # shooting from mid-range and short
    finishing: float = AVERAGE  # at the rim
    rebounding: float = AVERAGE  # positioning and timing on the glass
    screening: float = AVERAGE  # setting a screen that holds
    # mental
    awareness: float = AVERAGE  # reads: reaction, keeping track of his man, seeing screens
    discipline: float = AVERAGE  # low: gambles (presses, jumps lanes, reaches)
    composure: float = AVERAGE  # holds up under pressure and contest
    motor: float = AVERAGE  # effort: getting back, crashing, attacking the ball


def edge(a: float, b: float, k: float) -> float:
    """Odds multiplier for rating `a` against rating `b`: 1.0 when even."""
    return math.exp(k * (a - b))


def tilt(rating: float, k: float) -> float:
    """Odds multiplier for one rating against the league average: 1.0 at AVERAGE."""
    return edge(rating, AVERAGE, k)


def sample_profile(rng: random.Random) -> Profile:
    """Every rating drawn independently from a normal around the league average, clipped to
    0..1. A placeholder until item 7 samples correlated ratings from real players."""
    return Profile(**{f.name: min(1.0, max(0.0, rng.gauss(AVERAGE, RATING_SD)))
                      for f in fields(Profile)})
