"""Matched-pair games: same seeds give the same game; a modifier touches only its targets."""

import pytest

from rogue_ball.pairs import Modifier, first_divergence, play_game, roster

SHORT = 500  # ticks: long enough for possessions and shots, short enough for the inner loop
# (400 once held seed 3/7's first trip; with off-ball men jogging to spots it ends at ~21 s)


def test_same_seeds_give_identical_records():
    a, b = play_game(3, 7, ticks=SHORT), play_game(3, 7, ticks=SHORT)
    assert a == b
    assert a.trips and a.digest
    assert first_divergence(a, b) is None


def test_other_sim_seed_diverges():
    a, b = play_game(3, 7, ticks=SHORT), play_game(3, 8, ticks=SHORT)
    assert first_divergence(a, b) is not None


def test_team_modifier_moves_only_that_team():
    before = roster(5)
    after = Modifier("on_ball_d", delta=0.1, team="home").apply(before)
    for old, new in zip(before.players, after.players):
        if old.team.value == "home":
            assert new.profile.on_ball_d == pytest.approx(min(1.0, old.profile.on_ball_d + 0.1))
        else:
            assert new == old
        assert {k: v for k, v in vars(new.profile).items() if k != "on_ball_d"} == \
            {k: v for k, v in vars(old.profile).items() if k != "on_ball_d"}


def test_player_modifier_sets_one_player():
    before = roster(5)
    after = Modifier("awareness", value=0.8, player="away-3").apply(before)
    changed = [n for o, n in zip(before.players, after.players) if n != o]
    assert [p.id for p in changed] == ["away-3"]
    assert changed[0].profile.awareness == 0.8


def test_physical_modifiers_and_clipping():
    before = roster(5)
    faster = Modifier("max_speed", delta=1.0, team="away").apply(before)
    longer = Modifier("wingspan", delta=3.0, player="home-2").apply(before)
    capped = Modifier("hands", delta=5.0, team="home").apply(before)
    assert faster.player("away-1").max_speed == pytest.approx(before.player("away-1").max_speed + 1)
    assert longer.player("home-2").body.wingspan_in == pytest.approx(
        before.player("home-2").body.wingspan_in + 3)
    assert all(p.profile.hands == 1.0 for p in capped.players if p.team.value == "home")


def test_modifier_needs_one_target_and_a_known_rating():
    with pytest.raises(ValueError):
        Modifier("on_ball_d", delta=0.1)
    with pytest.raises(ValueError):
        Modifier("dunking", delta=0.1, team="home")
