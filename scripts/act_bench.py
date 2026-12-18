"""Act bench: how one rating on one player moves one defensive act (rogue_ball.bench).

For each act and each trait listed below, runs `--reps` seeded reps at each level (low /
avg / high; the same seeds at every level) and prints one table per act: level -> each
metric as mean±se, with n.

    uv run python scripts/act_bench.py --reps 2000
    uv run python scripts/act_bench.py --acts closeout --off 12 20
"""

import argparse
import math
from concurrent.futures import ProcessPoolExecutor
from dataclasses import dataclass

from rogue_ball.bench import (
    LEVELS,
    SEPARATION_AT,
    Dose,
    closeout_rep,
    drive_rep,
    screen_rep,
    share,
    stat,
)

DRIVE_TRAITS = [("defender", t) for t in ("on_ball_d", "speed", "acceleration", "wingspan",
                                           "awareness", "discipline", "hands", "motor")] \
    + [("handler", "handle")]
SCREEN_TRAITS = [("guard", t) for t in ("awareness", "on_ball_d", "speed", "acceleration",
                                         "weight")] \
    + [("screener", "screening"), ("screener", "weight")] \
    + [("handler", "handle"), ("handler", "awareness")]
CLOSEOUT_TRAITS = [("closer", t) for t in ("awareness", "on_ball_d", "discipline", "motor",
                                            "speed", "acceleration", "wingspan")]
CHUNK = 250  # reps per worker task


@dataclass(frozen=True)
class Job:
    act: str
    dose: Dose
    seeds: range
    attack: str = "shoot"
    off: float = 12.0


def run(job: Job) -> list:
    if job.act == "containment":
        return [drive_rep(job.dose, s) for s in job.seeds]
    if job.act == "screen":
        return [screen_rep(job.dose, s, job.attack == "drive") for s in job.seeds]
    return [closeout_rep(job.dose, s, job.attack, job.off) for s in job.seeds]


def drive_row(reps) -> dict:
    out = [r.outcome for r in reps]
    paced = [r.contained_gain / r.contained_s for r in reps if r.contained_s >= 0.5]
    return {"beaten": share(out, "beaten"), "pickup": share(out, "pickup"),
            "strip": share(out, "strip"), "rim": share(out, "rim"),
            "other": stat([1.0 if o.startswith("other") else 0.0 for o in out]),
            "end ft": stat(r.end_to_rim for r in reps),
            "pace ft/s": stat(paced), "secs": stat(r.seconds for r in reps)}


def screen_row(reps) -> dict:
    used = [r for r in reps if r.used]
    row = {"used": stat(1.0 if r.used else 0.0 for r in reps),
           "caught": stat(1.0 if r.caught else 0.0 for r in reps),
           "hold tk": stat(r.hold_ticks for r in reps if r.caught)}
    for i, s in enumerate(SEPARATION_AT):
        row[f"sep {s}s"] = stat(r.separation[i] for r in used)
    row["back <3s"] = stat(0.0 if math.isnan(r.back_s) else 1.0 for r in used)
    row["back s"] = stat(r.back_s for r in used)
    return row


def shoot_row(reps) -> dict:
    shots = [r for r in reps if r.outcome == "shot"]
    return {"shot": share([r.outcome for r in reps], "shot"),
            "gap ft": stat(r.gap for r in shots), "contest ft": stat(r.contest for r in shots),
            "ready": stat(r.ready for r in shots), "nearest ft": stat(r.nearest for r in shots),
            "p(make)": stat(r.make for r in shots)}


def drive_closeout_row(reps) -> dict:
    out = [r.outcome for r in reps if r.outcome not in ("stolen", "none")]
    return {"blow-by": share(out, "beaten", "past"), "beaten": share(out, "beaten"),
            "past": share(out, "past"), "contained": share(out, "contained"),
            "pickup": share(out, "pickup"), "strip": share(out, "strip"),
            "other": stat([1.0 if o.startswith("other") else 0.0 for o in out])}


def table(title: str, rows: dict[tuple[str, str, str], dict]) -> None:
    print(f"\n== {title} ==")
    metrics = list(next(iter(rows.values())))
    width = max(13, *(len(m) + 2 for m in metrics))
    print(f"{'role.trait':<24}{'level':<6}{'n':>6}  " + "".join(f"{m:>{width}}" for m in metrics))
    for (role, trait, level), row in rows.items():
        n = max(s.n for s in row.values())
        print(f"{role + '.' + trait:<24}{level:<6}{n:>6}  "
              + "".join(f"{row[m]!s:>{width}}" for m in metrics))


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--reps", type=int, default=2000, help="reps per trait and level")
    parser.add_argument("--workers", type=int, default=16)
    parser.add_argument("--acts", nargs="+", default=["containment", "screen", "closeout"],
                        choices=["containment", "screen", "closeout"])
    parser.add_argument("--off", type=float, nargs="+", default=[12.0],
                        help="closeout: feet the closer starts off his man (one table each)")
    parser.add_argument("--seed", type=int, default=0, help="first rep's seed")
    args = parser.parse_args()

    plans: list[tuple[str, str, float, list]] = []  # (title, act, off, traits)
    if "containment" in args.acts:
        plans.append(("containment: drive from the top, 1 on 1", "containment", 0.0,
                      DRIVE_TRAITS))
    if "screen" in args.acts:
        for attack in ("stop", "drive"):
            title = f"screen navigation: high pick and roll vs drop, handler {attack}s off it"
            plans.append((title, f"screen-{attack}", 0.0, SCREEN_TRAITS))
    for off in args.off if "closeout" in args.acts else []:
        for attack in ("shoot", "drive"):
            plans.append((f"closeout from {off:g} ft: shooter {attack}s on the catch",
                          f"closeout-{attack}", off, CLOSEOUT_TRAITS))

    seeds = range(args.seed, args.seed + args.reps)
    chunks = [seeds[i:i + CHUNK] for i in range(0, len(seeds), CHUNK)]
    jobs = {}
    for title, act, off, traits in plans:
        for role, trait in traits:
            for level in LEVELS:
                base, _, attack = act.partition("-")
                for chunk in chunks:
                    jobs.setdefault((title, role, trait, level), []).append(
                        Job(base, Dose(role, trait, level), chunk, attack or "shoot", off))
    flat = [(key, job) for key, js in jobs.items() for job in js]
    with ProcessPoolExecutor(args.workers) as pool:
        results = list(pool.map(run, [job for _, job in flat], chunksize=1))
    reps: dict[tuple, list] = {}
    for (key, _), result in zip(flat, results, strict=True):
        reps.setdefault(key, []).extend(result)

    summarize = {"containment": drive_row, "screen-stop": screen_row, "screen-drive": screen_row,
                 "closeout-shoot": shoot_row, "closeout-drive": drive_closeout_row}
    for title, act, _, traits in plans:
        rows = {(role, trait, level): summarize[act](reps[(title, role, trait, level)])
                for role, trait in traits for level in LEVELS}
        table(title, rows)


if __name__ == "__main__":
    main()
