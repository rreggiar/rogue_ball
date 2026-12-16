import pytest

from rogue_ball.harness import BIG_THREE, BIGS, PNR_PLAYS, load, opening, run


def test_shooting_bigs_only_lift_the_bigs_three():
    sampled = opening(0, "five out", "sampled")
    bigs = opening(0, "five out", "shooting bigs")
    for before, after in zip(sampled.players, bigs.players, strict=True):
        big = int(before.id.split("-")[1]) in BIGS
        assert after.profile.three == (max(before.profile.three, BIG_THREE) if big
                                       else before.profile.three)
        assert replace_three(after) == replace_three(before)
    assert bigs.alignment.home == bigs.alignment.away == "five out"


def replace_three(player):
    return {k: v for k, v in vars(player.profile).items() if k != "three"}


def test_a_tiny_run_files_pnr_trips_with_their_looks(tmp_path, capsys):
    """One 90-second game, one worker: the pickle holds trips whose expected points are
    their shots' looks (the scout's sum) and only ball-screen plays."""
    out = tmp_path / "pnr.pkl"
    run(["--games", "1", "--minutes", "1.5", "--alignments", "four out one in",
         "--rosters", "shooting bigs", "--workers", "1", "--out", str(out)])
    result = load(out)
    trips, shots = result.trips, result.shots
    assert len(trips) >= 4 and shots
    for t in trips:
        assert t.xp == pytest.approx(sum(xp for xp, _ in t.looks))
        assert t.play is None or t.play in PNR_PLAYS
        assert t.alignment == "four out one in" and t.roster == "shooting bigs"
    assert any(t.play for t in trips)
    assert "four out one in" in capsys.readouterr().out


def test_the_script_writes_a_pickle_that_loads_elsewhere(tmp_path):
    """`rogue-ball-pnr` (as documented): its rows load in another process."""
    import shutil
    import subprocess

    out = tmp_path / "pnr.pkl"
    subprocess.run([shutil.which("rogue-ball-pnr"), "--games", "1", "--minutes",
                    "0.5", "--alignments", "five out", "--rosters", "sampled", "--workers",
                    "1", "--out", str(out)], check=True, capture_output=True)
    assert load(out).games[0].alignment == "five out"
