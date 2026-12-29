import subprocess
from pathlib import Path

import rogue_ball.app
from rogue_ball.app import build_commit, pick_roster_seed


def test_the_roster_seed_defaults_to_the_game_seed_or_the_one_given():
    assert pick_roster_seed(7, None, fresh=False) == 7
    assert pick_roster_seed(7, 3, fresh=False) == 3


def test_a_random_roster_draws_a_new_seed_each_game():
    """Spec (user, 2026-12-16): --random-roster gives new rosters every game."""
    seeds = {pick_roster_seed(0, None, fresh=True) for _ in range(20)}
    assert len(seeds) > 1


def test_the_build_commit_is_the_checkout_head():
    """Spec (user, 2026-12-28): a game log names the commit that played it."""
    here = Path(rogue_ball.app.__file__).parent
    head = subprocess.run(["git", "rev-parse", "--short", "HEAD"], cwd=here,
                          capture_output=True, text=True, check=True).stdout.strip()
    assert build_commit() in (head, head + "-dirty")
