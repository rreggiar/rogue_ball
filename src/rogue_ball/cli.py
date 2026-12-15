"""Headless runner: simulate a seeded game and write the event log as JSON Lines."""

import argparse
import logging
import random
from collections import Counter
from pathlib import Path

from rogue_ball.sim.autopilot import swing_passes
from rogue_ball.sim.events import EventLog
from rogue_ball.sim.setup import five_out_vs_man
from rogue_ball.sim.step import step

log = logging.getLogger("rogue_ball.cli")


def simulate(seed: int, ticks: int, out: Path) -> Counter:
    """Run `ticks` steps from the default setup; return counts of event kinds."""
    rng = random.Random(seed)
    state = five_out_vs_man()
    counts: Counter = Counter()
    out.parent.mkdir(parents=True, exist_ok=True)
    with out.open("w") as f:
        event_log = EventLog(f)
        for _ in range(ticks):
            result = step(state, swing_passes(state, rng), rng)
            state = result.state
            event_log.write(result.events)
            counts.update(e.kind for e in result.events)
    return counts


def main(argv: list[str] | None = None) -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--seed", type=int, default=0)
    parser.add_argument("--ticks", type=int, default=200)
    parser.add_argument("--out", type=Path, default=Path("runs/sim.jsonl"))
    args = parser.parse_args(argv)
    logging.basicConfig(level=logging.INFO, format="%(levelname)s %(name)s: %(message)s")
    counts = simulate(args.seed, args.ticks, args.out)
    log.info("seed=%d ticks=%d events=%s -> %s", args.seed, args.ticks, dict(counts), args.out)
