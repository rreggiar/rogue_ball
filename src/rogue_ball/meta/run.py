"""A run: the field is drafted, then rounds are played until one club is left.

A run is saved as its clubs and recorded results, never replayed from its seed: the sim is
still changing, so an old game played again would not come out the same.
"""

import json
import logging
import os
import random
from collections.abc import Callable, Mapping
from concurrent.futures import ProcessPoolExecutor
from dataclasses import asdict, dataclass, replace
from pathlib import Path

from rogue_ball.meta.bridge import simulate
from rogue_ball.meta.generate import new_coach, new_player
from rogue_ball.meta.manager import COMPOSITIONS, ORDER, ComputerManager, Manager
from rogue_ball.meta.model import (
    Change,
    Club,
    Coach,
    GameResult,
    Matchup,
    Person,
    Physique,
    Position,
)
from rogue_ball.meta.tournament import FIELD, ROUNDS, entrants, pairings

log = logging.getLogger(__name__)

SAVE_VERSION = 1
CANDIDATES = 3  # offered for each draft pick


@dataclass(frozen=True)
class RunState:
    seed: int
    clubs: tuple[Club, ...]  # in draw order
    yours: str  # your club's id
    rounds: tuple[tuple[GameResult, ...], ...] = ()
    changes: tuple[tuple[Change, ...], ...] = ()  # by round: how the winners' players moved

    def club(self, club_id: str) -> Club:
        for c in self.clubs:
            if c.id == club_id:
                return c
        raise KeyError(club_id)

    @property
    def still_in(self) -> tuple[str, ...]:
        return entrants([c.id for c in self.clubs], self.rounds)

    @property
    def champion(self) -> str | None:
        return self.still_in[0] if len(self.still_in) == 1 else None

    @property
    def alive(self) -> bool:
        """Your club has not lost."""
        return self.yours in self.still_in


def stream(seed: int, *label: object) -> random.Random:
    """A separate random stream for each use, so one more draw somewhere moves nothing else."""
    return random.Random("/".join(map(str, (seed, *label))))


def _picked(choice: object, candidates: list) -> object:
    if choice not in candidates:
        raise ValueError(f"{choice} was not on offer")
    return choice


def draft_club(club_id: str, manager: Manager, rng: random.Random) -> Club:
    """Build a club: a composition, then one of CANDIDATES for each place and for coach."""
    composition = manager.composition()
    if composition not in COMPOSITIONS:
        raise ValueError(f"{composition} is not one of {COMPOSITIONS}")
    players: list[Person] = []
    for position, count in zip(ORDER, composition, strict=True):
        for _ in range(count):
            offered = [new_player(rng, f"{club_id}-p{len(players) + 1}{letter}", position)
                       for letter in "abc"[:CANDIDATES]]
            players.append(_picked(manager.draft_player(offered, tuple(players)), offered))
    coaches = [new_coach(rng, f"{club_id}-c{letter}") for letter in "abc"[:CANDIDATES]]
    return Club(club_id, _picked(manager.draft_coach(coaches), coaches), tuple(players))


def computer_managers(seed: int) -> dict[str, Manager]:
    ids = [f"club-{i:02d}" for i in range(1, FIELD + 1)]
    return {i: ComputerManager(stream(seed, "manager", i)) for i in ids}


def new_run(seed: int, managers: Mapping[str, Manager]) -> RunState:
    """Draft every club (`managers`: club id -> who runs it). Yours is the first in the draw."""
    if len(managers) != FIELD:
        raise ValueError(f"a tournament has {FIELD} clubs, not {len(managers)}")
    clubs = tuple(draft_club(i, m, stream(seed, "draft", i)) for i, m in managers.items())
    return RunState(seed, clubs, yours=clubs[0].id)


def matchups(state: RunState, managers: Mapping[str, Manager]) -> tuple[Matchup, ...]:
    """The next round's games. Your club is always the home team, the side the app plays."""
    games = []
    for home, away in pairings(state.still_in):
        if away == state.yours:
            home, away = away, home
        clubs = state.club(home), state.club(away)
        games.append(Matchup(*clubs, *(managers[c.id].lineup(c) for c in clubs),
                             seed=f"{state.seed}/game/{len(state.rounds)}/{home}/{away}"))
    return tuple(games)


def simulate_all(games: tuple[Matchup, ...], workers: int) -> tuple[GameResult, ...]:
    """Each game in its own process, results in order."""
    with ProcessPoolExecutor(min(workers, len(games))) as pool:
        return tuple(pool.map(simulate, games))


def play_round(state: RunState, managers: Mapping[str, Manager],
               play: Callable[[tuple[Matchup, ...]], tuple[GameResult, ...]]) -> RunState:
    """`state` after its next round, the games played by `play`."""
    if state.champion is not None:
        raise ValueError(f"the tournament is over: {state.champion} won")
    log.info("%s", ROUNDS[len(state.rounds)])
    return replace(state, rounds=(*state.rounds, play(matchups(state, managers))))


def save(state: RunState, path: Path) -> None:
    """Write beside the old save, then swap, so a crash never leaves half a file."""
    path.parent.mkdir(parents=True, exist_ok=True)
    new = path.with_suffix(path.suffix + ".new")
    new.write_text(json.dumps({"version": SAVE_VERSION} | asdict(state), indent=1))
    os.replace(new, path)


def load(path: Path) -> RunState:
    record = json.loads(path.read_text())
    if record.get("version") != SAVE_VERSION:
        raise ValueError(f"{path} is save version {record.get('version')}, not {SAVE_VERSION}")
    return RunState(
        seed=record["seed"],
        clubs=tuple(_club(c) for c in record["clubs"]),
        yours=record["yours"],
        rounds=tuple(tuple(GameResult(**g) for g in games) for games in record["rounds"]),
        # a save from before players grew has none
        changes=tuple(tuple(Change(**c) for c in cs) for cs in record.get("changes", ())))


def _club(c: dict) -> Club:
    people = tuple(Person(**(p | {"position": Position(p["position"]),
                                  "physique": Physique(**p["physique"])})) for p in c["players"])
    return Club(c["id"], Coach(**c["coach"]), people)
