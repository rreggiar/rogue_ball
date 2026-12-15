import json

from rogue_ball.cli import main


def run(tmp_path, seed, name):
    out = tmp_path / name
    main(["--seed", str(seed), "--ticks", "300", "--out", str(out)])
    return out.read_bytes()


def test_same_seed_is_byte_identical(tmp_path):
    assert run(tmp_path, 1, "a.jsonl") == run(tmp_path, 1, "b.jsonl")


def test_different_seed_differs(tmp_path):
    assert run(tmp_path, 1, "a.jsonl") != run(tmp_path, 2, "b.jsonl")


def test_log_is_json_lines_with_passes(tmp_path):
    lines = run(tmp_path, 1, "a.jsonl").decode().splitlines()
    records = [json.loads(line) for line in lines]
    kinds = [r["kind"] for r in records]
    assert "PassStarted" in kinds and "PassCaught" in kinds
    assert "CommandRejected" not in kinds
    ticks = [r["tick"] for r in records]
    assert ticks == sorted(ticks)
