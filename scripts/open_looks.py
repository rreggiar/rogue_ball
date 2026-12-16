"""How open the computer's shots are, under each defensive call held for a whole game.

Computer vs computer on sampled rosters. Both teams defend with the same pinned call; the
defensive coaches make no changes. For every shot it records how far the nearest defender is
at release, and the context that might explain an open shot: transition, help earlier in the
trip, a quick catch-and-shoot, and how far the shooter's own defender was when the pass to
him started.

    uv run python scripts/open_looks.py --games 24 --minutes 12
"""

import argparse
import random
import statistics
from collections import defaultdict
from concurrent.futures import ProcessPoolExecutor
from dataclasses import dataclass

from rogue_ball.sim.autopilot import Computer, DefensiveCoach
from rogue_ball.sim.commands import SetDefense, SetHelp, SetPressure
from rogue_ball.sim.events import (
    DriveStarted,
    Helped,
    PassCaught,
    PassStarted,
    PossessionStarted,
    ShotTaken,
)
from rogue_ball.sim.possession import settled
from rogue_ball.sim.setup import five_out_vs_man, with_sampled_profiles
from rogue_ball.sim.state import Help, Pressure, Scheme, Team
from rogue_ball.sim.step import TICK_HZ, step

CONFIGS = {
    "man": (Scheme.MAN, Pressure.NORMAL, Help.NORMAL),
    "man pack": (Scheme.MAN, Pressure.PACK, Help.NORMAL),
    "man press": (Scheme.MAN, Pressure.PRESS, Help.NORMAL),
    "man stay home": (Scheme.MAN, Pressure.NORMAL, Help.STAY_HOME),
    "man load": (Scheme.MAN, Pressure.NORMAL, Help.LOAD),
    "zone": (Scheme.ZONE_2_3, Pressure.NORMAL, Help.NORMAL),
}
OPEN = 6.0  # feet to the nearest defender: a wide-open shot (NBA tracking's band)
QUICK = 1.0  # seconds from catch to release: catch-and-shoot


class Pinned(DefensiveCoach):
    """Never changes the defense."""

    def call(self, state, rng):
        return []


@dataclass
class Shot:
    nearest: float
    zone: str
    settled: bool
    helped: bool
    hold: float | None  # seconds from his catch, if he caught a pass this trip
    defender_at_pass: float | None  # his defender's distance from him as the pass started
    points: int
    p: float
    made: bool


def nearest(state, shooter_id):
    shooter = state.player(shooter_id)
    return min(d.position.distance_to(shooter.position) for d in state.team(shooter.team.opponent))


def run_game(job):
    name, seed, ticks = job
    scheme, pressure, help_call = CONFIGS[name]
    rng = random.Random(seed)
    state = with_sampled_profiles(five_out_vs_man(), random.Random(1000 + seed))
    computers = [Computer(t, defense=Pinned(t)) for t in Team]
    first = [c for t in Team for c in (SetDefense(t, scheme), SetPressure(t, pressure),
                                       SetHelp(t, help_call))]
    shots, lengths, counts = [], [], defaultdict(int)
    trip_start, helped, caught, pass_gap = 0, False, {}, {}
    for tick in range(ticks):
        cmds = (first if tick == 0 else []) + \
            [c for comp in computers for c in comp.commands(state, rng)]
        before = state
        result = step(state, cmds, rng)
        state = result.state
        for e in result.events:
            if isinstance(e, PossessionStarted):
                lengths.append((e.tick - trip_start) / TICK_HZ)
                trip_start, helped, caught, pass_gap = e.tick, False, {}, {}
            elif isinstance(e, Helped):
                helped = True
                counts["helps"] += 1
            elif isinstance(e, DriveStarted):
                counts["drives"] += 1
            elif isinstance(e, PassStarted):
                men = [d for d in before.team(before.player(e.receiver).team.opponent)
                       if d.assignment == e.receiver]
                pass_gap[e.receiver] = (men[0].position.distance_to(
                    before.player(e.receiver).position) if men else None)
            elif isinstance(e, PassCaught):
                caught[e.receiver] = e.tick
            elif isinstance(e, ShotTaken):
                hold = (e.tick - caught[e.shooter]) / TICK_HZ if e.shooter in caught else None
                shots.append(Shot(nearest(before, e.shooter), e.zone, settled(before), helped,
                                  hold, pass_gap.get(e.shooter), 3 if e.zone in ("corner3", "three")
                                  else 2, e.probability, e.made))
    return name, shots, lengths, counts


def share(xs, pred):
    return sum(1 for x in xs if pred(x)) / len(xs) if xs else float("nan")


def report(name, shots, lengths, counts):
    half = [s for s in shots if s.settled]
    opened = [s for s in half if s.nearest >= OPEN]
    threes = [s for s in half if s.points == 3]
    cs = [s for s in half if s.hold is not None and s.hold <= QUICK]
    print(f"\n== {name}: {len(shots)} shots, {len(lengths)} trips, "
          f"{statistics.mean(lengths):.1f} s/trip, "
          f"xP/shot {statistics.mean(s.p * s.points for s in shots):.3f}, "
          f"points/trip {sum(s.points for s in shots if s.made) / len(lengths):.3f}, "
          f"drives/trip {counts['drives'] / len(lengths):.2f}, "
          f"helps/trip {counts['helps'] / len(lengths):.3f}")
    print(f"  transition share of shots {1 - len(half) / len(shots):.2f}")
    print(f"  half court: nearest defender median {statistics.median(s.nearest for s in half):.1f} ft"
          f"; wide open (>= {OPEN:.0f} ft) {len(opened) / len(half):.2f}"
          f"; threes {len(threes) / len(half):.2f}, of them wide open "
          f"{share(threes, lambda s: s.nearest >= OPEN):.2f}"
          f"; catch-and-shoot {len(cs) / len(half):.2f}")
    bands = [(0, 2), (2, 4), (4, 6), (6, 99)]
    print("  nearest bands (0-2/2-4/4-6/6+): " + " ".join(
        f"{share(half, lambda s, a=a, b=b: a <= s.nearest < b):.2f}" for a, b in bands))
    by_zone = defaultdict(list)
    for s in half:
        by_zone[s.zone].append(s)
    print("  by zone (share, median ft, wide open, FG%): " + "; ".join(
        f"{z} {len(v) / len(half):.2f} {statistics.median(s.nearest for s in v):.1f} "
        f"{share(v, lambda s: s.nearest >= OPEN):.2f} {share(v, lambda s: s.made):.2f}"
        for z, v in sorted(by_zone.items())))
    print(f"  half-court eFG {sum(s.points for s in half if s.made) / 2 / len(half):.3f}")
    if opened:
        print(f"  wide-open half-court shots: after help {share(opened, lambda s: s.helped):.2f}"
              f", catch-and-shoot {share(opened, lambda s: s.hold is not None and s.hold <= QUICK):.2f}"
              f", defender at pass start median "
              f"{statistics.median([s.defender_at_pass for s in opened if s.defender_at_pass is not None] or [0]):.1f} ft")


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--games", type=int, default=24)
    parser.add_argument("--minutes", type=float, default=12)
    parser.add_argument("--configs", nargs="*", default=list(CONFIGS))
    args = parser.parse_args()
    ticks = int(args.minutes * 60 * TICK_HZ)
    jobs = [(name, seed, ticks) for name in args.configs for seed in range(args.games)]
    pooled = defaultdict(lambda: ([], [], defaultdict(int)))
    with ProcessPoolExecutor() as pool:
        for name, shots, lengths, counts in pool.map(run_game, jobs):
            pooled[name][0].extend(shots)
            pooled[name][1].extend(lengths)
            for k, v in counts.items():
                pooled[name][2][k] += v
    for name in args.configs:
        report(name, *pooled[name])


if __name__ == "__main__":
    main()
