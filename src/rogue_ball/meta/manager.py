"""The decisions between games. You and the computer make them through the same `Manager`,
with the same options; the rules (`run.py`) check the answers."""

import random
from collections.abc import Sequence
from dataclasses import dataclass
from typing import Protocol

from rogue_ball.meta.model import FIVE, Club, Coach, Person, Position
from rogue_ball.meta.outline import outline

# Guards, wings, bigs: at least one of each.
COMPOSITIONS = ((2, 2, 1), (1, 2, 2), (2, 1, 2), (1, 3, 1), (3, 1, 1), (1, 1, 3))
ORDER = (Position.GUARD, Position.WING, Position.BIG)  # slots 1-5, small to big


class Manager(Protocol):
    def composition(self) -> tuple[int, int, int]:
        """One of COMPOSITIONS to draft."""

    def draft_player(self, candidates: Sequence[Person], drafted: Sequence[Person]) -> Person:
        """One of `candidates`, all of one position. Judge them by their `outline`: ratings are
        not shown until a player is drafted."""

    def draft_coach(self, candidates: Sequence[Coach]) -> Coach: ...

    def lineup(self, club: Club) -> tuple[str, ...]:
        """The five who start, by person id in slot order."""


@dataclass
class ComputerManager:
    """Takes the fullest outline on offer, and starts its best five. A placeholder: it does
    not weigh fit."""

    rng: random.Random

    def composition(self) -> tuple[int, int, int]:
        return self.rng.choice(COMPOSITIONS)

    def draft_player(self, candidates: Sequence[Person], drafted: Sequence[Person]) -> Person:
        return max(candidates, key=lambda p: sum(outline(p).values()))

    def draft_coach(self, candidates: Sequence[Coach]) -> Coach:
        return max(candidates, key=lambda c: c.overall)

    def lineup(self, club: Club) -> tuple[str, ...]:
        best = sorted(club.players, key=lambda p: -p.overall)[:FIVE]
        return tuple(p.id for p in sorted(
            best, key=lambda p: (ORDER.index(p.position), p.physique.height_in)))
