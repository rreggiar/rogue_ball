import json

import pytest

from rogue_ball.cli import run as run_cli
from rogue_ball.sim.state import Team

TEN_MINUTES = "12000"


def run(tmp_path, seed, name, ticks=TEN_MINUTES):
    out = tmp_path / name
    summary = run_cli(["--seed", str(seed), "--ticks", ticks, "--out", str(out)])
    return out.read_bytes(), summary


def test_same_seed_is_byte_identical(tmp_path):
    assert run(tmp_path, 1, "a.jsonl")[0] == run(tmp_path, 1, "b.jsonl")[0]


def test_different_seed_differs(tmp_path):
    assert run(tmp_path, 1, "a.jsonl", "600")[0] != run(tmp_path, 2, "b.jsonl", "600")[0]


def test_log_is_ordered_json_lines(tmp_path):
    records = [json.loads(line) for line in run(tmp_path, 1, "a.jsonl")[0].decode().splitlines()]
    kinds = {r["kind"] for r in records}
    assert {"PassStarted", "PassCaught", "ShotTaken", "Rebound", "PossessionStarted"} <= kinds
    assert "CommandRejected" not in kinds
    ticks = [r["tick"] for r in records]
    assert ticks == sorted(ticks)


@pytest.mark.parametrize("seed", [1, 2, 3])
def test_ten_minute_game_is_sane(tmp_path, seed):
    """Sanity band only; real calibration comes with the player model."""
    _, summary = run(tmp_path, seed, "a.jsonl")
    for team in Team:
        assert summary.possessions[team] >= 20
        assert 0.6 <= summary.points_per_possession(team) <= 1.4
