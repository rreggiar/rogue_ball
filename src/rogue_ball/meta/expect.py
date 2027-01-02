"""How a player's ratings showed in a game, against what a player with his ratings does.

Growth reads this. The expectation is his own, so a star does not grow just for being a star.
Only what the box score speaks for is here:

  three       threes made of those taken
  finishing   two-pointers made of those taken. The box does not split them by distance; in the
              sim they go with finishing (and the post rating, which it stands in for here) and
              height, and not with the mid rating
  mid         free throws made of those taken: the sim shoots them with the mid rating alone
  rebounding  rebounds, for his size and position too
  passing     assists, for his handle and awareness too (they put him on the ball)
  hands       steals, for his awareness too

Left out, because the numbers do not follow the rating: handle (better handlers turn it over
MORE, having the ball more) and on_ball_d (nothing in steals once hands are known).

The constants were fitted 2027-01-01 by maximum likelihood (logistic for shots, log-linear
Poisson for counts) to 304 first-round games between drafted clubs, run seeds 1000-1037,
computer on both sides, two-minute quarters. Ratings are the player's own, before his coach.
Only mid's are not fitted: the sim states its free throw odds, .78 x e^(.4 (mid - .5)).
Refit them when the sim's odds or the draft's spread change.
"""

import math
from dataclasses import dataclass

from rogue_ball.meta.model import AVERAGE, Person, Position, Showing

PER_TICKS = 10_000  # rates below are per this many ticks (a game of two-minute quarters is ~11,000)
HEIGHT_IN = 78.0  # heights are measured from here, in tens of inches


@dataclass(frozen=True)
class Model:
    """A base and a weight for each trait; what they mean is up to Shooting and Counting."""

    base: float
    weights: dict[str, float]

    def score(self, person: Person) -> float:
        return self.base + sum(w * _trait(person, name) for name, w in self.weights.items())


@dataclass(frozen=True)
class Shooting:
    """Makes out of attempts: the score is the log odds of one going in."""

    model: Model
    typical: float  # mean attempts per PER_TICKS, over the starters who took any

    def showing(self, rating: str, person: Person, made: int, taken: int, ticks: int) -> Showing:
        chance = 1 / (1 + math.exp(-self.model.score(person)))
        surprise = (made - taken * chance) / math.sqrt(taken * chance * (1 - chance))
        return Showing(rating, min(1.0, taken * PER_TICKS / ticks / self.typical), surprise)


@dataclass(frozen=True)
class Counting:
    """A count over the whole game: the score is the log of its rate per PER_TICKS.

    The box does not say how many chances he had, so his use is the rate expected of him. Using
    the count itself would weigh good games above bad ones, and everybody would drift up."""

    model: Model
    typical: float  # a starter's mean count per PER_TICKS
    spread: float  # variance beyond Poisson's, per expected count squared: games differ in chances

    def showing(self, rating: str, person: Person, count: int, ticks: int) -> Showing:
        rate = math.exp(self.model.score(person))
        expected = rate * ticks / PER_TICKS
        surprise = (count - expected) / math.sqrt(expected + self.spread * expected ** 2)
        return Showing(rating, min(1.0, rate / self.typical), surprise)


THREE = Shooting(Model(-0.58, {"three": 0.74}), typical=3.10)
FINISHING = Shooting(Model(0.13, {"finishing": 0.37, "height": 0.28}), typical=2.24)
MID = Shooting(Model(1.27, {"mid": 1.82}), typical=2.18)  # the log odds of sim/free_throw.py
REBOUNDING = Counting(
    Model(0.37, {"rebounding": 0.83, "motor": 0.37, "height": 0.66, "guard": -0.24, "big": 0.21}),
    typical=1.74, spread=0.10)
PASSING = Counting(Model(0.10, {"passing": 1.69, "handle": 1.42, "awareness": 1.20}),
                   typical=1.24, spread=0.21)
HANDS = Counting(Model(-1.40, {"hands": 1.51, "awareness": 1.04}), typical=0.26, spread=0.10)


def _trait(person: Person, name: str) -> float:
    """A rating from average, his height, or 1 if he plays the position named."""
    if name == "height":
        return (person.physique.height_in - HEIGHT_IN) / 10
    if name in set(Position):
        return float(person.position == name)
    return person.ratings.get(name, AVERAGE) - AVERAGE


def showings(person: Person, line: dict[str, int], ticks: int) -> tuple[Showing, ...]:
    """What `person`'s box score `line` says of his ratings, in a game of `ticks`.
    A shot he never took says nothing."""
    if ticks <= 0:
        return ()
    shots = (("three", THREE, line["tpm"], line["tpa"]),
             ("finishing", FINISHING, line["fgm"] - line["tpm"], line["fga"] - line["tpa"]),
             ("mid", MID, line["ftm"], line["fta"]))
    counts = (("rebounding", REBOUNDING, line["reb"]),
              ("passing", PASSING, line["ast"]),
              ("hands", HANDS, line["stl"]))
    return (*(model.showing(rating, person, made, taken, ticks)
              for rating, model, made, taken in shots if taken > 0),
            *(model.showing(rating, person, count, ticks) for rating, model, count in counts))
