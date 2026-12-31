"""Headless runner: simulate a seeded game (autopilot vs autopilot) and log events as JSON Lines."""

import argparse
import logging
import random
from collections import Counter
from concurrent.futures import ProcessPoolExecutor
from dataclasses import dataclass
from pathlib import Path

from rogue_ball.sim.autopilot import Computer
from rogue_ball.sim.events import (
    Backcourt,
    BallStripped,
    Charge,
    EventLog,
    FiveSeconds,
    OutOfBounds,
    PassStolen,
    PlayCalled,
    PossessionStarted,
    ShotClockViolation,
    ShotMade,
    ShotTaken,
    ThreeSeconds,
)
from rogue_ball.sim.setup import (
    five_out_vs_man,
    roster_lines,
    with_sampled_bodies,
    with_sampled_profiles,
)
from rogue_ball.sim.state import Coverage, GameState, Pressure, Scheme, Team
from rogue_ball.sim.step import TICK_HZ, step

log = logging.getLogger("rogue_ball.cli")


@dataclass(frozen=True)
class Summary:
    state: GameState
    events: Counter
    possessions: Counter  # by team
    shots_vs: Counter  # by the scheme the shooting team faced
    points_vs: Counter
    turnovers: Counter  # by the team that lost the ball
    shots_by_pressure: Counter  # by the pressure the shooting team faced
    points_by_pressure: Counter
    shots_by_coverage: Counter  # by the screen coverage the shooting team faced
    points_by_coverage: Counter
    plays: Counter  # plays called, by name

    def points_per_possession(self, team: Team) -> float:
        return self.state.score[team] / max(self.possessions[team], 1)


def scheme_faced(state: GameState, shooter: str) -> Scheme:
    """The call of the shooter's opponent (a made shot has already flipped `state.offense`)."""
    return state.calls[state.player(shooter).team.opponent]


def pressure_faced(state: GameState, shooter: str) -> Pressure:
    return state.calls.pressure(state.player(shooter).team.opponent)


def coverage_faced(state: GameState, shooter: str) -> Coverage:
    return state.calls.coverage(state.player(shooter).team.opponent)


def simulate(seed: int, ticks: int, out: Path, roster_seed: int | None = None) -> Summary:
    """Run `ticks` steps from the opening setup, both teams on autopilot. With a roster
    seed every player gets sampled ratings and a sampled body; without one everyone is
    league average with his slot's archetype body."""
    rng = random.Random(seed)
    state = five_out_vs_man()
    if roster_seed is not None:
        roster_rng = random.Random(roster_seed)  # ratings, then bodies
        state = with_sampled_bodies(with_sampled_profiles(state, roster_rng), roster_rng)
        for line in roster_lines(state):
            log.info("roster: %s", line)
    computers = [Computer(team) for team in Team]
    events: Counter = Counter()
    possessions: Counter = Counter({state.offense: 1})
    shots_vs: Counter = Counter()
    points_vs: Counter = Counter()
    turnovers: Counter = Counter()
    shots_by_pressure: Counter = Counter()
    points_by_pressure: Counter = Counter()
    shots_by_coverage: Counter = Counter()
    points_by_coverage: Counter = Counter()
    plays: Counter = Counter()
    out.parent.mkdir(parents=True, exist_ok=True)
    with out.open("w") as f:
        event_log = EventLog(f)
        for _ in range(ticks):
            commands = [c for computer in computers for c in computer.commands(state, rng)]
            result = step(state, commands, rng)
            state = result.state
            event_log.write([r for computer in computers for r in computer.take_reads()])
            event_log.write(result.events)
            for e in result.events:
                events[e.kind] += 1
                if isinstance(e, PossessionStarted):
                    possessions[Team(e.offense)] += 1
                elif isinstance(e, ShotTaken):
                    shots_vs[scheme_faced(state, e.shooter)] += 1
                    shots_by_pressure[pressure_faced(state, e.shooter)] += 1
                    shots_by_coverage[coverage_faced(state, e.shooter)] += 1
                elif isinstance(e, ShotMade):
                    points_vs[scheme_faced(state, e.shooter)] += e.points
                    points_by_pressure[pressure_faced(state, e.shooter)] += e.points
                    points_by_coverage[coverage_faced(state, e.shooter)] += e.points
                elif isinstance(e, PassStolen):
                    turnovers[state.player(e.passer).team] += 1
                elif isinstance(e, BallStripped):
                    turnovers[state.player(e.holder).team] += 1
                elif isinstance(e, FiveSeconds):
                    turnovers[state.player(e.inbounder).team] += 1
                elif isinstance(e, ShotClockViolation | Charge):
                    turnovers[state.player(e.holder).team] += 1
                elif isinstance(e, ThreeSeconds | OutOfBounds | Backcourt):
                    turnovers[state.player(e.player).team] += 1
                elif isinstance(e, PlayCalled):
                    plays[e.play] += 1
    return Summary(state, events, possessions, shots_vs, points_vs, turnovers,
                   shots_by_pressure, points_by_pressure, shots_by_coverage,
                   points_by_coverage, plays)


def _simulate_job(job: tuple[int, int, Path, int | None]) -> Summary:
    return simulate(*job)


def simulate_many(seeds: list[int], ticks: int, out_dir: Path,
                  roster_seeds: list[int] | None = None) -> list[Summary]:
    """`simulate` each seed in its own process (one core each); logs go to
    out_dir/seed-N.jsonl. Results come back in seed order."""
    rosters = roster_seeds if roster_seeds is not None else [None] * len(seeds)
    jobs = [(seed, ticks, out_dir / f"seed-{seed}.jsonl", roster)
            for seed, roster in zip(seeds, rosters, strict=True)]
    with ProcessPoolExecutor() as pool:
        return list(pool.map(_simulate_job, jobs))


def run(argv: list[str] | None = None) -> Summary:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--seed", type=int, default=0)
    parser.add_argument("--ticks", type=int, default=600 * TICK_HZ, help="default: 10 minutes")
    parser.add_argument("--out", type=Path, default=Path("runs/sim.jsonl"))
    parser.add_argument("--roster-seed", type=int, help="sample player ratings from this seed")
    args = parser.parse_args(argv)
    logging.basicConfig(level=logging.INFO, format="%(levelname)s %(name)s: %(message)s")
    summary = simulate(args.seed, args.ticks, args.out, args.roster_seed)
    for team in Team:
        log.info("%s: %d pts, %d possessions, %.3f pts/poss, %d turnovers", team,
                 summary.state.score[team], summary.possessions[team],
                 summary.points_per_possession(team), summary.turnovers[team])
    for scheme, shots in sorted(summary.shots_vs.items()):
        log.info("vs %s: %d shots, %.3f pts/shot", scheme, shots, summary.points_vs[scheme] / shots)
    for pressure, shots in sorted(summary.shots_by_pressure.items()):
        log.info("vs %s: %d shots, %.3f pts/shot", pressure, shots,
                 summary.points_by_pressure[pressure] / shots)
    for coverage, shots in sorted(summary.shots_by_coverage.items()):
        log.info("vs %s screens: %d shots, %.3f pts/shot", coverage, shots,
                 summary.points_by_coverage[coverage] / shots)
    log.info("plays called: %s", dict(summary.plays))
    log.info("seed=%d ticks=%d events=%s -> %s", args.seed, args.ticks, dict(summary.events),
             args.out)
    return summary


def main() -> None:
    run()
