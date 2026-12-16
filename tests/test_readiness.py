from dataclasses import replace

from rogue_ball.court import Point
from rogue_ball.sim.onball import duel_odds
from rogue_ball.sim.readiness import SET_SLACK, UNSET_FULL, readiness
from rogue_ball.sim.setup import five_out_vs_man
from rogue_ball.sim.shooting import shot_odds

STILL = Point(0.0, 0.0)


def _pair():
    """home-1 with the ball; away-1, his defender, set 4 ft goal side and still."""
    state = five_out_vs_man()
    holder = state.player("home-1")
    at = Point(holder.position.x - 4.0, holder.position.y)
    state = _set(state, "away-1", position=at, target=at, velocity=STILL)
    return state, holder


def _set(state, pid, **changes):
    return replace(state, players=tuple(replace(p, **changes) if p.id == pid else p
                                        for p in state.players))


def test_a_defender_at_his_spot_moving_with_his_man_is_set():
    state, holder = _pair()
    d = state.player("away-1")
    assert readiness(d, holder) == 1.0
    sliding = Point(-10.0, 0.0)
    assert readiness(replace(d, velocity=sliding), replace(holder, velocity=sliding)) == 1.0


def test_a_defender_still_running_to_his_spot_is_not_set():
    state, holder = _pair()
    d = state.player("away-1")
    running = replace(d, target=Point(d.position.x - SET_SLACK - UNSET_FULL, d.position.y),
                      velocity=Point(-16.0, 0.0))
    assert readiness(running, holder) == 0.0
    halfway = replace(d, target=Point(d.position.x - SET_SLACK - UNSET_FULL / 2, d.position.y))
    assert 0.0 < readiness(halfway, holder) < 1.0
    trailing = replace(d, target=Point(d.position.x - SET_SLACK, d.position.y))
    assert readiness(trailing, holder) == 1.0  # a step behind his spot is still guarding


def test_closing_at_his_man_unsets_a_defender_but_backing_off_does_not():
    state, holder = _pair()
    d = state.player("away-1")
    assert readiness(replace(d, velocity=Point(16.0, 0.0)), holder) < 1.0  # at home-1
    assert readiness(replace(d, velocity=Point(-16.0, 0.0)), holder) == 1.0  # retreating


def test_an_aware_defender_gets_set_sooner():
    state, holder = _pair()
    d = state.player("away-1")
    halfway = replace(d, target=Point(d.position.x - SET_SLACK - UNSET_FULL / 2, d.position.y))
    sharp = replace(halfway, profile=replace(d.profile, awareness=1.0))
    lost = replace(halfway, profile=replace(d.profile, awareness=0.0))
    assert readiness(lost, holder) < readiness(halfway, holder) < readiness(sharp, holder)


def test_a_defender_flying_at_the_shooter_contests_less_than_a_set_one():
    state, _ = _pair()
    set_odds = shot_odds(state, "home-1").probability
    flying = _set(state, "away-1", velocity=Point(20.0, 0.0))  # closing out at full tilt
    assert shot_odds(flying, "home-1").probability > set_odds


def test_an_unset_defender_on_the_ball_is_beaten_more():
    state, holder = _pair()
    d = state.player("away-1")
    unset = replace(d, target=Point(d.position.x - SET_SLACK - UNSET_FULL / 2, d.position.y))
    assert duel_odds(unset, holder).beaten > duel_odds(d, holder).beaten
