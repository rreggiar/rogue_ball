import fcntl
import os
import pickle
from collections.abc import Callable
from pathlib import Path

import pytest

# Render tests draw to off-screen surfaces; never open a real window.
os.environ.setdefault("SDL_VIDEODRIVER", "dummy")


@pytest.fixture(scope="session")
def shared_dir(tmp_path_factory) -> Path:
    """A directory every xdist worker of this run sees (the parent of the per-worker temp
    dirs); without xdist, this process's own temp dir."""
    base = tmp_path_factory.getbasetemp()
    return base.parent if os.environ.get("PYTEST_XDIST_WORKER") else base


def computed_once(shared: Path, name: str, compute: Callable[[], object]) -> object:
    """`compute()`, run by the first worker to ask for `name` and pickled for the rest of
    this run's workers; a worker that asks while another computes it waits for that
    result instead of computing it again. Only for results the tests read, never mutate."""
    result, lock = shared / f"{name}.pkl", shared / f"{name}.lock"
    with lock.open("w") as held:
        fcntl.flock(held, fcntl.LOCK_EX)
        if not result.exists():
            partial = result.with_suffix(".part")
            partial.write_bytes(pickle.dumps(compute()))
            partial.rename(result)
        return pickle.loads(result.read_bytes())


TEN_MINUTES = 12000  # ticks
TEN_MINUTE_SEEDS = list(range(10))


@pytest.fixture(scope="session")
def ten_minute_games(shared_dir) -> dict[int, tuple[bytes, object]]:
    """Ten-minute computer games (cli.simulate_many) for seeds 0-9, by seed: the log's
    bytes and the Summary. Played once per test run, for every test that reads one of
    them (test_cli); cli.simulate_many matches cli.simulate game for game
    (test_parallel_games_match_serial_ones)."""
    from rogue_ball.cli import simulate_many

    def play() -> dict[int, tuple[bytes, object]]:
        out = shared_dir / "ten-minute-games"
        summaries = simulate_many(TEN_MINUTE_SEEDS, TEN_MINUTES, out)
        return {seed: ((out / f"seed-{seed}.jsonl").read_bytes(), summary)
                for seed, summary in zip(TEN_MINUTE_SEEDS, summaries, strict=True)}

    return computed_once(shared_dir, "ten-minute-games", play)
