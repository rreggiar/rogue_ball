"""Iso lab: half-court trips, home 1 with the ball at the top of five out vs man. Measurement only.

Every rating is 0.5 except the grid's: poor / avg / good = 0.5 + 0.15 z at z -1.65 / 0 / 1.65
for the handler (handle, composure, burst), his man (on-ball D, awareness, hands, burst) or
the other four defenders (on-ball D, awareness, contest, burst). The home computer runs the
offense with no play calls but the one under test (CallPlay at the start); the away
computer holds one drill defense: normal (drop, normal help), stay, load, or double (the
handler doubled). A trip ends when the possession changes or after 24 s. Same seeds per arm.
SIZEUP=0 in the environment turns off the face-up move (sim/driving.py `faced_up`), for A/B.

    uv run scripts/iso_lab.py REPS WORKERS "none,wing iso" handler|ballD|help|handler_good_help normal,double
"""
import os
import random
import sys
from collections import defaultdict
from dataclasses import dataclass, field, replace
from multiprocessing import Pool

from rogue_ball.drills import DrillCoach, DrillDefense, _at_spots
from rogue_ball.sim.autopilot import Computer, OffensiveCoach
from rogue_ball.sim.commands import CallPlay, SetDouble
from rogue_ball.sim.events import (
    BallStripped,
    BeatenOnBall,
    FreeThrow,
    Helped,
    PassStolen,
    PickedUp,
    ShotMade,
    ShotTaken,
)
from rogue_ball.sim.plays import load_playbook
from rogue_ball.sim.setup import five_out_vs_man
from rogue_ball.sim.state import Help, Team
from rogue_ball.sim.step import step

HOME, AWAY = Team.HOME, Team.AWAY
PLAYBOOK = load_playbook()
LEVEL = {"poor": -1.65, "avg": 0.0, "good": 1.65}
TRIP_TICKS = 24 * 20


@dataclass
class NoStyle:
    team: Team
    reads: list = field(default_factory=list)

    def call(self, state, rng):
        return []


def rated(p, z, names, burst=False):
    r = min(1.0, max(0.0, 0.5 + 0.15 * z))
    p = replace(p, profile=replace(p.profile, **{n: r for n in names}))
    if burst:
        p = replace(p, acceleration=p.acceleration * (1 + 0.08 * z),
                    max_speed=p.max_speed * (1 + 0.04 * z))
    return p


def scene(handler, ballD, helpers):
    s = _at_spots(five_out_vs_man())
    out = []
    for p in s.players:
        if p.id == "home-1":
            p = rated(p, LEVEL[handler], ("handle", "composure"), burst=True)
        elif p.id == "away-1":
            p = rated(p, LEVEL[ballD], ("on_ball_d", "awareness", "hands"), burst=True)
        elif p.team is AWAY:
            p = rated(p, LEVEL[helpers], ("on_ball_d", "awareness", "contest"), burst=True)
        out.append(p)
    return replace(s, players=tuple(out))


if os.environ.get("SIZEUP") == "0":
    import rogue_ball.sim.driving as _drv
    _drv.faced_up = lambda state, holder: False


def trip(job):
    handler, ballD, helpers, play, defense, seed = job
    rng = random.Random(seed)
    state = scene(handler, ballD, helpers)
    dd = {"normal": DrillDefense("drop"), "stay": DrillDefense("stay", help=Help.STAY_HOME),
          "load": DrillDefense("load", help=Help.LOAD), "double": DrillDefense("drop")}[defense]
    off = Computer(HOME, offense=OffensiveCoach(HOME, play_rate=0.0), style=NoStyle(HOME),
                   defense=DrillCoach(HOME, DrillDefense("drop")))
    dfn = Computer(AWAY, defense=DrillCoach(AWAY, dd), style=NoStyle(AWAY))
    cmds = []
    if play != "none":
        cmds.append(CallPlay(HOME, PLAYBOOK[play]))
    if defense == "double":
        state = replace(state, calls=state.calls.set_double(AWAY, 1))
    poss = state.possession
    c = defaultdict(float)
    for _ in range(TRIP_TICKS):
        cmds = cmds + off.commands(state, rng) + dfn.commands(state, rng)
        if defense == "double":
            cmds = [x for x in cmds if not isinstance(x, SetDouble)]
        r = step(state, cmds, rng)
        cmds = []
        for e in r.events:
            if isinstance(e, ShotTaken):
                c["xp"] += e.expected
                c["shots"] += 1
                c["shooter1"] += e.shooter == "home-1"
            elif isinstance(e, ShotMade):
                c["pts"] += e.points
            elif isinstance(e, FreeThrow) and e.made:
                c["pts"] += 1
            elif isinstance(e, BeatenOnBall):
                c["beaten"] += 1
            elif isinstance(e, BallStripped):
                c["strip"] += 1
            elif isinstance(e, PassStolen):
                c["stolen"] += 1
            elif isinstance(e, PickedUp):
                c["pickup"] += 1
            elif e.kind == "DriveStarted" and "first_drive" not in c:
                c["first_drive"] = state.tick / 20
                c["drove"] = 1
            elif e.kind == "PlayBroken":
                c["broken"] += 1
            elif isinstance(e, Helped):
                c["helped"] += 1
        state = r.state
        if state.possession != poss:
            break
    c["n"] = 1
    return (handler, ballD, helpers, play, defense), c


if __name__ == "__main__":
    reps = int(sys.argv[1])
    workers = int(sys.argv[2])
    plays = sys.argv[3].split(",")
    grid = sys.argv[4] if len(sys.argv) > 4 else "handler"
    defenses = sys.argv[5].split(",") if len(sys.argv) > 5 else ["normal"]
    jobs = []
    lv = list(LEVEL)
    for play in plays:
        for defense in defenses:
            for a in lv:
                cfg = {"handler": (a, "avg", "avg"), "ballD": ("avg", a, "avg"),
                       "help": ("avg", "avg", a), "handler_good_help": ("good", "avg", a)}[grid]
                jobs += [(*cfg, play, defense, s) for s in range(reps)]
    tot = defaultdict(lambda: defaultdict(float))
    sq = defaultdict(float)
    with Pool(workers) as pool:
        for key, c in pool.imap_unordered(trip, jobs, chunksize=20):
            for k, v in c.items():
                tot[key][k] += v
            sq[key] += c["pts"] ** 2
    for key in sorted(tot, key=lambda k: (k[3], k[4], lv.index(k[0]), lv.index(k[1]), lv.index(k[2]))):
        t = tot[key]
        n = t["n"]
        se = ((sq[key] / n - (t["pts"] / n) ** 2) / n) ** 0.5
        print(f"{key[3]:>22} {key[4]:>7} h={key[0]:<4} d={key[1]:<4} help={key[2]:<4}  n={int(n)}"
              f"  pts {t['pts']/n:.3f}±{se:.3f}  xP {t['xp']/n:.3f}  shots {t['shots']/n:.2f}"
              f"  beat {t['beaten']/n:.2f} help {t['helped']/n:.2f} pick {t['pickup']/n:.2f}"
              f" strip {t['strip']/n:.3f} stol {t['stolen']/n:.3f}"
              f" drive@{t['first_drive']/max(t['drove'],1):.1f}s brk {t['broken']/n:.2f}")
