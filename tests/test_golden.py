"""Golden logs: a few short seeded computer games, replayed and compared line by line with
the logs recorded in tests/golden/. A seeded game must reproduce bit for bit, whatever
PYTHONHASHSEED the process runs under.

These logs WILL shift whenever a sim mechanic changes (odds, movement, a coach's choice):
that is expected, not a regression to chase. Check the change is the one you meant, then
regenerate them and commit the new logs with it:

    uv run python tests/test_golden.py --regenerate

Each log is one JSON line per record: a header ({"kind": "Golden", "seed", "ticks"}), every
event the game emits (the computers' coach reads before each step's events, as the app and
CLI write them), and a closing {"kind": "Final", "tick", "home", "away"}.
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

from rogue_ball.sim.autopilot import Computer
from rogue_ball.sim.events import to_record
from rogue_ball.sim.periods import start_game
from rogue_ball.sim.setup import five_out_vs_man, with_sampled_bodies, with_sampled_profiles
from rogue_ball.sim.state import Team
from rogue_ball.sim.step import TICK_HZ, step

GOLDEN = Path(__file__).parent / "golden"
SEEDS = (1, 2, 3)
TICKS = 1200  # one minute of game time at 20 Hz: a dozen trips, a few hundred events


def golden_game(seed: int, ticks: int = TICKS) -> Iterator[dict]:
    """The records of one seeded game: rosters sampled from `seed` (ratings, then bodies,
    as the app does), a game clock, both teams on the computer, the sim driven by
    random.Random(seed)."""
    roster_rng = random.Random(seed)
    state = with_sampled_bodies(with_sampled_profiles(five_out_vs_man(), roster_rng), roster_rng)
    state = start_game(state, TICK_HZ)
    rng = random.Random(seed)
    computers = [Computer(team) for team in Team]
    yield {"kind": "Golden", "seed": seed, "ticks": ticks}
    for _ in range(ticks):
        commands = [c for computer in computers for c in computer.commands(state, rng)]
        result = step(state, commands, rng)
        state = result.state
        for computer in computers:
            yield from (to_record(r) for r in computer.take_reads())
        yield from (to_record(e) for e in result.events)
    yield {"kind": "Final", "tick": state.tick, "home": state.score.home,
           "away": state.score.away}


def golden_path(seed: int) -> Path:
    return GOLDEN / f"seed-{seed}.jsonl"


def regenerate() -> None:
    GOLDEN.mkdir(exist_ok=True)
    for seed in SEEDS:
        with golden_path(seed).open("w") as f:
            for record in golden_game(seed):
                f.write(json.dumps(record) + "\n")
        print(f"wrote {golden_path(seed)}")


def first_difference(seed: int) -> str | None:
    """None if the replay matches the golden log, else where and how it first differs."""
    with golden_path(seed).open() as f:
        replay = (json.dumps(r) for r in golden_game(seed))
        for n, (want, got) in enumerate(zip_longest(f, replay), start=1):
            want = None if want is None else want.rstrip("\n")
            if want != got:
                return f"{golden_path(seed).name} line {n}:\n  golden: {want}\n  replay: {got}"
    return None


@pytest.mark.slow
@pytest.mark.parametrize("seed", SEEDS)
def test_a_seeded_game_replays_its_golden_log(seed):
    difference = first_difference(seed)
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


def game_digest(seed: int, hash_seed: str) -> str:
    """The sha256 of a whole 12-minute pairs game's events, played under `hash_seed`."""
    out = subprocess.run([sys.executable, "-c", DIGEST.format(seed=seed)],
                         env=os.environ | {"PYTHONHASHSEED": hash_seed},
                         capture_output=True, text=True, check=True)
    return out.stdout.strip()


@pytest.mark.slow
def test_a_whole_game_does_not_depend_on_the_hash_seed():
    """Set iteration order changes with PYTHONHASHSEED; none of it may reach the sim's
    outcomes. A whole game, because the short golden ones never met the tie that once
    leaked it (sim/boxout.py)."""
    assert game_digest(HASH_GAME, "0") == game_digest(HASH_GAME, "1")


if __name__ == "__main__":
    if sys.argv[1:] != ["--regenerate"]:
        sys.exit("usage: uv run python tests/test_golden.py --regenerate")
    regenerate()
