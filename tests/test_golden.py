"""Golden logs: a few short seeded games, replayed and compared line by line with
the logs recorded in tests/golden/. A seeded game must reproduce bit for bit, whatever
PYTHONHASHSEED the process runs under.

These logs WILL shift whenever a sim mechanic changes (odds, movement, a coach's choice):
that is expected, not a regression to chase. Check the change is the one you meant, then
regenerate them and commit the new logs with it:

    uv run python tests/test_golden.py --regenerate

Each log is one JSON line per record: a header ({"kind": "Golden", "seed", "ticks"}), every
event the game emits (the computers' coach reads before each step's events, as the app and
CLI write them), and a closing {"kind": "Final", "tick", "home", "away"}.

The seed-N logs are computer games. user-N has the home team played by a fixed script of
the user's actions and steering keys (`USER_SCRIPT`, `steer_keys`), fed to the sim as the
pygame app feeds a player's keys, against the computer.
"""

import json
import os
import random
import subprocess
import sys
from collections.abc import Iterator
from itertools import zip_longest
from pathlib import Path

import pytest

from rogue_ball.input import (
    AttackRim,
    CallCoverage,
    CallGlass,
    PassTo,
    PullOut,
    RunPlay,
    SendCut,
    TakeShot,
    TogglePace,
)
from rogue_ball.session import Session, Steering
from rogue_ball.sim.autopilot import Computer
from rogue_ball.sim.events import to_record
from rogue_ball.sim.periods import start_game
from rogue_ball.sim.setup import five_out_vs_man, with_sampled_bodies, with_sampled_profiles
from rogue_ball.sim.state import Coverage, Glass, Team
from rogue_ball.sim.step import TICK_HZ
from rogue_ball.steering import steer_direction

GOLDEN = Path(__file__).parent / "golden"
SEEDS = (1, 2, 3)
USER_SEEDS = (1,)
TICKS = 1200  # one minute of game time at 20 Hz: a dozen trips, a few hundred events


def opening(seed: int):
    """Rosters sampled from `seed` (ratings, then bodies, as the app does), a game clock."""
    roster_rng = random.Random(seed)
    state = with_sampled_bodies(with_sampled_profiles(five_out_vs_man(), roster_rng), roster_rng)
    return start_game(state, TICK_HZ)


def golden_game(seed: int, ticks: int = TICKS) -> Iterator[dict]:
    """The records of one seeded computer game (a `Session` with both teams on the
    computer), the sim driven by random.Random(seed)."""
    session = Session(opening(seed), random.Random(seed), [Computer(team) for team in Team])
    yield {"kind": "Golden", "seed": seed, "ticks": ticks}
    for _ in range(ticks):
        yield from stepped_records(session)
    yield final(session)


def stepped_records(session: Session) -> Iterator[dict]:
    stepped = session.advance()
    yield from (to_record(r) for r in stepped.reads)
    yield from (to_record(e) for e in stepped.events)


def final(session: Session) -> dict:
    state = session.state
    return {"kind": "Final", "tick": state.tick, "home": state.score.home,
            "away": state.score.away}


USER_SCRIPT = (PassTo(2), AttackRim(), PassTo(4), SendCut(3), TakeShot(), PassTo(1),
               PullOut(), CallCoverage(Coverage.HEDGE), RunPlay("high pick and roll"),
               TogglePace(), PassTo(5), CallGlass(Glass.CRASH), TakeShot())
SCRIPT_EVERY = 25  # ticks between the script's actions, taken in turn


def steer_keys(tick: int) -> set[str]:
    """The steering keys the script holds before `tick`: l for two seconds, then h and k
    for one, in every ten seconds."""
    t = tick % 200
    return {"l"} if 60 <= t < 100 else {"h", "k"} if 130 <= t < 150 else set()


def user_game(seed: int, ticks: int = TICKS) -> Iterator[dict]:
    """The records of one seeded game with the home team on `USER_SCRIPT`, fed through a
    `Session` as the app feeds keys: before each tick the script's action and its
    steering keys."""
    session = Session(opening(seed), random.Random(seed), [Computer(Team.AWAY)], Team.HOME)
    yield {"kind": "Golden", "seed": seed, "ticks": ticks, "user": "home"}
    for tick in range(ticks):
        if tick % SCRIPT_EVERY == 0:
            session.act(USER_SCRIPT[tick // SCRIPT_EVERY % len(USER_SCRIPT)])
        held = steer_keys(tick)
        session.steer(Steering(*steer_direction(held), held=bool(held)))
        yield from stepped_records(session)
    yield final(session)


GAMES = ({f"seed-{s}": (golden_game, s) for s in SEEDS}
         | {f"user-{s}": (user_game, s) for s in USER_SEEDS})


def golden_path(name: str) -> Path:
    return GOLDEN / f"{name}.jsonl"


def records(name: str) -> Iterator[dict]:
    play, seed = GAMES[name]
    return play(seed)


def regenerate() -> None:
    GOLDEN.mkdir(exist_ok=True)
    for name in GAMES:
        with golden_path(name).open("w") as f:
            for record in records(name):
                f.write(json.dumps(record) + "\n")
        print(f"wrote {golden_path(name)}")


def first_difference(name: str) -> str | None:
    """None if the replay matches the golden log, else where and how it first differs."""
    with golden_path(name).open() as f:
        replay = (json.dumps(r) for r in records(name))
        for n, (want, got) in enumerate(zip_longest(f, replay), start=1):
            want = None if want is None else want.rstrip("\n")
            if want != got:
                return f"{golden_path(name).name} line {n}:\n  golden: {want}\n  replay: {got}"
    return None


@pytest.mark.slow
@pytest.mark.parametrize("name", list(GAMES))
def test_a_seeded_game_replays_its_golden_log(name):
    difference = first_difference(name)
    assert difference is None, (
        f"{difference}\nIf a sim change meant this, regenerate: "
        "uv run python tests/test_golden.py --regenerate")


HASH_GAME = 7  # pairs roster seed 7: two crashers once tied for a box-out at tick 8861
DIGEST = ("import hashlib, json; from rogue_ball import pairs; "
          "from rogue_ball.sim.events import to_record; "
          "g = pairs._Game(pairs._opening({seed}, None), 10_000 + {seed}); "
          "h = hashlib.sha256()\n"
          "for _ in range(pairs.GAME_TICKS):\n"
          "    r = pairs.step(g.state, [c for k in g.computers for c in k.commands(g.state, g.rng)],"
          " g.rng)\n"
          "    g.state = r.state\n"
          "    for e in r.events: h.update(json.dumps(to_record(e)).encode())\n"
          "print(h.hexdigest())")


def game_digests(seed: int, hash_seeds: tuple[str, ...]) -> list[str]:
    """The sha256 of a whole 12-minute pairs game's events, played under each of
    `hash_seeds`: one process per hash seed, all running at once."""
    games = [subprocess.Popen([sys.executable, "-c", DIGEST.format(seed=seed)],
                              env=os.environ | {"PYTHONHASHSEED": hash_seed},
                              stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
             for hash_seed in hash_seeds]
    digests = []
    for game in games:
        out, err = game.communicate()
        if game.returncode:
            raise subprocess.CalledProcessError(game.returncode, game.args, out, err)
        digests.append(out.strip())
    return digests


@pytest.mark.slow
def test_a_whole_game_does_not_depend_on_the_hash_seed():
    """Set iteration order changes with PYTHONHASHSEED; none of it may reach the sim's
    outcomes. A whole game, because the short golden ones never met the tie that once
    leaked it (sim/boxout.py)."""
    under_0, under_1 = game_digests(HASH_GAME, ("0", "1"))
    assert under_0 == under_1


if __name__ == "__main__":
    if sys.argv[1:] != ["--regenerate"]:
        sys.exit("usage: uv run python tests/test_golden.py --regenerate")
    regenerate()
