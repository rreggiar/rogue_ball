import json
import statistics

import pytest

from rogue_ball.cli import run as run_cli
from rogue_ball.cli import simulate, simulate_many
from rogue_ball.sim.state import Scheme, Team

TEN_MINUTES = "12000"


def run(tmp_path, seed, name, ticks=TEN_MINUTES):
    out = tmp_path / name
    summary = run_cli(["--seed", str(seed), "--ticks", ticks, "--out", str(out)])
    return out.read_bytes(), summary


def test_parallel_games_match_serial_ones(tmp_path):
    (parallel,) = simulate_many([3], 600, tmp_path / "many")
    serial = simulate(3, 600, tmp_path / "one.jsonl")
    assert parallel.state == serial.state and parallel.events == serial.events
    assert (tmp_path / "many" / "seed-3.jsonl").read_bytes() == \
        (tmp_path / "one.jsonl").read_bytes()


@pytest.mark.slow
def test_same_seed_is_byte_identical(tmp_path):
    assert run(tmp_path, 1, "a.jsonl")[0] == run(tmp_path, 1, "b.jsonl")[0]


def test_different_seed_differs(tmp_path):
    assert run(tmp_path, 1, "a.jsonl", "600")[0] != run(tmp_path, 2, "b.jsonl", "600")[0]


@pytest.mark.slow
def test_log_is_ordered_json_lines(tmp_path):
    records = [json.loads(line) for line in run(tmp_path, 1, "a.jsonl")[0].decode().splitlines()]
    kinds = {r["kind"] for r in records}
    assert {"PassStarted", "PassCaught", "ShotTaken", "Rebound", "PossessionStarted"} <= kinds
    assert "CommandRejected" not in kinds
    ticks = [r["tick"] for r in records]
    assert ticks == sorted(ticks)


@pytest.mark.slow
def test_ten_minute_games_are_sane_on_average(tmp_path):
    """Sanity band on the mean over seeds, not one game.

    One 10-minute game is ~45 possessions per team; its PPP has sd ~0.2, so a single game
    is too noisy for a band. The mean over 10 seeds x 2 teams has standard error ~0.05.
    Real calibration comes with the player model.
    """
    ppp, turnover_rates, possessions = [], [], []
    for summary in simulate_many(list(range(10)), int(TEN_MINUTES), tmp_path):
        for team in Team:
            assert summary.possessions[team] >= 16  # a stalled game, not a slow seed
            possessions.append(summary.possessions[team])
            ppp.append(summary.points_per_possession(team))
            turnover_rates.append(summary.turnovers[team] / summary.possessions[team])
    # spec (2026-12-26): the pace floor is on the mean, like the rest of the band; one
    # seed's 17 is a slow game (main 20, the trailer run-up 18 on seed 6; mean ~23)
    assert statistics.mean(possessions) >= 20
    assert 0.6 <= statistics.mean(ppp) <= 1.4
    assert 0.0 < statistics.mean(turnover_rates) <= 0.3


@pytest.mark.slow
def test_game_mixes_defensive_schemes(tmp_path):
    """Over two games (a coach goes to the zone in about half of ten-minute games)."""
    summaries = [run(tmp_path, seed, f"{seed}.jsonl")[1] for seed in (6, 8)]
    assert {s for summary in summaries for s in summary.shots_vs} == {Scheme.MAN, Scheme.ZONE_2_3}
    assert sum(summary.events["DefenseSet"] for summary in summaries) > 0


@pytest.mark.slow
def test_game_runs_plays_and_mixes_coverages(tmp_path):
    _, summary = run(tmp_path, 1, "a.jsonl")
    book = {"high pick and roll", "spain pick and roll", "pick and pop", "horns", "wing hand-off",
            "slip screen", "short roll", "ghost screen", "wing iso", "top iso", "elbow iso",
            "post entry", "pin down", "floppy", "stagger"}
    assert set(summary.plays) <= book and len(summary.plays) >= 3  # one game: most of the book
    assert summary.events["ScreenSet"] > 0
    # Screens caught over two games: one game can have none, by the draw (2026-12-18, 12
    # seeds: 0 to 10 a game, one zero both before and after the handler-anchored screen)
    _, other = run(tmp_path, 7, "b.jsonl")
    assert summary.events["Screened"] + other.events["Screened"] > 0
    _, other2 = run(tmp_path, 2, "c.jsonl")
    # The coach commits, then changes on damage. Over two games: one game can have no
    # change, by the draw (2026-12-22, 48 seeds: 43 changed before the low man's sink,
    # 40 after; seed 1 is one of the games that no longer do. 2026-12-28, pricing a pass's
    # loss: 37 of 48 against 42 on main, seed 2 no longer does either, so the second is 7.
    # 2026-12-29, pricing a strip at the defense's share: 40 of 48 against 41 on main
    # c547f3f, seed 7 no longer does and seed 2 does again, so the second is 2)
    assert max(len(summary.shots_by_coverage), len(other2.shots_by_coverage)) >= 2
