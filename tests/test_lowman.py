from dataclasses import replace

from rogue_ball.court import Point
from rogue_ball.sim.defense import update_defense_targets
from rogue_ball.sim.lowman import low_man_help, low_men, low_spot
from rogue_ball.sim.setup import five_out_vs_man
from rogue_ball.sim.state import BallHeld, Help, Pressure, Scheme, Team


def _state(ball="home-1", help_=Help.NORMAL, awareness=None, pressure=Pressure.NORMAL):
    state = five_out_vs_man()
    calls = state.calls.set_help(Team.AWAY, help_).set_pressure(Team.AWAY, pressure)
    players = state.players
    if awareness is not None:
        players = tuple(replace(p, profile=replace(p.profile, awareness=awareness))
                        if p.team is Team.AWAY else p for p in players)
    return update_defense_targets(replace(state, ball=BallHeld(ball), calls=calls,
                                          players=players))


def _gap(state, d="away-5"):
    """How far `d`'s target is from his low spot, after low man help."""
    after = low_man_help(state)
    return after.player(d).target.distance_to(low_spot(after, after.player("home-5")))


def test_with_the_ball_at_the_top_both_corners_defenders_are_low_men():
    assert {d.id for d in low_men(_state())} == {"away-4", "away-5"}


def test_with_the_ball_on_the_wing_only_the_weak_corner_is():
    assert [d.id for d in low_men(_state("home-2"))] == ["away-5"]


def test_the_low_spot_is_a_foot_inside_the_paint_on_his_mans_side():
    state = _state()
    spot = low_spot(state, state.player("home-5"))
    assert abs(spot.y - state.basket.y) == 7.0 and spot.y < state.basket.y


def test_he_moves_toward_his_low_spot():
    state = _state()
    assert _gap(state) < state.player("away-5").target.distance_to(
        low_spot(state, state.player("home-5")))


def test_the_help_call_sets_how_deep():
    gap = {h: _gap(_state(help_=h)) for h in Help}
    assert gap[Help.LOAD] < gap[Help.NORMAL] < gap[Help.STAY_HOME]
    assert low_men(_state(help_=Help.STAY_HOME)) == []


def test_an_aware_defender_sits_deeper_than_an_unaware_one():
    assert _gap(_state(awareness=0.9)) < _gap(_state()) < _gap(_state(awareness=0.1))


def test_pressing_keeps_him_tighter_to_his_man():
    assert _gap(_state(pressure=Pressure.PACK)) < _gap(_state()) \
        < _gap(_state(pressure=Pressure.PRESS))


def test_no_low_man_in_zone():
    state = _state()
    assert low_men(replace(state, calls=state.calls.set(Team.AWAY, Scheme.ZONE_2_3))) == []


def test_he_stays_home_on_a_shooter_and_sags_off_a_poor_one():
    def corner(level):
        state = _state()
        return replace(state, players=tuple(
            replace(p, profile=replace(p.profile, three=level)) if p.id == "home-5" else p
            for p in state.players))
    assert _gap(corner(0.2)) < _gap(_state()) < _gap(corner(0.9))


def test_on_a_drive_the_low_men_hold_their_spots_as_the_ball_comes_inside():
    """The handler drives to 12 ft: with the ball inside, both corners' defenders, the
    strong side's too, stay low instead of going back out to their men."""
    state = _state()
    holder = replace(state.player("home-1"), position=Point(15.0, 22.0),
                     target=state.basket)
    state = update_defense_targets(replace(state, players=tuple(
        holder if p.id == "home-1" else p for p in state.players)))
    assert {d.id for d in low_men(state)} == {"away-4", "away-5"}
    walked = replace(state, players=tuple(replace(p, target=p.position) if p.id == "home-1"
                                          else p for p in state.players))
    assert low_men(walked) == []
