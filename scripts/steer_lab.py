"""Steering lab: can a steered handler game the on-ball duel? Measurement only.

Computer vs computer games (pairs.roster, pairs._Game), except that each half-court home
possession hands its ball-handler to a scripted steering `policy` for a window: it starts
once he holds a live dribble in the frontcourt, out of transition, START_OUT feet or more
from the rim with a defender within GUARDED; it ends when he is beaten (he then steers
straight at the rim), gets within FINISH of the rim, loses or stops his dribble, or after
WINDOW seconds. Inside the window the home computer's commands for the handler, and its
play calls, are dropped; after it the computer finishes the trip.

Every policy plays the same roster and sim seeds, so arms differ only by the steering.
Per window it records beats, pickups, strips, whether he got within FINISH, the seconds
he was contained, and the trip's points and xP; summaries split by the handler's handle.

    uv run scripts/steer_lab.py out.pkl --games 64
"""

import argparse
import logging
import math
import pickle
import time
from concurrent.futures import ProcessPoolExecutor
from dataclasses import dataclass, field

from rogue_ball.pairs import GAME_TICKS, _Game, roster
from rogue_ball.sim.commands import CallPlay, Command, Steer
from rogue_ball.sim.events import (
    BeatenOnBall,
    Crossed,
    FreeThrow,
    KnockedLoose,
    PickedUp,
    PossessionStarted,
    ShotMade,
    ShotTaken,
)
from rogue_ball.sim.onball import ball_defender
from rogue_ball.sim.possession import in_frontcourt
from rogue_ball.sim.state import BallHeld, Team
from rogue_ball.sim.step import step

log = logging.getLogger("steer_lab")

HZ = 20
START_OUT = 20.0  # feet from the rim: the window opens this far out or farther
GUARDED = 6.0  # feet: a defender this close
FINISH = 8.0  # feet from the rim: the window closes here (the computer finishes)
WINDOW = 3.0  # seconds


def _turn(ux: float, uy: float, degrees: float) -> tuple[float, float]:
    a = math.radians(degrees)
    return ux * math.cos(a) - uy * math.sin(a), ux * math.sin(a) + uy * math.cos(a)


def _phase(t: float, period: float) -> int:
    return int(t / period) % 2


# A policy maps (unit vector at the rim, seconds into the window) to a steering direction.
POLICIES = {
    "auto": None,  # the computer keeps the ball: the baseline
    "straight": lambda u, t: u,
    "zigzag_0.3": lambda u, t: _turn(*u, 60 if _phase(t, 0.3) else -60),
    "zigzag_0.6": lambda u, t: _turn(*u, 60 if _phase(t, 0.6) else -60),
    "cross_0.4": lambda u, t: _turn(*u, 100 if _phase(t, 0.4) else -100),
    "wiggle_0.1": lambda u, t: _turn(*u, 45 if _phase(t, 0.1) else -45),  # user, steering_2.jsonl
    "wiggle_0.2": lambda u, t: _turn(*u, 45 if _phase(t, 0.2) else -45),
    "in_out": lambda u, t: u if (t % 0.75) < 0.5 else (-u[0], -u[1]),
    "hesi": lambda u, t: u if (t % 0.85) < 0.6 else (0.0, 0.0),
    "slide": lambda u, t: _turn(*u, 90) if t < 1.0 else u,
    "cross_once": lambda u, t: _turn(*u, 70) if 0.6 <= t < 1.0 else u,
}


@dataclass
class Window:
    policy: str
    handler: str
    handle: float
    start: int
    end: int = 0
    beats: int = 0
    moves: int = 0
    pickup: bool = False
    strip: bool = False
    finished: bool = False
    contained: int = 0
    reason: str = ""
    points: int = 0
    xp: float = 0.0


@dataclass
class Lab:
    policy: str
    game: _Game
    windows: list[Window] = field(default_factory=list)
    open: Window | None = None
    beaten: bool = False
    done: set[int] = field(default_factory=set)  # possessions already windowed
    trip: Window | None = None  # the window whose trip is still running

    def tick(self) -> None:
        g = self.game
        s = g.state
        self._open(s)
        commands = [c for k in g.computers for c in k.commands(s, g.rng)]
        if self.open is not None:
            h = self.open.handler
            commands = [c for c in commands if not _for(c, h) and not _home_play(c)]
            commands.append(self._steer(s))
        result = step(s, commands, g.rng)
        for e in result.events:
            self._count(e)
        g.state = result.state
        self._close(g.state)

    def _open(self, s) -> None:
        if self.open is not None or s.possession in self.done or s.offense is not Team.HOME:
            return
        ball = s.ball
        if not isinstance(ball, BallHeld) or ball.picked_up or ball.shot_at is not None \
                or s.transition:
            return
        h = s.player(ball.holder)
        if not in_frontcourt(s, h) or h.position.distance_to(s.basket) < START_OUT:
            return
        if min(d.position.distance_to(h.position) for d in s.team(Team.AWAY)) > GUARDED:
            return
        self.done.add(s.possession)
        self.trip = Window(self.policy, h.id, h.profile.handle, s.tick)
        self.open = None if self.policy == "auto" else self.trip  # auto: watched, not steered
        self.beaten = False
        self.windows.append(self.trip)

    def _steer(self, s) -> Command:
        h = s.player(self.open.handler)
        d = h.position.distance_to(s.basket)
        u = ((s.basket.x - h.position.x) / d, (s.basket.y - h.position.y) / d)
        t = (s.tick - self.open.start) / HZ
        dx, dy = u if self.beaten else POLICIES[self.policy](u, t)
        return Steer(h.id, dx, dy)

    def _count(self, e) -> None:
        w = self.trip
        if w is None:
            return
        live = w.end == 0  # inside the window
        if isinstance(e, PossessionStarted):
            if w.end == 0:
                w.end, w.reason = e.tick, w.reason or "trip over"
            self.trip, self.open = None, None
            return
        if live and isinstance(e, Crossed) and e.holder == w.handler:
            w.moves += 1
        elif live and isinstance(e, BeatenOnBall) and e.holder == w.handler:
            w.beats += 1
            self.beaten = True
        elif live and isinstance(e, PickedUp) and e.holder == w.handler:
            w.pickup = True
        elif live and isinstance(e, KnockedLoose) and e.holder == w.handler:
            w.strip = True
        elif isinstance(e, ShotTaken):
            w.xp += e.expected
        elif isinstance(e, ShotMade):
            w.points += e.points
        elif isinstance(e, FreeThrow) and e.made:
            w.points += 1

    def _close(self, s) -> None:
        w = self.trip
        if w is None or w.end:
            return
        ball = s.ball
        live = isinstance(ball, BallHeld) and ball.holder == w.handler and not ball.picked_up \
            and ball.shot_at is None
        if live and ball_defender(s) is not None:  # a man on the ball in front of him
            w.contained += 1
        reason = ""
        if not live:
            reason = "lost the dribble"
        elif s.player(w.handler).position.distance_to(s.basket) <= FINISH:
            w.finished, reason = True, "finish"
        elif s.tick - w.start >= WINDOW * HZ:
            reason = "time"
        if reason:
            w.end, w.reason = s.tick, reason
            self.open = None


def _for(c: Command, player: str) -> bool:
    return any(getattr(c, f, None) == player for f in ("player", "shooter", "passer"))


def _home_play(c: Command) -> bool:
    return isinstance(c, CallPlay) and c.team is Team.HOME


def play(job: tuple[str, int]) -> list[Window]:
    policy, seed = job
    lab = Lab(policy, _Game(roster(seed), 10_000 + seed))
    for _ in range(GAME_TICKS):
        lab.tick()
    return lab.windows


def summary(windows: list[Window]) -> dict:
    n = len(windows)
    secs = sum((w.end - w.start) / HZ for w in windows if w.end) or 1.0
    return {
        "n": n,
        "moves/10s": 10 * sum(w.moves for w in windows) / secs,
        "beat%": 100 * sum(w.beats > 0 for w in windows) / n,
        "beats/10s": 10 * sum(w.beats for w in windows) / secs,
        "finish%": 100 * sum(w.finished for w in windows) / n,
        "pickup%": 100 * sum(w.pickup for w in windows) / n,
        "strip%": 100 * sum(w.strip for w in windows) / n,
        "contained_s": sum(w.contained for w in windows) / HZ / n,
        "pts/trip": sum(w.points for w in windows) / n,
        "xp/trip": sum(w.xp for w in windows) / n,
    }


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("out")
    ap.add_argument("--games", type=int, default=64)
    ap.add_argument("--policies", nargs="*", default=list(POLICIES))
    args = ap.parse_args()
    logging.basicConfig(level=logging.INFO, format="%(message)s")
    jobs = [(p, s) for p in args.policies for s in range(args.games)]
    t0 = time.time()
    with ProcessPoolExecutor() as pool:
        results = list(pool.map(play, jobs))
    by_policy: dict[str, list[Window]] = {p: [] for p in args.policies}
    for (p, _), ws in zip(jobs, results):
        by_policy[p].extend(ws)
    with open(args.out, "wb") as f:
        pickle.dump(by_policy, f)
    log.info("%d games in %.0f s", len(jobs), time.time() - t0)
    cols = ["n", "moves/10s", "beat%", "beats/10s", "finish%", "pickup%", "strip%", "contained_s",
            "pts/trip", "xp/trip"]
    log.info("%-11s %s", "policy", " ".join(f"{c:>11}" for c in cols))
    for p, ws in by_policy.items():
        row = summary(ws)
        log.info("%-11s %s", p, " ".join(f"{row[c]:>11.3f}" for c in cols))
    log.info("beats/10s by handle (low <0.4, mid, high >0.6)")
    for p, ws in by_policy.items():
        parts = []
        for lo, hi in ((0, 0.4), (0.4, 0.6), (0.6, 1.01)):
            sub = [w for w in ws if lo <= w.handle < hi]
            parts.append(f"{summary(sub)['beats/10s']:.2f} (n={len(sub)})" if sub else "-")
        log.info("%-11s %s", p, "  ".join(parts))


if __name__ == "__main__":
    main()
