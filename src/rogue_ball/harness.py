"""PnR harness: computer-vs-computer games with the offense forced to pick and rolls.

The user plays pick-and-roll heavy, often five out with shooting bigs, and ordinary
computer games under-sample that. Here both offenses call only the half-court ball-screen
plays (PNR_PLAYS) on a PLAY_RATE share of trips, out of one alignment held for the
whole game, with sampled rosters ("sampled") or the same rosters with shooting bigs
("shooting bigs": slots 4 and 5 shoot threes at BIG_THREE or better). Each defense is
the normal computer coach: it picks and changes its own scheme, coverage and help.

Measurement only: no mechanic or decision changes. The alignment is held by dropping the
style coach's SetAlignment commands; everything else the computers command goes through.

Per game it keeps one `ShotRow` per shot and one `TripRow` per possession (the defending
scout's `Defended`: expected points and damage label), and counts the defensive coach's
calls. `main` prints tables and pickles the rows:

    uv run rogue-ball-pnr --games 64 --out runs/pnr.pkl
"""

import argparse
import logging
import pickle
import random
from collections import Counter, defaultdict
from concurrent.futures import ProcessPoolExecutor
from dataclasses import dataclass, field
from pathlib import Path

from rogue_ball.fastcopy import replace
from rogue_ball.sim.alignments import ALIGNMENTS, LEFT
from rogue_ball.sim.autopilot import Computer, OffensiveCoach, Scout
from rogue_ball.sim.commands import SetAlignment
from rogue_ball.sim.events import CoverageSet, DefenseSet, HelpSet, ShotTaken
from rogue_ball.sim.fouls import expected_points
from rogue_ball.sim.plays import load_playbook
from rogue_ball.sim.setup import five_out_vs_man, with_sampled_profiles
from rogue_ball.sim.shooting import shot_odds
from rogue_ball.sim.state import AlignmentCalls, GameState, Player, Scheme, Team
from rogue_ball.sim.step import TICK_HZ, step

log = logging.getLogger("rogue_ball.harness")

PNR_PLAYS = ("high pick and roll", "spain pick and roll", "pick and pop")  # drag is a
# transition play, which the offensive coach never draws
PLAY_RATE = 0.9  # share of half-court trips that start with a ball screen
BIG_THREE = 0.75  # "shooting bigs": the 4 and 5's three rating at least this (~top 5%)
BIGS = (4, 5)
ROSTERS = ("sampled", "shooting bigs")
SPACED = ("five out", "four out one in")
ALL_SETS = tuple(name for name in ALIGNMENTS if not name.endswith(LEFT))
OPEN_FROM = 5.0  # feet from the nearest hand to the ball at the release (about 8 ft off
# an average shooter; shooting.contest_distance): an open look
CROWD_WITHIN = 6.0  # feet from the shooter: a defender crowding him
INSIDE = ("rim", "short")
ZONES = ("rim", "short", "mid", "corner3", "three")
GAME_TICKS = 12 * 60 * TICK_HZ


@dataclass(frozen=True)
class ShotRow:
    """One shot. `xp` is its expected points at release (make odds x value, with the free
    throws a foul brings), as the defending scout values it; `kind` the damage the scout
    would name it if it were the trip's first good look. Calls are those in force at the release."""

    seed: int
    alignment: str
    roster: str
    offense: str
    possession: int
    tick: int
    shooter: str
    zone: str
    distance: float
    contest: float  # feet from the nearest hand to the ball, as the shot odds see it
    crowd: int  # defenders within CROWD_WITHIN of the shooter
    probability: float
    points: int  # its value: 2 or 3
    made: bool
    xp: float
    kind: str
    play: str | None
    scheme: str
    coverage: str
    help: str
    pressure: str


@dataclass(frozen=True)
class TripRow:
    """One possession, as the defending scout filed it (`Defended`), with the calls in
    force at its end. `looks` is every shot's (xp, kind) in order, so a different
    GOOD_LOOK can relabel the trip: its damage is the first look at or over it."""

    seed: int
    alignment: str
    roster: str
    offense: str
    possession: int
    xp: float
    points: int
    damage: str | None
    shooter: str | None
    looks: tuple[tuple[float, str], ...]
    play: str | None
    pace: str
    scheme: str
    coverage: str
    help: str
    pressure: str


@dataclass(frozen=True)
class GameRows:
    seed: int
    alignment: str
    roster: str
    shots: list[ShotRow]
    trips: list[TripRow]
    calls: Counter  # (team, call kind, value) -> times called


def pnr_computer(team: Team, play_rate: float = PLAY_RATE) -> Computer:
    """The normal computer, its offensive coach limited to PNR_PLAYS at `play_rate`."""
    book = load_playbook()
    scout = Scout(team)
    offense = OffensiveCoach(team, play_rate=play_rate, scout=scout,
                             playbook={name: book[name] for name in PNR_PLAYS})
    return Computer(team, offense=offense, scout=scout)


def with_shooting_bigs(state: GameState, three: float = BIG_THREE) -> GameState:
    """Every team's slots in BIGS shoot threes at `three` or better."""
    def lift(p: Player) -> Player:
        if int(p.id.split("-")[1]) not in BIGS:
            return p
        return replace(p, profile=replace(p.profile, three=max(p.profile.three, three)))
    return replace(state, players=tuple(lift(p) for p in state.players))


def opening(seed: int, alignment: str, roster: str) -> GameState:
    """The tip: sampled rosters (Random(1000 + seed)), both teams in `alignment`."""
    state = with_sampled_profiles(five_out_vs_man(), random.Random(1000 + seed))
    if roster == "shooting bigs":
        state = with_shooting_bigs(state)
    elif roster != "sampled":
        raise ValueError(f"unknown roster {roster!r}; expected one of {ROSTERS}")
    return replace(state, alignment=AlignmentCalls(alignment, alignment))


def _calls(state: GameState, team: Team) -> dict[str, str]:
    """`team`'s defensive calls in force."""
    calls = state.calls
    return {"scheme": str(calls[team]), "coverage": str(calls.coverage(team)),
            "help": str(calls.help(team)), "pressure": str(calls.pressure(team))}


def _crowd(state: GameState, shooter: Player) -> int:
    return sum(1 for d in state.team(shooter.team.opponent)
               if d.position.distance_to(shooter.position) <= CROWD_WITHIN)


def play_game(seed: int, alignment: str, roster: str, ticks: int = GAME_TICKS,
              play_rate: float = PLAY_RATE) -> GameRows:
    """One seeded game, both teams on the PnR computer, the alignment held."""
    rng = random.Random(seed)
    state = opening(seed, alignment, roster)
    computers = {team: pnr_computer(team, play_rate) for team in Team}
    shots: list[ShotRow] = []
    looks: dict[int, list[tuple[float, str]]] = defaultdict(list)
    points: Counter = Counter()  # possession -> points scored (made at release)
    plays: dict[int, str] = {}
    trips: list[TripRow] = []
    filed = {team: 0 for team in Team}
    calls: Counter = Counter()
    pending: list[tuple[GameState, ShotTaken]] = []
    prev = state
    for _ in range(ticks):
        commands = [c for computer in computers.values()
                    for c in computer.commands(state, rng) if not isinstance(c, SetAlignment)]
        # the scouts have now seen `state`: label its shots, file its closed trips
        for before, shot in pending:
            row = _shot_row(seed, alignment, roster, before, shot, computers, plays)
            shots.append(row)
            looks[row.possession].append((row.xp, row.kind))
            points[row.possession] += row.points * row.made
        pending = []
        for team, computer in computers.items():
            for d in computer.scout.defended[filed[team]:]:
                damage = None if d.damage is None else str(d.damage)
                trips.append(TripRow(
                    seed, alignment, roster, str(team.opponent), prev.possession, d.points,
                    points[prev.possession], damage, d.shooter,
                    tuple(looks[prev.possession]), plays.get(prev.possession),
                    str(prev.pace[team.opponent]), **_calls(prev, team)))
            filed[team] = len(computer.scout.defended)
        result = step(state, commands, rng)
        for e in result.events:
            if isinstance(e, ShotTaken):
                pending.append((replace(state, tick=result.state.tick), e))
            elif isinstance(e, DefenseSet):
                calls[e.team, "scheme", e.scheme] += 1
            elif isinstance(e, CoverageSet):
                calls[e.team, "coverage", e.coverage] += 1
            elif isinstance(e, HelpSet):
                calls[e.team, "help", e.help] += 1
        prev, state = state, result.state
        if state.play is not None:
            plays.setdefault(state.possession, state.play.play.name)
    return GameRows(seed, alignment, roster, shots, trips, calls)


def _shot_row(seed: int, alignment: str, roster: str, before: GameState, shot: ShotTaken,
              computers: dict[Team, Computer], plays: dict[int, str]) -> ShotRow:
    shooter = before.player(shot.shooter)
    defense = shooter.team.opponent
    value = 3 if shot.zone in ("corner3", "three") else 2
    odds = shot_odds(before, shot.shooter)  # unrounded, as the scout
    probability = odds.probability
    kind = computers[defense].scout._damage(before, shot.shooter, value)
    return ShotRow(seed, alignment, roster, str(shooter.team), before.possession, shot.tick,
                   shot.shooter, shot.zone, shot.distance, shot.contest,
                   _crowd(before, shooter), probability, value, shot.made,
                   expected_points(odds, shooter), str(kind), plays.get(before.possession),
                   **_calls(before, defense))


def _play_job(job: tuple[int, str, str, int, float]) -> GameRows:
    return play_game(*job)


def play_many(seeds: list[int], alignments: list[str], rosters: list[str],
              ticks: int = GAME_TICKS, play_rate: float = PLAY_RATE,
              workers: int | None = None) -> list[GameRows]:
    """Every (alignment, roster, seed), one process per game."""
    jobs = [(seed, alignment, roster, ticks, play_rate)
            for alignment in alignments for roster in rosters for seed in seeds]
    with ProcessPoolExecutor(max_workers=workers) as pool:
        return list(pool.map(_play_job, jobs, chunksize=1))


# --- tables ---

def condition(trip: TripRow) -> tuple[str, str, str, str]:
    """(alignment, roster, scheme, coverage); a zone has no screen coverage."""
    coverage = trip.coverage if trip.scheme == Scheme.MAN else "-"
    return trip.alignment, trip.roster, trip.scheme, coverage


def _shots_by_trip(games: list[GameRows]) -> dict[tuple, list[ShotRow]]:
    by_trip: dict[tuple, list[ShotRow]] = defaultdict(list)
    for game in games:
        for s in game.shots:
            by_trip[s.alignment, s.roster, s.seed, s.possession].append(s)
    return by_trip


def condition_table(games: list[GameRows]) -> str:
    """One line per (alignment, roster, scheme, coverage faced at the trip's end)."""
    by_trip = _shots_by_trip(games)
    trips: dict[tuple, list[TripRow]] = defaultdict(list)
    for game in games:
        for t in game.trips:
            trips[condition(t)].append(t)
    head = (f"{'alignment':<17}{'roster':<14}{'scheme':<9}{'cov':<7}{'trips':>6}{'pts':>6}"
            f"{'xP':>6}{'dmg':>5}{'shots':>6}" + "".join(f"{z:>8}" for z in ZONES)
            + f"{'open8':>6}{'crowd':>6}")
    lines = [head, "-" * len(head)]
    for key in sorted(trips):
        rows = trips[key]
        shots = [s for t in rows for s in by_trip[t.alignment, t.roster, t.seed, t.possession]]
        zones = Counter(s.zone for s in shots)
        inside = [s.crowd for s in shots if s.zone in INSIDE]
        n = max(len(shots), 1)
        lines.append(
            f"{key[0]:<17}{key[1]:<14}{key[2]:<9}{key[3]:<7}{len(rows):>6}"
            f"{sum(t.points for t in rows) / len(rows):>6.2f}"
            f"{sum(t.xp for t in rows) / len(rows):>6.2f}"
            f"{sum(t.damage is not None for t in rows) / len(rows):>5.2f}{len(shots):>6}"
            + "".join(f"{zones[z] / n:>8.2f}" for z in ZONES)
            + f"{sum(s.contest >= OPEN_FROM for s in shots) / n:>6.2f}"
            f"{sum(inside) / max(len(inside), 1):>6.2f}")
    return "\n".join(lines)


def calls_table(games: list[GameRows]) -> str:
    """Per (alignment, roster): trips, points and the defensive coaches' calls, summed over
    both teams and every game (the opening call included)."""
    by: dict[tuple, list[GameRows]] = defaultdict(list)
    for game in games:
        by[game.alignment, game.roster].append(game)
    values = sorted({(kind, value) for g in games for _, kind, value in g.calls})
    head = f"{'alignment':<17}{'roster':<14}{'trips':>6}{'pts':>6}{'xP':>6}" + "".join(
        f"{value[:7]:>8}" for _, value in values)
    lines = [head, "-" * len(head)]
    for key in sorted(by):
        trips = [t for g in by[key] for t in g.trips]
        calls: Counter = Counter()
        for g in by[key]:
            for (_, kind, value), n in g.calls.items():
                calls[kind, value] += n
        lines.append(f"{key[0]:<17}{key[1]:<14}{len(trips):>6}"
                     f"{sum(t.points for t in trips) / max(len(trips), 1):>6.2f}"
                     f"{sum(t.xp for t in trips) / max(len(trips), 1):>6.2f}"
                     + "".join(f"{calls[v]:>8}" for v in values))
    return "\n".join(lines)


def crowd_table(games: list[GameRows]) -> str:
    """Inside shots (rim, short) by defenders within CROWD_WITHIN: count, FG, xP/shot."""
    by: dict[int, list[ShotRow]] = defaultdict(list)
    for game in games:
        for s in game.shots:
            if s.zone in INSIDE:
                by[min(s.crowd, 3)].append(s)
    lines = [f"{'crowd':<7}{'shots':>7}{'FG':>7}{'xP':>7}"]
    for crowd in sorted(by):
        rows = by[crowd]
        lines.append(f"{str(crowd) + ('+' if crowd == 3 else ''):<7}{len(rows):>7}"
                     f"{sum(s.made for s in rows) / len(rows):>7.3f}"
                     f"{sum(s.xp for s in rows) / len(rows):>7.3f}")
    return "\n".join(lines)


@dataclass(frozen=True)
class Run:
    """What the pickle holds: every game's rows and the arguments that made them."""

    games: list[GameRows]
    args: dict = field(default_factory=dict)

    @property
    def shots(self) -> list[ShotRow]:
        return [s for g in self.games for s in g.shots]

    @property
    def trips(self) -> list[TripRow]:
        return [t for g in self.games for t in g.trips]


def load(path: Path) -> Run:
    with path.open("rb") as f:
        return pickle.load(f)


def run(argv: list[str] | None = None) -> Run:
    parser = argparse.ArgumentParser(description=__doc__,
                                     formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--games", type=int, default=64, help="seeds per alignment and roster")
    parser.add_argument("--first-seed", type=int, default=0)
    parser.add_argument("--minutes", type=float, default=12.0)
    parser.add_argument("--alignments", nargs="+", default=list(ALL_SETS),
                        help=f"default: every set ({len(ALL_SETS)}); 'spaced' = {SPACED}")
    parser.add_argument("--rosters", nargs="+", default=list(ROSTERS), choices=ROSTERS)
    parser.add_argument("--play-rate", type=float, default=PLAY_RATE)
    parser.add_argument("--workers", type=int)
    parser.add_argument("--out", type=Path, default=Path("runs/pnr.pkl"))
    args = parser.parse_args(argv)
    logging.basicConfig(level=logging.INFO, format="%(levelname)s %(name)s: %(message)s")
    logging.getLogger("rogue_ball.sim").setLevel(logging.WARNING)  # the coaches' reads
    alignments = list(SPACED) if args.alignments == ["spaced"] else args.alignments
    unknown = [a for a in alignments if a not in ALIGNMENTS]
    if unknown:
        parser.error(f"unknown alignments {unknown}")
    seeds = list(range(args.first_seed, args.first_seed + args.games))
    log.info("%d games: %d alignments x %d rosters x %d seeds, %.1f min each",
             len(seeds) * len(alignments) * len(args.rosters), len(alignments),
             len(args.rosters), len(seeds), args.minutes)
    games = play_many(seeds, alignments, args.rosters, round(args.minutes * 60 * TICK_HZ),
                      args.play_rate, args.workers)
    result = Run(games, vars(args) | {"out": str(args.out)})
    args.out.parent.mkdir(parents=True, exist_ok=True)
    with args.out.open("wb") as f:
        pickle.dump(result, f)
    print(condition_table(games), calls_table(games), crowd_table(games), sep="\n\n")
    log.info("rows -> %s (harness.load(path).trips / .shots)", args.out)
    return result


def main() -> None:
    run()

