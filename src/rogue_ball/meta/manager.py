"""The decisions between games. You and the computer make them through the same `Manager`,
with the same options; the rules (`run.py`) check the answers."""

import random
from collections.abc import Iterable, Sequence
from dataclasses import dataclass
from statistics import fmean
from typing import Protocol

from rogue_ball.meta.bridge import effective_ratings
from rogue_ball.meta.market import Pickup, settle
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

    def pickup(self, club: Club, beaten: Club, offers: Sequence[Pickup]) -> Pickup:
        """One of `offers`, after `club` beat `beaten`. You played them, so ratings are known."""


def small_to_big(players: Iterable[Person]) -> list[Person]:
    return sorted(players, key=lambda p: (ORDER.index(p.position), p.physique.height_in))


def best_five(club: Club) -> list[Person]:
    """Its best at each position it has, as every drafted club starts (COMPOSITIONS), then the
    best of the rest."""
    ranked = sorted(club.players, key=lambda p: -p.overall)
    firsts = {p.position: p.id for p in reversed(ranked)}.values()
    ranked.sort(key=lambda p: p.id not in firsts)  # stable: still best first within each part
    return small_to_big(ranked[:FIVE])


def strength(club: Club) -> float:
    """The mean rating of its best five as they play for its coach, so that a new player and a
    new coach are weighed in the same points. His scouting moves no rating, so it counts for
    nothing here."""
    return fmean(fmean(effective_ratings(p, club.coach).values()) for p in best_five(club))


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
        return tuple(p.id for p in best_five(club))

    def pickup(self, club: Club, beaten: Club, offers: Sequence[Pickup]) -> Pickup:
        """Whatever leaves its own club strongest, short of giving up the last man at a
        position. On a tie the first, which is to pass."""
        def after(offer: Pickup) -> Club:
            return settle(offer, club, beaten)[0]
        positions = {p.position for p in club.players}
        whole = [o for o in offers if positions <= {p.position for p in after(o).players}]
        return max(whole, key=lambda o: strength(after(o)))
