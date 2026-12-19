"""Matched-pair games: measure what one rating does to points allowed, with common random
numbers. Measurement only; nothing here changes the sim.

A game is fixed by two seeds: the roster seed samples every player's profile and body
(`with_sampled_profiles`, then `with_sampled_bodies`), the sim seed drives `step` and both
`Computer`s. The sim is deterministic, so game A (as sampled) and game B (the same seeds
with one `Modifier`) play out identically until the change first matters; the paired
difference in points allowed then carries less noise than two unrelated games.
`first_divergence` says how long they stay together.
"""

import random
import zlib
from dataclasses import dataclass, fields

from rogue_ball.fastcopy import replace
from rogue_ball.sim.autopilot import Computer
from rogue_ball.sim.events import Event, FreeThrow, PossessionStarted, ShotMade, ShotTaken
from rogue_ball.sim.profile import Profile
from rogue_ball.sim.setup import five_out_vs_man, with_sampled_bodies, with_sampled_profiles
from rogue_ball.sim.state import GameState, Player, Team
from rogue_ball.sim.step import step

GAME_TICKS = 12 * 60 * 20  # a 12-minute game at 20 Hz
RATINGS = tuple(f.name for f in fields(Profile))
PHYSICAL = ("max_speed", "wingspan")  # Player.max_speed (ft/s), Player.body.wingspan_in (in)
ROSTER_OFFSET = 1000  # roster rng is Random(ROSTER_OFFSET + roster seed), as in earlier runs


@dataclass(frozen=True)
class Modifier:
    """One change to a roster: `rating` (a Profile field, or max_speed / wingspan) moved by
    `delta`, or set to `value`, for every player of `team` or for the one `player` id.
    Profile ratings stay clipped to 0..1."""

    rating: str
    delta: float = 0.0
    value: float | None = None
    team: str | None = None  # Team value, e.g. "home": all five players of that team
    player: str | None = None  # one player id, e.g. "away-3"

    def __post_init__(self) -> None:
        if self.rating not in RATINGS + PHYSICAL:
            raise ValueError(f"unknown rating {self.rating!r}")
        if (self.team is None) == (self.player is None):
            raise ValueError("give exactly one of team or player")

    def targets(self, player: Player) -> bool:
        return player.id == self.player or player.team.value == self.team

    def moved(self, old: float) -> float:
        new = self.value if self.value is not None else old + self.delta
        return min(1.0, max(0.0, new)) if self.rating in RATINGS else new

    def apply(self, state: GameState) -> GameState:
        return replace(state, players=tuple(self._apply(p) if self.targets(p) else p
                                            for p in state.players))

    def _apply(self, p: Player) -> Player:
        if self.rating == "max_speed":
            return replace(p, max_speed=self.moved(p.max_speed))
        if self.rating == "wingspan":
            return replace(p, body=replace(p.body, wingspan_in=self.moved(p.body.wingspan_in)))
        return replace(p, profile=replace(p.profile, **{
            self.rating: self.moved(getattr(p.profile, self.rating))}))


@dataclass(frozen=True)
class Trip:
    """One possession: the team on offense, its shots' expected points (sum of make
    probability x 2 or 3) and the points it scored."""

    offense: str
    start_tick: int
    shots: int = 0
    xp: float = 0.0
    points: int = 0


@dataclass(frozen=True)
class GameRecord:
    roster_seed: int
    sim_seed: int
    modifier: Modifier | None
    ratings: dict[str, dict[str, float]]  # player id -> his ratings, max_speed and wingspan
    trips: tuple[Trip, ...]
    digest: tuple[tuple[int, int], ...]  # (tick, crc32 of the event) for every event, in order

    def allowed(self, team: str) -> tuple[int, float, int]:
        """(trips, xP, points) of `team`'s opponent: what `team` allowed."""
        theirs = [t for t in self.trips if t.offense != team]
        return len(theirs), sum(t.xp for t in theirs), sum(t.points for t in theirs)


def roster(roster_seed: int) -> GameState:
    """The opening state with this seed's sampled profiles and bodies."""
    rng = random.Random(ROSTER_OFFSET + roster_seed)
    return with_sampled_bodies(with_sampled_profiles(five_out_vs_man(), rng), rng)


def ratings_of(state: GameState) -> dict[str, dict[str, float]]:
    return {p.id: vars(p.profile) | {"max_speed": p.max_speed, "wingspan": p.body.wingspan_in}
            for p in state.players}


def shot_points(zone: str) -> int:
    return 3 if zone in ("corner3", "three") else 2


class _Game:
    """One game being played tick by tick, collecting its trips and event digest."""

    def __init__(self, state: GameState, sim_seed: int) -> None:
        self.state = state
        self.rng = random.Random(sim_seed)
        self.computers = [Computer(t) for t in Team]
        self.trips: list[Trip] = []
        self.digest: list[tuple[int, int]] = []

    def tick(self) -> None:
        commands = [c for k in self.computers for c in k.commands(self.state, self.rng)]
        result = step(self.state, commands, self.rng)
        for e in result.events:
            self._count(e)
            self.digest.append((e.tick, zlib.crc32(repr(e).encode())))
        self.state = result.state

    def _count(self, e: Event) -> None:
        if isinstance(e, PossessionStarted):
            self.trips.append(Trip(offense=e.offense, start_tick=e.tick))
        elif not self.trips:
            return  # before the first possession starts: nothing to credit
        elif isinstance(e, ShotTaken):
            t = self.trips[-1]
            self.trips[-1] = replace(t, shots=t.shots + 1,
                                     xp=t.xp + e.expected)
        elif isinstance(e, ShotMade):
            t = self.trips[-1]
            self.trips[-1] = replace(t, points=t.points + e.points)
        elif isinstance(e, FreeThrow) and e.made:
            t = self.trips[-1]
            self.trips[-1] = replace(t, points=t.points + 1)


def _opening(roster_seed: int, modifier: Modifier | None) -> GameState:
    state = roster(roster_seed)
    return modifier.apply(state) if modifier else state


def play_game(roster_seed: int, sim_seed: int, modifier: Modifier | None = None,
              ticks: int = GAME_TICKS) -> GameRecord:
    """Play one computer-vs-computer game and return its trips."""
    state = _opening(roster_seed, modifier)
    game = _Game(state, sim_seed)
    for _ in range(ticks):
        game.tick()
    return GameRecord(roster_seed, sim_seed, modifier, ratings_of(state), tuple(game.trips),
                      tuple(game.digest))


def first_divergence(a: GameRecord, b: GameRecord) -> int | None:
    """The tick of the first event that differs between two games (None: none does)."""
    for x, y in zip(a.digest, b.digest):
        if x != y:
            return min(x[0], y[0])
    n = min(len(a.digest), len(b.digest))
    longer = max(a.digest, b.digest, key=len)
    return longer[n][0] if len(longer) > n else None
