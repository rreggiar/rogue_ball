"""Physicality of computer games: N WORKERS. Per live-ball player-tick (ball held, in flight
or loose; not dead/out/free throws):
- speed bands (ft/s): <6, 6-11.6, 11.6-16, 16+ (Ibanez et al. 2023 bands)
- jerk: |dv|/dt over 1.5x his acceleration rating, split by cause: held/frozen (held_until
  set at either tick), else 'other'
- freeze: defender ticks with held_until > tick; by screen (screened_by grew) or beat
- touch: opponent pairs within their radii + 0.3 ft; teammate pairs overlapping (< radii)
- drive contact: handler moving > 8 ft/s toward the rim, defender goal side within 4 ft:
  share of those ticks with bodies touching
Events per game: ScreenSet, Screened, BeatenOnBall, Crossed, contact fouls."""
import math
import sys
from collections import Counter
from multiprocessing import Pool

from rogue_ball import pairs
from rogue_ball.sim.state import BallHeld, BallInFlight, BallLoose

DT = 0.05

def game(seed):
    g = pairs._Game(pairs._opening(seed, None), 10_000 + seed)
    c = Counter(); ev = Counter(); buf = []
    base = g._count
    def counting(e):
        buf.append(e); base(e)
    g._count = counting
    prev = None
    while g.state.tick < pairs.GAME_TICKS:
        buf.clear(); g.tick(); s = g.state
        for e in buf:
            ev[e.kind] += 1
        live = isinstance(s.ball, (BallHeld, BallInFlight, BallLoose))
        if not live or prev is None:
            prev = s; continue
        pp = {p.id: p for p in prev.players}
        for p in s.players:
            q = pp[p.id]
            v = p.position.distance_to(q.position) / DT
            if v > 40: continue  # a reset (inbound placement)
            c["pt"] += 1
            c["band<6" if v < 6 else "band6-11.6" if v < 11.6 else "band11.6-16" if v < 16 else "band16+"] += 1
            dv = math.hypot(p.velocity.x - q.velocity.x, p.velocity.y - q.velocity.y) / DT
            if dv > 1.5 * p.acceleration:
                cause = "held" if (p.held_until > s.tick or q.held_until > prev.tick or p.held_until != q.held_until) else "other"
                c["jerk_" + cause] += 1
            if p.team is not s.offense:
                c["dt"] += 1
                if p.held_until > s.tick:
                    c["frozen"] += 1
                    c["frozen_screen" if len(p.screened_by) > len(q.screened_by) or p.screened_by and q.held_until > prev.tick and p.screened_by == q.screened_by and ev else "frozen_any"] += 0
        ps = s.players
        for i in range(len(ps)):
            for j in range(i + 1, len(ps)):
                a, b = ps[i], ps[j]
                d = a.position.distance_to(b.position); r = a.body.radius + b.body.radius
                if a.team is b.team:
                    if d < r: c["mate_overlap"] += 1
                elif d < r + 0.3:
                    c["touch"] += 1
        if isinstance(s.ball, BallHeld):
            h = s.player(s.ball.holder); rim = s.basket
            hv = h.velocity
            to_rim = (rim.x - h.position.x, rim.y - h.position.y); n = math.hypot(*to_rim) or 1
            if (hv.x * to_rim[0] + hv.y * to_rim[1]) / n > 8:
                for d in s.team(h.team.opponent):
                    if d.position.distance_to(h.position) < 4 and d.position.distance_to(rim) < h.position.distance_to(rim):
                        c["drive_guarded"] += 1
                        if d.position.distance_to(h.position) < d.body.radius + h.body.radius + 0.3:
                            c["drive_touch"] += 1
                        break
        prev = s
    return c, ev

if __name__ == "__main__":
    n, w = int(sys.argv[1]), int(sys.argv[2])
    C, E = Counter(), Counter()
    with Pool(w) as pool:
        for c, e in pool.imap_unordered(game, range(n)):
            C.update(c); E.update(e)
    pt, dt = C["pt"], C["dt"]
    secs = pt / 10 * DT  # live seconds (10 players)
    print(f"games {n}  live minutes per game {secs / 60 / n:.1f}")
    print("speed bands:", "  ".join(f"{k[4:]} {C[k] / pt:.3f}" for k in ("band<6", "band6-11.6", "band11.6-16", "band16+")))
    print(f"jerks per player-minute: held/frozen {C['jerk_held'] / (pt * DT / 60):.2f}  other {C['jerk_other'] / (pt * DT / 60):.2f}")
    print(f"defender ticks frozen (screen hold or beat): {C['frozen'] / dt:.3f}")
    print(f"opponent pairs touching per live second {C['touch'] / secs:.2f}   teammates overlapping per live second {C['mate_overlap'] / secs:.2f}")
    print(f"drive ticks guarded {C['drive_guarded']}  with bodies touching {C['drive_touch'] / max(1, C['drive_guarded']):.3f}")
    per = lambda k: E[k] / n
    print("per game:", "  ".join(f"{k} {per(k):.1f}" for k in ("ScreenSet", "Screened", "BeatenOnBall", "Crossed", "ShotTaken", "Fouled", "FoulCalled", "Bumped", "BoxedOut", "Sealed")))
    print("other contact-ish kinds:", {k: round(v / n, 1) for k, v in E.items() if any(w in k for w in ("Foul", "Bump", "Charge", "Block", "Hold", "Shove", "Contact"))})
