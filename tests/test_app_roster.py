from rogue_ball.app import pick_roster_seed


def test_the_roster_seed_defaults_to_the_game_seed_or_the_one_given():
    assert pick_roster_seed(7, None, fresh=False) == 7
    assert pick_roster_seed(7, 3, fresh=False) == 3


def test_a_random_roster_draws_a_new_seed_each_game():
    """Spec (user, 2026-12-16): --random-roster gives new rosters every game."""
    seeds = {pick_roster_seed(0, None, fresh=True) for _ in range(20)}
    assert len(seeds) > 1
