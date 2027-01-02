"""Refit what `meta/expect.py` expects of a player, from the sim's own games.

    uv run --with numpy scripts/fit_growth.py --collect GAMES.jsonl --runs 38 --first 1000
    uv run --with numpy scripts/fit_growth.py --fit GAMES.jsonl

Collecting plays the first round of `--runs` drafted tournaments (304 games took about 4
minutes with 12 workers). Fitting prints each model's base and weights, with z scores, and
the typical use. Refit when the sim's odds or the draft's spread change.
"""

import argparse
import json
from concurrent.futures import ProcessPoolExecutor
from dataclasses import asdict
from pathlib import Path

import numpy as np

from rogue_ball.meta.bridge import simulate
from rogue_ball.meta.expect import HEIGHT_IN, PER_TICKS
from rogue_ball.meta.model import AVERAGE
from rogue_ball.meta.run import computer_managers, matchups, new_run


def first_round(seed: int) -> list[dict]:
    """One row per starter: who he is, his box score line and the game's length."""
    managers = computer_managers(seed)
    rows = []
    for game in matchups(new_run(seed, managers), managers):
        result = simulate(game)
        for club, five in ((game.home, game.home_five), (game.away, game.away_five)):
            rows += [{"seed": seed, "person": asdict(club.player(i)), "line": result.lines[i],
                      "ticks": result.ticks} for i in five]
    return rows


def collect(path: Path, first: int, runs: int, workers: int) -> None:
    with path.open("w") as out, ProcessPoolExecutor(workers) as pool:
        for done, rows in enumerate(pool.map(first_round, range(first, first + runs)), start=1):
            out.writelines(json.dumps(r) + "\n" for r in rows)
            print(f"{done}/{runs} first rounds", flush=True)


def trait(person: dict, name: str) -> float:
    if name == "height":
        return (person["physique"]["height_in"] - HEIGHT_IN) / 10
    if name in person["ratings"]:
        return person["ratings"][name] - AVERAGE
    return float(person["position"] == name)


def fit(label: str, rows: list[dict], names: list[str], count: np.ndarray, typical: float,
        taken: np.ndarray | None = None) -> None:
    """Maximum likelihood by Newton's method: logistic when shots `taken` are given, else
    log-linear Poisson in the rate per PER_TICKS."""
    x = np.array([[1.0] + [trait(r["person"], n) for n in names] for r in rows])
    time = np.array([r["ticks"] for r in rows]) / PER_TICKS
    b = np.zeros(x.shape[1])
    if taken is None:
        b[0] = np.log(count.sum() / time.sum())
    for _ in range(50):
        if taken is None:
            mean = variance = time * np.exp(x @ b)
        else:
            chance = 1 / (1 + np.exp(-x @ b))
            mean, variance = taken * chance, taken * chance * (1 - chance)
        information = x.T @ (x * variance[:, None])
        b = b + np.linalg.solve(information, x.T @ (count - mean))
    z = b / np.sqrt(np.diag(np.linalg.inv(information)))
    terms = "  ".join(f"{n} {w:+.2f} (z {s:.1f})"
                      for n, w, s in zip(["base", *names], b, z, strict=True))
    print(f"{label:<11} {terms}  typical {typical:.2f}")


def fit_all(rows: list[dict]) -> None:
    line = {k: np.array([r["line"][k] for r in rows], float) for k in rows[0]["line"]}
    time = np.array([r["ticks"] for r in rows]) / PER_TICKS

    def shots(label: str, names: list[str], made: np.ndarray, taken: np.ndarray) -> None:
        took = taken > 0
        fit(label, [r for r, t in zip(rows, took, strict=True) if t], names, made[took],
            (taken / time)[took].mean(), taken[took])
    shots("three", ["three"], line["tpm"], line["tpa"])
    shots("finishing", ["finishing", "height"], line["fgm"] - line["tpm"],
          line["fga"] - line["tpa"])
    shots("mid", ["mid"], line["ftm"], line["fta"])  # a check: expect.py uses the sim's odds
    for label, names, stat in (
            ("rebounding", ["rebounding", "motor", "height", "guard", "big"], "reb"),
            ("passing", ["passing", "handle", "awareness"], "ast"),
            ("hands", ["hands", "awareness"], "stl")):
        fit(label, rows, names, line[stat], (line[stat] / time).mean())


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__,
                                     formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--collect", type=Path, metavar="GAMES")
    parser.add_argument("--fit", type=Path, metavar="GAMES")
    parser.add_argument("--first", type=int, default=1000, help="the first tournament seed")
    parser.add_argument("--runs", type=int, default=38)
    parser.add_argument("--workers", type=int, default=12)
    args = parser.parse_args()
    if args.collect:
        collect(args.collect, args.first, args.runs, args.workers)
    if args.fit:
        fit_all([json.loads(row) for row in args.fit.open()])


if __name__ == "__main__":
    main()
