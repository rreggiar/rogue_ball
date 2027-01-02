"""Who is in the tournament. Plain data that outlives a game; knows nothing of the sim.

Ratings are kept by name (league percentiles, 0.5 = average), not as the sim's Profile, so
a saved run still loads when the sim gains a rating.
"""

from dataclasses import dataclass
from enum import StrEnum

AVERAGE = 0.5
FIVE = 5


class Position(StrEnum):
    GUARD = "guard"
    WING = "wing"
    BIG = "big"


@dataclass(frozen=True)
class Physique:
    """Body and movement, in the sim's units: inches, pounds, feet, seconds, radians."""

    height_in: float
    weight_lb: float
    wingspan_in: float
    max_speed: float
    acceleration: float
    turn_rate: float


@dataclass(frozen=True)
class Person:
    id: str  # unique in the run
    name: str
    position: Position
    ratings: dict[str, float]
    physique: Physique

    @property
    def overall(self) -> float:
        """The plain mean of his ratings."""
        return sum(self.ratings.values()) / len(self.ratings)


@dataclass(frozen=True)
class Showing:
    """How one of his ratings showed in a game, against what a player with his ratings does."""

    rating: str  # the rating it speaks for
    usage: float  # 0..1: how much he was used in it, 1 at a league-typical starter's use or more
    surprise: float  # standard deviations better (+) or worse (-) than expected of him


@dataclass(frozen=True)
class Change:
    """One trait of one player, moved by a game."""

    person: str  # person id
    trait: str  # a rating, or "max_speed" (his Physique's, in ft/s)
    amount: float  # signed, in the trait's own units
    because: str  # a few words for the screen


@dataclass(frozen=True)
class Coach:
    """What he adds to his players (`bridge.effective_ratings`) and how well he scouts."""

    id: str
    name: str
    communication: float = AVERAGE
    motor: float = AVERAGE
    execution: float = AVERAGE
    scouting: float = AVERAGE

    @property
    def overall(self) -> float:
        return (self.communication + self.motor + self.execution + self.scouting) / 4


@dataclass(frozen=True)
class Club:
    id: str
    name: str  # its first coach's: it stays when he is replaced, so old results read the same
    coach: Coach
    players: tuple[Person, ...]  # anyone past the five who start is on the bench

    def player(self, person_id: str) -> Person:
        for p in self.players:
            if p.id == person_id:
                return p
        raise KeyError(person_id)


@dataclass(frozen=True)
class Matchup:
    """A game to play: two clubs and who starts for each, by person id in slot order 1-5."""

    home: Club
    away: Club
    home_five: tuple[str, ...]
    away_five: tuple[str, ...]
    seed: str

    def __post_init__(self) -> None:
        for club, five in ((self.home, self.home_five), (self.away, self.away_five)):
            if len(five) != FIVE or len(set(five)) != FIVE:
                raise ValueError(f"{club.id} must start five different players, not {five}")
            for person_id in five:
                club.player(person_id)  # KeyError if he is not theirs


@dataclass(frozen=True)
class GameResult:
    home: str  # club ids
    away: str
    home_points: int
    away_points: int
    ticks: int
    lines: dict[str, dict[str, int]]  # person id -> his box score line
    forfeited_by: str | None = None  # the club that left before the end, whatever the score

    @property
    def winner(self) -> str:
        if self.forfeited_by is not None:
            return self.away if self.forfeited_by == self.home else self.home
        return self.home if self.home_points > self.away_points else self.away

    @property
    def loser(self) -> str:
        return self.away if self.winner == self.home else self.home
