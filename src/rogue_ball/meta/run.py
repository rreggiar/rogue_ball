"""A run: the field is drafted, then rounds are played until one club is left.

A run is saved as its clubs and recorded results, never replayed from its seed: the sim is
still changing, so an old game played again would not come out the same.
"""

import json
import logging
import os
import random
from collections.abc import Callable, Mapping, Sequence
from concurrent.futures import ProcessPoolExecutor
from dataclasses import asdict, dataclass, replace
from pathlib import Path

from rogue_ball.meta.bridge import simulate
from rogue_ball.meta.expect import showings
from rogue_ball.meta.generate import new_coach, new_player
from rogue_ball.meta.growth import SPEED, changes, grown
from rogue_ball.meta.manager import COMPOSITIONS, ORDER, ComputerManager, Manager
from rogue_ball.meta.market import RULES, Pickup, offers, settle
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
    pickups: tuple[tuple[Pickup, ...], ...] = ()  # by round: what each winner took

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

    @property
    def pickups_due(self) -> bool:
        """The last round's winners have yet to pick from the clubs they beat."""
        return len(self.pickups) < len(self.rounds) <= len(RULES)


def stream(seed: int, *label: object) -> random.Random:
    """A separate random stream for each use, so one more draw somewhere moves nothing else."""
    return random.Random("/".join(map(str, (seed, *label))))


def _picked(choice: object, candidates: Sequence) -> object:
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
    coach = _picked(manager.draft_coach(coaches), coaches)
    return Club(club_id, coach.name, coach, tuple(players))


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
    """`state` after its next round, the games played by `play` and the winners grown by it."""
    if state.champion is not None:
        raise ValueError(f"the tournament is over: {state.champion} won")
    log.info("%s", ROUNDS[len(state.rounds)])
    games = play(matchups(state, managers))
    moved = tuple(c for g in games for c in _growth(state, g))
    skipped = ((),) * (len(state.rounds) - len(state.changes))  # played before players grew
    return replace(state, rounds=(*state.rounds, games),
                   changes=(*state.changes, *skipped, moved),
                   clubs=tuple(replace(club, players=tuple(
                       grown(p, [c for c in moved if c.person == p.id]) for p in club.players))
                       for club in state.clubs))


def _growth(state: RunState, game: GameResult) -> list[Change]:
    """What winning `game` does to those who played it: the bench did not."""
    moved = []
    for p in state.club(game.winner).players:
        if p.id not in game.lines:
            continue
        # a game given up early says too little of how he played
        shown = () if game.forfeited_by else showings(p, game.lines[p.id], game.ticks)
        sped = sum(c.amount for cs in state.changes for c in cs
                   if c.person == p.id and c.trait == SPEED)
        moved.extend(changes(p, shown, sped))
    return moved


def take_pickups(state: RunState, managers: Mapping[str, Manager]) -> RunState:
    """`state` after the last round's winners pick from the clubs they beat. Changes nothing
    when that is done already, or there is nothing to pick."""
    if not state.pickups_due:
        return state
    last = len(state.rounds) - 1
    clubs = {c.id: c for c in state.clubs}
    picks = []
    for game in state.rounds[last]:
        club, beaten = clubs[game.winner], clubs[game.loser]
        offered = offers(RULES[last], club, beaten)
        pick = _picked(managers[club.id].pickup(club, beaten, offered), offered)
        clubs[club.id], clubs[beaten.id] = settle(pick, club, beaten)
        picks.append(pick)
    skipped = ((),) * (last - len(state.pickups))  # rounds played before there were pickups
    return replace(state, clubs=tuple(clubs.values()),
                   pickups=(*state.pickups, *skipped, tuple(picks)))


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
        changes=tuple(tuple(Change(**c) for c in cs) for cs in record.get("changes", ())),
        pickups=tuple(tuple(Pickup(**p) for p in ps) for ps in record.get("pickups", ())))


def _club(c: dict) -> Club:
    people = tuple(Person(**(p | {"position": Position(p["position"]),
                                  "physique": Physique(**p["physique"])})) for p in c["players"])
    coach = Coach(**c["coach"])
    return Club(c["id"], c.get("name", coach.name), coach, people)  # older saves have no name
