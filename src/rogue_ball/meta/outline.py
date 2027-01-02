"""What a draft shows of a player before you take him: four axes, no ratings.

Each axis is his rank among draft prospects of his position, 0 (worst) to 1 (best), so a big
is not marked down for being slower than a guard.
"""

from bisect import bisect_left
from dataclasses import asdict
from functools import cache
from statistics import fmean

from rogue_ball.meta.generate import prospects
from rogue_ball.meta.model import Person, Position

# What makes up each axis. Every rating the sim has belongs to one (tests/test_meta_run.py).
GROUPS = {
    "skill": ("handle", "passing", "post", "screening", "rebounding", "on_ball_d", "contest",
              "hands", "toss"),
    "talent": ("three", "mid", "moving", "finishing", "confidence"),
    "physical": ("height_in", "wingspan_in", "weight_lb", "max_speed", "acceleration",
                 "strength"),  # a rating the sim branches add
    "motor": ("motor", "awareness", "discipline", "composure"),
}


def _traits(person: Person) -> dict[str, float]:
    return person.ratings | asdict(person.physique)


@cache
def _pool(position: Position) -> dict[str, list[float]]:
    """Trait -> its sorted values over a fixed sample of prospects."""
    sample = [_traits(p) for p in prospects(position)]
    return {name: sorted(t[name] for t in sample) for name in sample[0]}


@cache
def _axis_pool(position: Position) -> dict[str, list[float]]:
    """Axis -> the sorted mean ranks of the same prospects."""
    sample = [_mean_ranks(p) for p in prospects(position)]
    return {axis: sorted(s[axis] for s in sample) for axis in GROUPS}


def _rank(value: float, ordered: list[float]) -> float:
    return bisect_left(ordered, value) / len(ordered)


def _mean_ranks(person: Person) -> dict[str, float]:
    traits, pool = _traits(person), _pool(person.position)
    return {axis: fmean(_rank(traits[n], pool[n]) for n in names if n in traits)
            for axis, names in GROUPS.items()}


def outline(person: Person) -> dict[str, float]:
    """Axis -> his rank in it. Ranked again after averaging, so each axis uses its full width."""
    pool = _axis_pool(person.position)
    return {axis: _rank(mean, pool[axis]) for axis, mean in _mean_ranks(person).items()}
