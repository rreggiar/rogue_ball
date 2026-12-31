"""Round 2: N WORKERS. (a) separate(): feet moved per correction and corrections per player-minute;
(b) mean live speed (NBA ~4.3 mph = 6.3 ft/s average incl. stands); (c) per ScreenSet: did the
screener's own defender-target (the screened man) ever come within screener radius + his + 0.5 ft
in the next 2 s; and was the man then held (screened_by)."""
import math
import sys
from collections import Counter
from multiprocessing import Pool

import rogue_ball.sim.step as stepmod
from rogue_ball import pairs
from rogue_ball.sim.screens import guarding
from rogue_ball.sim.state import BallHeld, BallInFlight, BallLoose

DT = 0.05
C = Counter()
_orig = stepmod.separate
def wrapped(state):
    out = _orig(state)
    before = {p.id: p.position for p in state.players}
    for p in out.players:
        d = p.position.distance_to(before[p.id])
        if d > 1e-6:
            C["sep_n"] += 1; C["sep_ft"] += d
            if d > 0.5: C["sep_big"] += 1
    return out
stepmod.separate = wrapped

def game(seed):
    C.clear()
    g = pairs._Game(pairs._opening(seed, None), 10_000 + seed)
    buf = []; base = g._count
    g._count = lambda e: (buf.append(e), base(e))
    watch = []  # (screener id, defender id, until tick, touched, held)
    prev = None
    while g.state.tick < pairs.GAME_TICKS:
        buf.clear(); g.tick(); s = g.state
        for e in buf:
            if e.kind == "ScreenSet":
                scr = s.player(e.screener) if hasattr(e, "screener") else None
                if scr is None: continue
                user = e.screened_for
                d = guarding(s, s.player(user)) if user is not None else None
                if d is None: C["scr_nodef"] += 1; continue
                watch.append([scr.id, d.id, s.tick + 40, False, False])
        for w in watch:
            a, b = s.player(w[0]), s.player(w[1])
            if a.position.distance_to(b.position) < a.body.radius + b.body.radius + 0.5: w[3] = True
            if a.id in b.screened_by: w[4] = True
        for w in [w for w in watch if w[2] <= s.tick]:
            C["scr"] += 1; C["scr_touch"] += w[3]; C["scr_held"] += w[4]; watch.remove(w)
        if isinstance(s.ball, (BallHeld, BallInFlight, BallLoose)) and prev is not None:
            pp = {p.id: p for p in prev.players}
            for p in s.players:
                v = p.position.distance_to(pp[p.id].position) / DT
                if v < 40: C["pt"] += 1; C["v"] += v
        prev = s
    return Counter(C)

if __name__ == "__main__":
    n, w = int(sys.argv[1]), int(sys.argv[2])
    T = Counter()
    with Pool(w) as pool:
        for c in pool.imap_unordered(game, range(n)): T.update(c)
    pm = T["pt"] * DT / 60
    print(f"mean live speed {T['v'] / T['pt']:.2f} ft/s ({T['v'] / T['pt'] * 0.6818:.2f} mph)")
    print(f"separate corrections per player-minute {T['sep_n'] / pm:.1f}, mean {T['sep_ft'] / max(1, T['sep_n']):.2f} ft, >0.5 ft {T['sep_big'] / pm:.2f}/player-min")
    print(f"screens set {T['scr']} (no defender {T['scr_nodef']}): defender touched screener {T['scr_touch'] / max(1, T['scr']):.3f}, held {T['scr_held'] / max(1, T['scr']):.3f}")
