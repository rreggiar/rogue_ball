from dataclasses import replace

import pytest

from rogue_ball.court import Point
from rogue_ball.sim.defense import update_defense_targets
from rogue_ball.sim.lowman import (
    low_man_help,
    low_men,
    low_spot,
    reach_depth,
    sink_low_man,
    sinker,
)
from rogue_ball.sim.nail import nail_help
from rogue_ball.sim.setup import five_out_vs_man, spot_from_rim
from rogue_ball.sim.state import BallHeld, Help, Helping, Pressure, Scheme, Team


def _state(ball="home-1", help_=Help.NORMAL, awareness=None, pressure=Pressure.NORMAL):
    state = five_out_vs_man()
    calls = state.calls.set_help(Team.AWAY, help_).set_pressure(Team.AWAY, pressure)
    players = state.players
    if awareness is not None:
        players = tuple(replace(p, profile=replace(p.profile, awareness=awareness))
                        if p.team is Team.AWAY else p for p in players)
    return update_defense_targets(replace(state, ball=BallHeld(ball), calls=calls,
                                          players=players))


def _recognized(state):
    """Every defender has held what role he holds long enough to have read it. Spec change
    (2027-01-01, user: "the player should be given an opportunity to recognize that and
    try to fill that role"): a low man moves only once he has recognized the role, so
    these depth tests give him that time; was at once."""
    return replace(state, players=tuple(replace(p, low_since=-100) if p.team is Team.AWAY
                                        else p for p in state.players))


def _gap(state, d="away-5"):
    """How far `d`'s target is from his low spot, after low man help."""
    after = low_man_help(_recognized(state))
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


def _shooting(state, man, three):
    return update_defense_targets(replace(state, players=tuple(
        replace(p, profile=replace(p.profile, three=three)) if p.id == man else p
        for p in state.players)))


def test_under_stay_home_the_defender_off_a_non_shooter_is_the_low_man():
    """Spec change (2027-01-01, user, on the empty rim under stay home: "2) yes"): under
    stay home a defender whose man he reads as no shooter sinks to the low spot and holds
    the role; off a shooter he stays home. Was no low man under stay home."""
    home = _state("home-2", help_=Help.STAY_HOME)
    assert low_men(home) == []
    poor = _shooting(home, "home-5", 0.2)
    assert [d.id for d in low_men(poor)] == ["away-5"]
    assert _gap(poor) < _gap(home)


def test_an_aware_defender_sits_deeper_than_an_unaware_one():
    assert _gap(_state(awareness=0.9)) < _gap(_state()) < _gap(_state(awareness=0.1))


def test_pressing_keeps_him_tighter_to_his_man():
    assert _gap(_state(pressure=Pressure.PACK)) < _gap(_state()) \
        < _gap(_state(pressure=Pressure.PRESS))


def test_in_the_zone_the_weak_side_back_line_defender_is_the_low_man():
    """Spec change (2027-01-01, user: "Weak-side back-line"): the 2-3 has a low man, the
    back-line defender farthest from the ball's side; was none in a zone."""
    state = _state("home-2")
    zone = update_defense_targets(replace(state, calls=state.calls.set(Team.AWAY,
                                                                       Scheme.ZONE_2_3)))
    low = low_men(zone)
    assert len(low) == 1
    ball_side = zone.player("home-2").position.y - zone.basket.y
    assert (low[0].target.y - zone.basket.y) * ball_side < 0


def test_he_holds_the_role_only_once_he_has_recognized_it_an_aware_one_sooner():
    """User, 2027-01-01: the low man is implied by the floor, and the player has the
    chance to recognize it: his reaction time (sim/reaction.py) after it became his."""
    def first_move(awareness):
        state, before = _state(awareness=awareness), None
        for k in range(40):
            state = low_man_help(replace(state, tick=state.tick + 1))
            if before is not None and state.player("away-5").target != before:
                return k
            before = state.player("away-5").target
        return None

    assert first_move(0.9) < first_move(0.5) < first_move(0.1)


def test_with_his_count_up_he_holds_the_lane_line_at_the_rims_depth():
    """User, 2027-01-01: "Lane line, rim line": cleared by three seconds, the low man
    steps just outside the lane level with the rim, on his side, and back in after."""
    state = _recognized(_state())
    d = state.player("away-5")
    state = replace(state, tick=state.tick + 100, players=tuple(
        replace(p, position=low_spot(state, state.player("home-5")), in_lane_since=state.tick)
        if p.id == d.id else p for p in state.players))
    out = low_man_help(state).player(d.id).target
    assert out.x == pytest.approx(state.basket.x)
    assert 8.0 < state.basket.y - out.y < 10.0


def test_he_stays_home_on_a_shooter_and_sags_off_a_poor_one():
    def corner(level):
        state = _state()
        return replace(state, players=tuple(
            replace(p, profile=replace(p.profile, three=level)) if p.id == "home-5" else p
            for p in state.players))
    assert _gap(corner(0.2)) < _gap(_state()) < _gap(corner(0.9))


def test_on_a_drive_the_low_men_hold_their_spots_as_the_ball_comes_inside():
    """The handler drives to 12 ft: with the ball inside, the weak corner's defender stays
    low instead of going back out to his man. Spec change (2027-01-01, user: "Weak side
    corner defender becomes low man"): the strong corner's stays home, as nobody helps off
    the strong-side corner (docs/codebase_knowledge.md 3.7); was both corners."""
    state = _state()
    holder = replace(state.player("home-1"), position=Point(15.0, 22.0),
                     target=state.basket)
    state = update_defense_targets(replace(state, players=tuple(
        holder if p.id == "home-1" else p for p in state.players)))
    assert {d.id for d in low_men(state)} == {"away-4"}
    # Spec change (2027-01-01, user: "standard man coverage needs a low man in most
    # scenarios"): with the ball walked in to 12 ft the weak corner's still holds the role;
    # was nobody with the ball inside OUT_FROM and no drive
    walked = replace(state, players=tuple(replace(p, target=p.position) if p.id == "home-1"
                                          else p for p in state.players))
    assert {d.id for d in low_men(walked)} == {"away-4"}


def test_the_tagger_holds_the_role_while_he_tags():
    """User, 2027-01-01: "drop: tagging the roller, for example": while the roll or a loose
    man is tagged (sim/load.py), the tagger is the low man, and the load moves him."""
    from rogue_ball.sim.lowman import goes_low
    from rogue_ball.sim.state import Loading

    state = _state("home-2")
    state = replace(state, loading=Loading("home-2", "home-4", "away-5", tag=True, since=0))
    assert [d.id for d in low_men(state)] == ["away-5"]
    assert not goes_low(state, state.player("away-5"))


def test_with_the_weak_side_man_rolling_the_weak_defender_nearest_the_rim_holds_it():
    """Fallback (2027-01-01): nobody free on the weak side, the one nearest the rim."""
    state = _state("home-2")
    state = replace(state, players=tuple(replace(p, rolling=True) if p.id in ("home-5", "home-3")
                                         else p for p in state.players))
    low = low_men(state)
    weak = [d for d in state.team(Team.AWAY) if d.assignment in ("home-3", "home-5")]
    assert [d.id for d in low] == [min(weak, key=lambda d: d.position.distance_to(
        state.basket)).id]


# The sink: the weak side's nearest man protects the rim when nobody else can.

def _wing(dist=20.0, corner_up=True, help_=Help.NORMAL, awareness=None):
    """home-2 holds the ball on the right wing `dist` ft out; with `corner_up` the left
    corner (home-5) has lifted to the left slot, so only one corner is filled and no low
    man has yet recognized the role. Targets through the nail and the low men, as in the step."""
    state = five_out_vs_man()
    rim = state.basket
    moved = {"home-2": spot_from_rim(rim, dist, 45)}
    if corner_up:
        moved["home-5"] = spot_from_rim(rim, 24.0, -40)
    players = tuple(replace(p, position=moved.get(p.id, p.position)) for p in state.players)
    if awareness is not None:
        players = tuple(replace(p, profile=replace(p.profile, awareness=awareness))
                        if p.team is Team.AWAY else p for p in players)
    calls = state.calls.set_help(Team.AWAY, help_)
    state = replace(state, ball=BallHeld("home-2"), players=players, calls=calls)
    return low_man_help(nail_help(update_defense_targets(state)))


def _depth(state, d):
    return state.player(d).target.distance_to(state.basket)


def test_with_one_corner_filled_the_weak_side_man_nearest_the_rim_sinks():
    """Spec change (2027-01-01, user: "we always need a low man"): with the corner
    lifted the weak side's lowest man fills the role (was nobody); until he has recognized
    it, the sink still covers the rim."""
    state = _wing()
    assert [d.id for d in low_men(state)] == ["away-3"]
    d = sinker(state)
    assert d is not None and d.assignment in ("home-3", "home-5")
    after = sink_low_man(state)
    assert _depth(after, d.id) < _depth(state, d.id)
    # in along his own line to the rim: on the rim side of his spot, not off toward the ball
    assert after.player(d.id).target.distance_to(d.target) \
        == pytest.approx(_depth(state, d.id) - _depth(after, d.id), abs=1e-6)


def test_he_sinks_only_as_deep_as_the_ball_needs():
    """Spec (2026-12-25): 14 and 20 ft, was 16 and 22; at 22 the weak-side sag
    (defense.WEAK_SAG) already has him deep enough, so he need not sink."""
    near, far = _wing(14.0), _wing(20.0)
    dn, df = sinker(near), sinker(far)
    assert _depth(sink_low_man(near), dn.id) < _depth(sink_low_man(far), df.id)
    assert reach_depth(near, dn) < reach_depth(far, df)


def test_no_sink_with_the_ball_far_out():
    assert sinker(_wing(30.0)) is None


def test_no_sink_when_a_low_man_is_home():
    state = _wing(corner_up=False)
    assert [d.id for d in low_men(state)] == ["away-5"]
    assert sinker(state) is None


def test_the_next_man_sinks_when_the_sinker_is_pulled_away():
    state = _wing()
    first = sinker(state)
    pulled = replace(state, helping=Helping(holder="home-2", since=0, helper=first.id))
    second = sinker(pulled)
    assert second is not None and second.id != first.id


def test_behind_a_closeout_the_next_sinker_waits_out_his_reaction():
    """User, 2026-12-31: "yes, zone and low man close out by the same read". The chain
    behind a closer backfills by skill: while a teammate closes out, nobody sinks who has
    not yet had his reaction time since it began; an aware one goes sooner."""
    def closing(awareness):
        state = _wing()
        sinks = sinker(state).id
        closer = next(d for d in state.team(Team.AWAY)
                      if d.id != sinks and d.assignment != "home-2")

        def set_up(p):
            if p.id == closer.id:
                return replace(p, closing=(p.assignment, state.tick))
            if p.id == sinks and awareness is not None:
                return replace(p, profile=replace(p.profile, awareness=awareness))
            return p

        return replace(state, players=tuple(set_up(p) for p in state.players))

    def first_tick(awareness):
        state = closing(awareness)
        return next(k for k in range(60)
                    if sinker(replace(state, tick=state.tick + k)) is not None)

    assert sinker(closing(None)) is None
    assert first_tick(0.7) < first_tick(0.1)


def test_an_aware_sinker_gets_to_his_reach_and_an_unaware_one_falls_short():
    """Same man, same floor: the aware one stands where he meets the drive in time;
    the unaware one hugs his man and is still outside it."""
    def sunk(awareness):
        state = _wing(18.0)
        d = sinker(state)
        state = replace(state, players=tuple(
            replace(p, profile=replace(p.profile, awareness=awareness)) if p.id == d.id else p
            for p in state.players))
        d = state.player(d.id)
        return _depth(sink_low_man(state), d.id), reach_depth(state, d)
    depth, reach = sunk(0.9)
    assert depth <= reach + 1e-6
    depth, reach = sunk(0.1)
    assert depth > reach


def test_no_sink_off_a_shooter_under_stay_home_or_in_zone():
    """Spec change (2027-01-01): under stay home a defender off a man he reads as no
    shooter sinks (`stays_home`); was no sink under stay home at all."""
    assert sinker(_wing(help_=Help.STAY_HOME)) is None
    poor = _shooting(_wing(help_=Help.STAY_HOME), "home-5", 0.2)
    assert sinker(poor) is not None and sinker(poor).assignment == "home-5"
    state = _wing()
    assert sinker(replace(state, calls=state.calls.set(Team.AWAY, Scheme.ZONE_2_3))) is None


def test_the_defender_denying_his_man_does_not_sink():
    state = _wing()
    first = sinker(state)
    slot = int(first.assignment.split("-")[1])
    denying = replace(state, calls=state.calls.set_deny(Team.AWAY, slot))
    assert sinker(denying) is None or sinker(denying).id != first.id
