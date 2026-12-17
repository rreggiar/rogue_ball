import math

import pytest

from rogue_ball.bench import (
    CLOSEOUT_ROLES,
    DRIVE_ROLES,
    RATING_AT,
    SEPARATION_AT,
    Dose,
    closeout_rep,
    closeout_scene,
    dosed,
    drive_rep,
    drive_scene,
    screen_rep,
    share,
    stat,
)
from rogue_ball.sim.profile import AVERAGE
from rogue_ball.sim.setup import five_out_vs_man


def test_a_dose_sets_one_trait_on_one_player_and_leaves_the_rest_average():
    state = drive_scene(Dose("defender", "on_ball_d", "high"))
    defender = state.player(DRIVE_ROLES["defender"])
    assert defender.profile.on_ball_d == RATING_AT["high"]
    assert defender.profile.handle == AVERAGE
    assert state.player(DRIVE_ROLES["handler"]).profile.on_ball_d == AVERAGE


def test_physical_doses_move_the_trait_by_the_samplers_spread():
    player = five_out_vs_man().player("away-1")
    assert dosed(player, "speed", "high").max_speed > player.max_speed
    assert dosed(player, "acceleration", "low").acceleration < player.acceleration
    assert dosed(player, "wingspan", "high").body.wingspan_in > player.body.wingspan_in
    assert dosed(player, "weight", "low").body.weight_lb < player.body.weight_lb
    assert dosed(player, "speed", "avg") == player


def test_an_unknown_trait_or_level_is_refused():
    with pytest.raises(ValueError):
        Dose("defender", "jumping")
    with pytest.raises(ValueError):
        Dose("defender", "on_ball_d", "elite")


def test_a_drive_rep_ends_in_an_outcome_and_repeats_with_its_seed():
    dose = Dose("defender", "on_ball_d")
    rep = drive_rep(dose, 3)
    assert rep == drive_rep(dose, 3)
    assert rep.outcome in ("beaten", "pickup", "strip", "rim", "timeout") \
        or rep.outcome.startswith("other:")
    assert 0.0 < rep.end_to_rim < 30.0


def test_a_screen_rep_measures_the_hold_and_the_separation():
    rep = screen_rep(Dose("guard", "awareness"), 0)
    assert rep.used and rep.caught and rep.hold_ticks > 0
    assert len(rep.separation) == len(SEPARATION_AT)
    assert all(s > 0.0 for s in rep.separation)


def test_the_closer_starts_off_his_man_and_closes_out_on_the_shot():
    off = 12.0
    state = closeout_scene(Dose("closer", "speed"), off)
    shooter = state.player(CLOSEOUT_ROLES["shooter"])
    closer = state.player(CLOSEOUT_ROLES["closer"])
    assert closer.position.distance_to(shooter.position) == pytest.approx(off)
    assert closer.position.distance_to(state.basket) < shooter.position.distance_to(state.basket)
    rep = closeout_rep(Dose("closer", "speed"), 0, "shoot", off)
    assert rep.outcome == "shot" and rep.gap < off and 0.0 <= rep.ready <= 1.0
    assert rep == closeout_rep(Dose("closer", "speed"), 0, "shoot", off)


def test_stat_and_share_skip_nan_and_count_outcomes():
    s = stat([1.0, 3.0, math.nan])
    assert (s.mean, s.n) == (2.0, 2) and s.se == pytest.approx(1.0)
    assert share(["beaten", "pickup", "beaten", "rim"], "beaten").mean == 0.5
