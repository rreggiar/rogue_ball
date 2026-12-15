"""Headless runner: simulate a seeded game (autopilot vs autopilot) and log events as JSON Lines."""

import argparse
import logging
import random
from collections import Counter
from dataclasses import dataclass
from pathlib import Path

from rogue_ball.sim.autopilot import run_offense
from rogue_ball.sim.events import EventLog, PossessionStarted
from rogue_ball.sim.setup import five_out_vs_man
from rogue_ball.sim.state import GameState, Team
from rogue_ball.sim.step import TICK_HZ, step

log = logging.getLogger("rogue_ball.cli")


@dataclass(frozen=True)
class Summary:
    state: GameState
    events: Counter
    possessions: Counter  # by team

    def points_per_possession(self, team: Team) -> float:
        return self.state.score[team] / max(self.possessions[team], 1)


def simulate(seed: int, ticks: int, out: Path) -> Summary:
    """Run `ticks` steps from the opening setup, both teams on autopilot."""
    rng = random.Random(seed)
    state = five_out_vs_man()
    events: Counter = Counter()
    possessions: Counter = Counter({state.offense: 1})
    out.parent.mkdir(parents=True, exist_ok=True)
    with out.open("w") as f:
        event_log = EventLog(f)
        for _ in range(ticks):
            commands = run_offense(state, rng, Team.HOME) + run_offense(state, rng, Team.AWAY)
            result = step(state, commands, rng)
            state = result.state
            event_log.write(result.events)
            for e in result.events:
                events[e.kind] += 1
                if isinstance(e, PossessionStarted):
                    possessions[Team(e.offense)] += 1
    return Summary(state, events, possessions)


def run(argv: list[str] | None = None) -> Summary:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--seed", type=int, default=0)
    parser.add_argument("--ticks", type=int, default=600 * TICK_HZ, help="default: 10 minutes")
    parser.add_argument("--out", type=Path, default=Path("runs/sim.jsonl"))
    args = parser.parse_args(argv)
    logging.basicConfig(level=logging.INFO, format="%(levelname)s %(name)s: %(message)s")
    summary = simulate(args.seed, args.ticks, args.out)
    for team in Team:
        log.info("%s: %d pts, %d possessions, %.3f pts/poss", team, summary.state.score[team],
                 summary.possessions[team], summary.points_per_possession(team))
    log.info("seed=%d ticks=%d events=%s -> %s", args.seed, args.ticks, dict(summary.events),
             args.out)
    return summary


def main() -> None:
    run()
