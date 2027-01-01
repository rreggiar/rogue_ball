import math
import random
from dataclasses import replace

import pytest

from rogue_ball.court import CORNER_THREE_DISTANCE, THREE_POINT_RADIUS, Point
from rogue_ball.sim.commands import Pass, SetDefense, SetPressure
from rogue_ball.sim.defense import (
    GUARD_DISTANCE,
    HELP_DEPTH,
    NORMAL_PRESSURE,
    TIGHTEST,
    ZONE_PICKUP_DEPTH,
    ball_threat,
    defender_pressure,
    goal_side,
    help_depth,
    help_sense,
    man_target,
    man_targets,
    zone_2_3_targets,
    zone_areas,
    zone_give,
    zone_home,
    zone_reach,
)
from rogue_ball.sim.lowman import low_men, low_spot
from rogue_ball.sim.possession import change_possession
from rogue_ball.sim.setup import five_out_vs_man
from rogue_ball.sim.stall import STALL_FROM
from rogue_ball.sim.state import BallHeld, BallInFlight, Help, Pressure, Scheme, Team
from rogue_ball.sim.step import step

STALL_FROM_TICKS = round(STALL_FROM * 20) - 2  # the pass's flight and catch, then short of it


def settle(state, commands, ticks=120):
    rng = random.Random(0)
    state = step(state, commands, rng).state
    for _ in range(ticks):
        state = step(state, [], rng).state
    return state


def test_settled_setup_does_not_drift():
    """Nobody moves but the corners' defenders, two passes away, who slide from their man
    spots into their low spots (sim/lowman.py), and the ball's defender, who presses up
    on a holder standing on it (spec 2026-12-28, sim/stall.py: he had stood off him for
    good)."""
    state = five_out_vs_man()
    low = {d.id for d in low_men(state)}
    assert low == {"away-4", "away-5"}
    after = settle(state, [])
    for before, now in zip(state.players, after.players):
        if before.id in low:
            spot = low_spot(state, state.player(before.assignment))
            assert now.position.distance_to(spot) < before.position.distance_to(spot)
        elif before.id == "away-1":
            holder = after.player("home-1").position
            assert now.position.distance_to(holder) < before.position.distance_to(holder)
        elif before.id == "home-1":  # bodied a few inches by his man pressing up
            assert now.position.distance_to(before.position) < 0.25
        else:  # the wings' men shade with the ball's few inches
            assert now.position.distance_to(before.position) == pytest.approx(0, abs=0.05)


def test_on_ball_defender_follows_the_ball():
    """Goal side of the catch, then, once the catcher has stood past the stall count
    (sim/stall.py), as tight as full pressure, up against him (bodies keep them a little
    farther apart: sim/contact.py) (spec 2026-12-28: he had stayed at GUARD_DISTANCE for
    good)."""
    state = settle(five_out_vs_man(), [Pass("home-1", "home-2")], ticks=STALL_FROM_TICKS)
    assert state.ball.holder == "home-2"
    holder, defender = state.player("home-2"), state.player("away-2")
    assert defender.position == goal_side(holder.position, state.basket, GUARD_DISTANCE)
    state = settle(state, [])
    holder, defender = state.player("home-2"), state.player("away-2")
    assert defender.position.distance_to(holder.position) < TIGHTEST + 0.5


def test_far_side_defender_sags_toward_ball():
    start = five_out_vs_man()
    state = settle(start, [Pass("home-1", "home-2")])  # ball to the y=42 wing
    ball = state.player("home-2").position
    man = state.player("home-5").position  # opposite corner, y=2
    defender = state.player("away-5")
    straight_up = goal_side(man, state.basket, GUARD_DISTANCE)
    assert defender.position.distance_to(ball) < straight_up.distance_to(ball) - 5
    # two passes away he has left his man for the help line (spec 2026-12-25: was "moved
    # over 3 ft from his start", which the deeper weak-side sag already sits near)
    assert defender.position.distance_to(man) > 4 * GUARD_DISTANCE


def test_sag_is_capped():
    s = five_out_vs_man()
    far = man_target(s.player("home-5").position, s.player("home-4").position, s.basket)
    base = goal_side(s.player("home-5").position, s.basket, GUARD_DISTANCE)
    ball = s.player("home-4").position
    assert far.distance_to(base) <= 0.4 * base.distance_to(ball) + 1e-9


def test_sagging_never_gives_up_goal_side():
    """A man deeper than the ball (a wing running his lane ahead of it, a dunker): help
    pulls his defender over, never out past where guarding him straight up would stand."""
    s = five_out_vs_man()
    rim = s.basket
    toward_half = 1.0 if rim.x < 47 else -1.0
    man = Point(rim.x + 6.0 * toward_half, rim.y + 8.0)
    ball = Point(rim.x + 40.0 * toward_half, rim.y - 10.0)
    spot = man_target(man, ball, rim, pressure=0.0)
    assert spot.distance_to(rim) <= goal_side(man, rim, GUARD_DISTANCE).distance_to(rim) + 1e-9
    assert spot.distance_to(ball) < goal_side(man, rim, GUARD_DISTANCE).distance_to(ball)  # still helps


def test_both_teams_start_in_man():
    state = five_out_vs_man()
    assert state.calls[Team.HOME] is Scheme.MAN
    assert state.calls[Team.AWAY] is Scheme.MAN


def test_defense_call_switches_and_survives_new_possession():
    state = five_out_vs_man()
    result = step(state, [SetDefense(Team.AWAY, Scheme.ZONE_2_3)], random.Random(0))
    (event,) = result.events
    assert (event.kind, event.team, event.scheme) == ("DefenseSet", "away", "2-3 zone")
    assert result.state.calls[Team.AWAY] is Scheme.ZONE_2_3
    assert result.state.calls[Team.HOME] is Scheme.MAN
    later = change_possession(result.state, Team.AWAY, "away-1")
    assert later.calls[Team.AWAY] is Scheme.ZONE_2_3


def zone_settled(commands=(), ticks=120):
    state = settle(five_out_vs_man(), [SetDefense(Team.AWAY, Scheme.ZONE_2_3)], ticks)
    return settle(state, list(commands), ticks) if commands else state


def test_zone_steps_one_defender_out_and_packs_the_rest():
    state = zone_settled()
    handler = state.player("home-1").position
    gaps = sorted(d.position.distance_to(handler) for d in state.team(Team.AWAY))
    assert gaps[0] <= 4.0
    on_ball = min(state.team(Team.AWAY), key=lambda d: d.position.distance_to(handler))
    others = [d for d in state.team(Team.AWAY) if d.id != on_ball.id]
    assert all(d.position.distance_to(state.basket) < 18.0 for d in others)


def test_zone_waits_for_a_ball_still_in_the_backcourt():
    """Nobody steps out to pick the ball up 70 ft from the rim: the zone meets it inside
    its pickup depth."""
    state = five_out_vs_man()
    far = replace(state, players=tuple(replace(p, position=Point(75.0, 25.0)) if p.id == "home-1"
                                       else p for p in state.players))
    targets = zone_2_3_targets(far, far.team(Team.AWAY))
    assert all(t.distance_to(far.basket) <= ZONE_PICKUP_DEPTH for t in targets.values())


def test_a_zone_defender_held_on_a_screen_does_not_take_the_ball():
    """The ball 9 ft out in the middle is the centre's to meet; with the centre held on a
    screen (Spain's back screen), the next nearest steps up instead of nobody."""
    state = five_out_vs_man()
    ball = Point(state.basket.x + 9.0, state.basket.y)
    moved = {"home-1": replace(state.player("home-1"), position=ball)}
    state = replace(state, players=tuple(moved.get(p.id, p) for p in state.players))
    meet = goal_side(ball, state.basket, GUARD_DISTANCE)
    assert zone_2_3_targets(state, state.team(Team.AWAY))["away-5"] == meet
    held = replace(state.player("away-5"), held_until=state.tick + 16)
    state = replace(state, players=tuple(held if p.id == "away-5" else p for p in state.players))
    targets = zone_2_3_targets(state, state.team(Team.AWAY))
    assert targets["away-5"] != meet
    assert meet in targets.values()


def _ball_at(state, at):
    return replace(state, players=tuple(replace(p, position=at) if p.id == "home-1" else p
                                        for p in state.players))


def test_zone_back_line_stays_home_with_the_ball_up_top():
    """With the ball 25 ft out at the top, the back three hold their depth (the centre at
    the rim, the forwards at the blocks) instead of sliding up to the free-throw line
    (user log spacing.jsonl, 2026-12-21)."""
    state = five_out_vs_man()
    rim = state.basket
    targets = zone_2_3_targets(_ball_at(state, Point(rim.x + 25.0, rim.y)), state.team(Team.AWAY))
    assert all(targets[f"away-{n}"].distance_to(rim) <= 11.0 for n in (3, 4, 5))
    assert targets["away-5"].distance_to(rim) <= 5.0


def test_zone_back_side_forward_drops_to_the_rim_with_the_ball_on_a_wing():
    state = five_out_vs_man()
    rim = state.basket
    wing = Point(rim.x + 15.0, rim.y + 20.0)
    targets = zone_2_3_targets(_ball_at(state, wing), state.team(Team.AWAY))
    back_side = min((targets["away-3"], targets["away-4"]), key=lambda t: t.y)
    assert back_side.distance_to(rim) <= 5.0
    assert targets["away-5"].y > rim.y  # the centre slides to the ball side


def _zone_calls(state, pressure=Pressure.NORMAL, help_=Help.NORMAL):
    return replace(state, calls=state.calls.set_pressure(Team.AWAY, pressure).set_help(Team.AWAY, help_))


def test_a_packed_zone_sits_tighter_and_a_pressed_one_extends():
    """Spec, 2027-01-01 (user, "fix it": the zone read no call): pack pulls the guards in
    from the arc and the forwards in toward the lane; press extends both toward the
    shooters. Each holds his gap to them as a man defender's guard distance does.
    Amended 2027-01-01 (user: a pressed 2-3 extends "up to the arc for now"): pressed,
    the guards' spots are on the three-point line and the forwards' at the corners."""
    state = five_out_vs_man()
    rim = state.basket
    ball = Point(rim.x + 25.0, rim.y)
    spots = {p: zone_home(_zone_calls(state, p), state.team(Team.AWAY), ball)
             for p in (Pressure.PACK, Pressure.NORMAL, Pressure.PRESS)}
    depth = [spots[p]["away-1"].distance_to(rim) for p in spots]
    width = [abs(spots[p]["away-4"].y - rim.y) for p in spots]
    assert depth == sorted(depth) and depth[0] < depth[2]
    assert width == sorted(width) and width[0] < width[2]
    pressed = _zone_calls(state, Pressure.PRESS)
    give = zone_give(pressed, pressed.player("away-1"), None)
    assert math.hypot(*zone_reach(1, give)) == pytest.approx(THREE_POINT_RADIUS)
    assert abs(zone_reach(4, give)[1]) == pytest.approx(CORNER_THREE_DISTANCE)


def test_a_loaded_zone_shifts_harder_to_the_ball_than_one_staying_home():
    state = five_out_vs_man()
    rim = state.basket
    wing = Point(rim.x + 15.0, rim.y + 20.0)
    shift = [zone_home(_zone_calls(state, help_=h), state.team(Team.AWAY), wing)["away-5"].y - rim.y
             for h in (Help.STAY_HOME, Help.NORMAL, Help.LOAD)]
    assert 0.0 < shift[0] < shift[1] < shift[2]


def test_a_zone_sags_off_a_poor_shooter_in_its_area_by_how_well_it_reads_him():
    """The guard plays off the man in his area by the three he reads him with
    (sim/defense.py `shot_read`; spec 2027-01-01: was the true `shot_rating`): deeper
    off a poor shooter, up on a good one. An unaware one sees less of the difference."""
    state = five_out_vs_man()
    rim = state.basket
    ball = Point(rim.x + 25.0, rim.y)
    man = zone_areas(state, zone_home(state, state.team(Team.AWAY), ball))["away-1"]

    def depth(three, awareness):
        def set_up(p):
            if p.id == man.id:
                p = replace(p, profile=replace(p.profile, three=three))
            if p.id == "away-1":
                p = replace(p, profile=replace(p.profile, awareness=awareness))
            return p
        s = replace(state, players=tuple(set_up(p) for p in state.players))
        return zone_home(s, s.team(Team.AWAY), ball)["away-1"].distance_to(rim)

    assert depth(0.3, 0.5) < depth(0.5, 0.5) < depth(0.7, 0.5)
    assert depth(0.7, 0.2) - depth(0.3, 0.2) < depth(0.7, 0.8) - depth(0.3, 0.8)


def test_zone_closes_out_to_the_corner():
    state = zone_settled([Pass("home-1", "home-2")])
    state = settle(state, [Pass("home-2", "home-4")])
    corner = state.player("home-4").position
    # spec (2026-12-31): the zone closes out by the read (sim/closeout.py); stopping short
    # he is at arm's length off the catch (an average build's 3.5 ft arm and the shooter's
    # 1 ft body: 4.5 ft), so within 5 ft, not 4.
    assert min(d.position.distance_to(corner) for d in state.team(Team.AWAY)) <= 5.0


def test_switching_back_to_man_rematches():
    state = settle(zone_settled(), [SetDefense(Team.AWAY, Scheme.MAN)])
    for d in state.team(Team.AWAY):
        man = state.player(d.assignment).position
        # a corner's low man sits on his low spot, 17.2 ft off him. Spec change
        # (2027-01-01: the low man holds the role once recognized), was < 17.0 at 16.1 ft
        assert d.position.distance_to(man) < 18.0


def test_pressure_shapes_the_man_target():
    rim, ball, man = Point(5.25, 25.0), Point(30.25, 25.0), Point(22.6, 42.3)
    normal = man_target(man, ball, rim)
    assert man_target(man, ball, rim, NORMAL_PRESSURE) == normal
    pack, press = man_target(man, ball, rim, 0.2), man_target(man, ball, rim, 0.85)
    assert press.distance_to(man) < normal.distance_to(man) < pack.distance_to(man)
    assert press.distance_to(rim) > normal.distance_to(rim) > pack.distance_to(rim)
    # denying: on the ball side of his man
    assert press.distance_to(ball) < man.distance_to(ball)


def test_pressure_call_is_kept_across_possessions_and_moves_defenders():
    state, rng = five_out_vs_man(), random.Random(0)
    result = step(state, [SetPressure(Team.AWAY, Pressure.PRESS)], rng)
    assert [e.kind for e in result.events] == ["PressureSet"]
    pressed = result.state
    assert pressed.calls.pressure(Team.AWAY) is Pressure.PRESS
    assert pressed.calls.pressure(Team.HOME) is Pressure.NORMAL
    assert change_possession(pressed, Team.HOME, "home-1").calls.pressure(Team.AWAY) is Pressure.PRESS
    wing = pressed.player("away-2")
    assert defender_pressure(pressed, wing) == 0.85
    gambler = replace(wing, profile=replace(wing.profile, discipline=0.0))
    assert defender_pressure(pressed, gambler) == 1.0  # clamped
    normal = step(state, [], random.Random(0)).state
    assert pressed.player("away-2").target.distance_to(pressed.player("home-2").position) < \
        normal.player("away-2").target.distance_to(normal.player("home-2").position)


def test_the_denier_plays_full_pressure_in_the_passing_lane():
    """Denied, the 2's defender plays at full pressure whatever the team call: off the
    ball he stands nearer the line from the ball to his man than he does by default."""
    from rogue_ball.sim.defense import defender_pressure, man_targets
    from rogue_ball.sim.state import Pressure

    state = five_out_vs_man()
    state = replace(state, calls=state.calls.set_pressure(Team.AWAY, Pressure.PACK))
    d = next(p for p in state.team(Team.AWAY) if p.assignment == "home-2")
    denied = replace(state, calls=state.calls.set_deny(Team.AWAY, 2))
    assert defender_pressure(denied, d) == 1.0
    assert defender_pressure(state, d) < 0.5
    man, ball = state.player("home-2").position, state.player("home-1").position

    def off_lane(s):
        t = man_targets(s, (d,))[d.id]
        return abs((ball.x - man.x) * (t.y - man.y) - (ball.y - man.y) * (t.x - man.x)) \
            / man.distance_to(ball)

    assert off_lane(denied) < off_lane(state)


def test_the_weak_side_sags_deeper_and_the_strong_side_stays_home():
    """User (2026-12-24): help from two passes away. Ball on the right wing: the left
    corner's defender sags deeper than his call and awareness alone would have him; the
    right corner's (one pass away) does not; under stay home neither does."""
    state = replace(five_out_vs_man(), ball=BallHeld("home-3"))
    weak = next(d for d in state.players if d.assignment == "home-4")
    strong = next(d for d in state.players if d.assignment == "home-5")
    base = HELP_DEPTH[Help.NORMAL] * help_sense(weak)
    assert help_depth(state, weak) > 1.5 * base
    assert help_depth(state, strong) == pytest.approx(HELP_DEPTH[Help.NORMAL] * help_sense(strong))
    home = replace(state, calls=state.calls.set_help(Team.AWAY, Help.STAY_HOME))
    assert help_depth(home, weak) == pytest.approx(HELP_DEPTH[Help.STAY_HOME] * help_sense(weak))


@pytest.mark.parametrize("transition", [True, False])
def test_a_pass_to_his_man_is_met_at_the_catch_not_past_it(transition):
    """User log eyes.jsonl 8534: a pass in the break to away-2 sprinting for the corner.
    home-1 read his man a second down his lane, ran past the catch toward the baseline,
    and could not turn back: a 14 ft open three. A pass to his man is met where it is
    caught, in the break and in the half court; where his man was running is no longer
    his problem."""
    state = five_out_vs_man(Team.AWAY)  # away attacks the rim at (88.75, 25)
    man_id, d_id, passer_id = "away-2", "home-2", "away-1"
    start, catch = Point(60.5, 14.0), Point(68.1, 9.3)
    players = []
    for p in state.players:
        if p.id == man_id:
            p = replace(p, position=Point(64.9, 10.9), velocity=Point(16.5, -8.0),
                        target=Point(71.4, 7.7))
        elif p.id == d_id:
            p = replace(p, position=Point(71.2, 10.6), man_seen=Point(64.9, 10.9),
                        unseen_ticks=0)
        elif p.id == passer_id:
            p = replace(p, position=Point(49.0, 19.1))
        players.append(p)
    ball = BallInFlight(passer_id, man_id, start, catch, state.tick - 7, state.tick + 4)
    state = replace(state, players=tuple(players), ball=ball, transition=transition)
    spot = man_targets(state, (state.player(d_id),))[d_id]
    assert spot.distance_to(catch) <= GUARD_DISTANCE + 1.0
    assert spot.distance_to(state.basket) < catch.distance_to(state.basket)  # goal side


def _ball_out_at(state, feet):
    """The holder, home-1, moved straight out from the rim to `feet` from it."""
    spot = Point(state.basket.x + feet, state.basket.y)
    return replace(state, players=tuple(replace(p, position=spot, target=spot)
                                        if p.id == "home-1" else p for p in state.players))


def test_help_waits_for_the_ball_to_come_up():
    """User log latest.jsonl tick 3334 (build 6096fae): the ball 58 ft out, and three
    defenders at 22 ft in the middle, the closest two 0.4 ft apart, while their men stood
    spread 14.7 ft off the middle line. A ball in the backcourt threatens neither a drive nor
    an entry pass, so each plays his man straight up; at the arc they sag as before."""
    rim = Point(5.25, 25.0)
    arc = five_out_vs_man()
    assert arc.basket == rim and ball_threat(arc) == 1.0
    back = _ball_out_at(arc, 65.0)
    assert ball_threat(back) == 0.0
    off_ball = [d for d in arc.players if d.assignment not in (None, "home-1")]
    at_arc = man_targets(arc, tuple(off_ball))
    at_back = man_targets(back, tuple(off_ball))
    for d in off_ball:
        man = arc.player(d.assignment).position
        straight_up = goal_side(man, rim, GUARD_DISTANCE)
        assert at_back[d.id].distance_to(straight_up) == pytest.approx(0.0, abs=1e-6)
        assert at_arc[d.id] == man_target(man, arc.player("home-1").position, rim,
                                          defender_pressure(arc, d), help_depth(arc, d))
    # the corners, far from the ball at the arc, sag off their men there
    for d in off_ball:
        if d.assignment in ("home-4", "home-5"):
            man = arc.player(d.assignment).position
            assert at_arc[d.id].distance_to(goal_side(man, rim, GUARD_DISTANCE)) > 3.0


def test_the_help_loads_as_the_ball_comes_up():
    """Full help within LOAD_TIME of the arc at the holder's speed, none in the backcourt,
    and more the nearer the ball."""
    state = five_out_vs_man()
    loads = [ball_threat(_ball_out_at(state, feet)) for feet in (26.0, 34.0, 40.0, 46.0, 60.0)]
    assert loads[0] == 1.0 and loads[-1] == 0.0
    assert loads == sorted(loads, reverse=True) and 0.0 < loads[2] < 1.0
