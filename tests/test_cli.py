import json
import statistics

from rogue_ball.cli import run as run_cli
from rogue_ball.cli import simulate
from rogue_ball.sim.state import Scheme, Team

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


def test_ten_minute_games_are_sane_on_average(tmp_path):
    """Sanity band on the mean over seeds, not one game.

    One 10-minute game is ~45 possessions per team; its PPP has sd ~0.2, so a single game
    is too noisy for a band. The mean over 10 seeds x 2 teams has standard error ~0.05.
    Real calibration comes with the player model.
    """
    ppp, turnover_rates = [], []
    for seed in range(10):
        summary = simulate(seed, int(TEN_MINUTES), tmp_path / "a.jsonl")
        for team in Team:
            assert summary.possessions[team] >= 20
            ppp.append(summary.points_per_possession(team))
            turnover_rates.append(summary.turnovers[team] / summary.possessions[team])
    assert 0.6 <= statistics.mean(ppp) <= 1.4
    assert 0.0 < statistics.mean(turnover_rates) <= 0.3


def test_game_mixes_defensive_schemes(tmp_path):
    _, summary = run(tmp_path, 1, "a.jsonl")
    assert set(summary.shots_vs) == {Scheme.MAN, Scheme.ZONE_2_3}
    assert summary.events["DefenseSet"] > 0


def test_game_runs_plays_and_mixes_coverages(tmp_path):
    _, summary = run(tmp_path, 1, "a.jsonl")
    assert set(summary.plays) == {"high pick and roll", "spain pick and roll"}
    assert summary.events["ScreenSet"] > 0 and summary.events["Screened"] > 0
    assert len(summary.shots_by_coverage) == 3
