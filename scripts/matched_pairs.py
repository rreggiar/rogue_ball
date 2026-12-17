"""Play matched-pair games: a baseline game per (roster seed, sim seed) and, for each
modifier, the same seeds with that one change. Pickles every GameRecord and prints each
modifier's paired difference from the first arm in what the modified team allowed.

    uv run scripts/matched_pairs.py out.pkl --games 400 --mod on_ball_d:+0.15:home
    uv run scripts/matched_pairs.py out.pkl --rosters 4 --sims 64 --mod awareness:+0.15:home
    uv run scripts/matched_pairs.py out.pkl --games 300 --mod on_ball_d:=0.2:home-1 \\
        --mod on_ball_d:=0.8:home-1 --no-baseline

A modifier is rating:change:who, where change is +d / -d (a shift) or =v (a value) and who
is a team (home / away: all five) or one player id. --games N plays roster seed i with sim
seed i (rosters vary); --rosters R --sims K plays K sim seeds on each of R rosters.
"""

import argparse
import logging
import pickle
import statistics as st
import time
from concurrent.futures import ProcessPoolExecutor

from rogue_ball.pairs import GameRecord, Modifier, first_divergence, play_game

log = logging.getLogger("matched_pairs")


def parse_modifier(text: str) -> Modifier:
    rating, change, who = text.split(":")
    team = who if who in ("home", "away") else None
    player = None if team else who
    if change.startswith("="):
        return Modifier(rating, value=float(change[1:]), team=team, player=player)
    return Modifier(rating, delta=float(change), team=team, player=player)


def _play(job: tuple[int, int, Modifier | None]) -> GameRecord:
    return play_game(*job)


def per_100(record: GameRecord, team: str) -> tuple[float, float]:
    trips, xp, pts = record.allowed(team)
    return 100 * xp / trips, 100 * pts / trips


def summarize(a: list[GameRecord], b: list[GameRecord], label: str, team: str) -> None:
    """Paired difference (b - a) in what `team` allowed, with its se, and divergence ticks."""
    dx = [per_100(y, team)[0] - per_100(x, team)[0] for x, y in zip(a, b)]
    dp = [per_100(y, team)[1] - per_100(x, team)[1] for x, y in zip(a, b)]
    ticks = [first_divergence(x, y) for x, y in zip(a, b)]
    n = len(dx)
    se = (lambda d: st.stdev(d) / n ** 0.5) if n > 1 else (lambda d: float("nan"))
    seen = sorted(t for t in ticks if t is not None)
    print(f"{label}  n={n}  {team} allowed: xP/100 {st.mean(dx):+.2f} ± {se(dx):.2f}"
          f"  pts/100 {st.mean(dp):+.2f} ± {se(dp):.2f}"
          f"  first divergence tick median {st.median(seen) if seen else '-'}"
          f" (never: {n - len(seen)})")


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__,
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("out")
    ap.add_argument("--games", type=int, help="pairs with roster seed i and sim seed i")
    ap.add_argument("--rosters", type=int, help="fixed-roster design: this many rosters")
    ap.add_argument("--sims", type=int, help="fixed-roster design: sim seeds per roster")
    ap.add_argument("--first", type=int, default=0, help="first seed")
    ap.add_argument("--mod", action="append", default=[], type=parse_modifier)
    ap.add_argument("--no-baseline", action="store_true", help="pair the modifiers only")
    ap.add_argument("--workers", type=int, default=16)
    args = ap.parse_args()
    logging.basicConfig(level=logging.WARNING, format="%(asctime)s %(message)s")
    log.setLevel(logging.INFO)  # progress only; the sim's own INFO logs stay quiet

    if args.games:
        seeds = [(args.first + i, args.first + i) for i in range(args.games)]
    else:
        seeds = [(args.first + r, s) for r in range(args.rosters) for s in range(args.sims)]
    arms: list[Modifier | None] = ([] if args.no_baseline else [None]) + args.mod
    jobs = [(r, s, m) for m in arms for r, s in seeds]
    log.info("%d games: %d seeds x %d arms, %d workers", len(jobs), len(seeds), len(arms),
             args.workers)
    start, records = time.time(), []
    with ProcessPoolExecutor(args.workers) as pool:
        for i, record in enumerate(pool.map(_play, jobs, chunksize=1), start=1):
            records.append(record)
            if i % 50 == 0 or i == len(jobs):
                log.info("%d/%d games, %.0f s", i, len(jobs), time.time() - start)
    with open(args.out, "wb") as f:
        pickle.dump(records, f)

    by_arm = [records[k * len(seeds):(k + 1) * len(seeds)] for k in range(len(arms))]
    for mb, b in zip(arms[1:], by_arm[1:]):  # each later arm against the first
        summarize(by_arm[0], b, f"{arms[0]} -> {mb}", mb.team or mb.player.split("-")[0])


if __name__ == "__main__":
    main()
