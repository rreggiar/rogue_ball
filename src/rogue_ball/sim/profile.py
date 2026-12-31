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
    moving: float = AVERAGE  # shooting on the move: a jumper released while still running
    confidence: float = AVERAGE  # shooting through a contest: how little a hand or closeout bothers him
    contest: float = AVERAGE  # contesting a shot: how much his hand bothers it, timing a block
    # mental
    awareness: float = AVERAGE  # reads: reaction, keeping track of his man, seeing screens
    discipline: float = AVERAGE  # low: gambles (presses, jumps lanes, reaches)
    composure: float = AVERAGE  # holds on to the ball under pressure
    motor: float = AVERAGE  # effort: getting back, crashing, attacking the ball
    # a skill added after the mental ratings, so the sampler draws the others as before
    post: float = AVERAGE  # scoring with his back to the basket: sealing, backing down, post moves (sim/post.py)
    # added after post, so the sampler draws the others as before
    toss: float = AVERAGE  # the long one-hand baseball pass: a specialist's (sim/passing.py TOSS_SKILL)
    # added after toss, so the sampler draws the others as before
    strength: float = AVERAGE  # holding his ground in contact and moving a man he leans on (sim/contact.py)


def edge(a: float, b: float, k: float) -> float:
    """Odds multiplier for rating `a` against rating `b`: 1.0 when even."""
    return math.exp(k * (a - b))


def tilt(rating: float, k: float) -> float:
    """Odds multiplier for one rating against the league average: 1.0 at AVERAGE."""
    return edge(rating, AVERAGE, k)


# Placeholder loadings until item 7 fits them to real players. Each rating is
# AVERAGE + RATING_SD x (its loadings on the player's factors + its own noise), the noise
# scaled so that every rating keeps the same spread whatever its loadings.
TALENT = 0.35  # one overall-quality factor every skill and mental rating loads on
SHOOTING = 0.6  # one touch factor shared by the three, mid-range and moving ratings
CONFIDENCE_TOUCH = 0.4  # shooting confidence leans on touch too: good shooters trust it
SIZE = {  # loadings on the position factor: + for bigs, - for guards
    "handle": -0.6, "passing": -0.3, "three": -0.45, "moving": -0.45, "on_ball_d": -0.3,
    "finishing": 0.4, "rebounding": 0.7, "screening": 0.6, "contest": 0.5,
    "post": 0.5, "toss": 0.3, "strength": 0.6,
}
SLOT_SIZE = 0.8  # how much of the position factor the lineup slot sets; the rest is the player


def position_factor(slot: int | None, rng: random.Random) -> float:
    """Standard normal across a lineup: slot 1 is a guard (-), slot 5 a big (+), plus the
    player's own lean. Without a slot, any player in the league."""
    if slot is None:
        return rng.gauss(0.0, 1.0)
    by_slot = (slot - 3) / math.sqrt(2)  # -1.41 ... +1.41: unit variance over slots 1-5
    return SLOT_SIZE * by_slot + math.sqrt(1 - SLOT_SIZE ** 2) * rng.gauss(0.0, 1.0)


def sample_profile(rng: random.Random, slot: int | None = None) -> Profile:
    """A player's ratings from three shared factors (talent, shooting touch, position)
    plus each rating's own noise, around the league average, clipped to 0..1. Correlated
    like real players are; a placeholder until item 7 samples them from real players."""
    talent, touch = rng.gauss(0.0, 1.0), rng.gauss(0.0, 1.0)
    size = position_factor(slot, rng)
    ratings = {}
    for f in fields(Profile):
        loads = [(TALENT, talent), (SIZE.get(f.name, 0.0), size)]
        if f.name in ("three", "mid", "moving"):
            loads.append((SHOOTING, touch))
        if f.name == "confidence":
            loads.append((CONFIDENCE_TOUCH, touch))
        own = math.sqrt(1.0 - sum(k * k for k, _ in loads))
        z = sum(k * factor for k, factor in loads) + own * rng.gauss(0.0, 1.0)
        ratings[f.name] = min(1.0, max(0.0, AVERAGE + RATING_SD * z))
    return Profile(**ratings)
