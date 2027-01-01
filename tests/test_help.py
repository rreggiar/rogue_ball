import random
from dataclasses import replace

from rogue_ball.court import Point
from rogue_ball.sim.commands import SetHelp
from rogue_ball.sim.driving import drive_target
from rogue_ball.sim.help import (
    backfill_spot,
    help_the_ball,
    in_lane,
    meet_spot,
    rotate_spot,
    run_time,
    zone_backfill,
    zone_spot_read,
)
from rogue_ball.sim.setup import five_out_vs_man
from rogue_ball.sim.state import BallHeld, BallInFlight, Help, Team
from rogue_ball.sim.step import step
from rogue_ball.sim.swaps import swap_back

HZ = 20
DRIVER = Point(30.0, 25.0)
DRIVING = Point(-15.0, 0.0)  # home attacks the rim at x = 5.25
GAPS = {"away-2": Point(18.0, 33.0), "away-3": Point(18.0, 17.0),  # wings sagged to the gaps
        "away-4": Point(5.25, 47.0), "away-5": Point(5.25, 3.0)}  # bigs out of reach, in the corners


def drive(ratings=None, help_call=Help.NORMAL, **moves):
    """Home's 1 drives down the middle from (30, 25); his man, away-1, is beaten behind him
    and frozen. `moves`: other players' positions; `ratings`: id -> profile changes."""
    state = five_out_vs_man()
    spots = {"home-1": DRIVER, "away-1": Point(34.0, 25.0), **moves}
    ratings = ratings or {}

    def place(p):
        p = replace(p, position=spots.get(p.id, p.position),
                    profile=replace(p.profile, **ratings.get(p.id, {})))
        if p.id == "home-1":
            p = replace(p, velocity=DRIVING, target=drive_target(p.position, state.basket))
        if p.id == "away-1":
            p = replace(p, held_until=10_000)
        return p

    state = replace(state, players=tuple(place(p) for p in state.players))
    return replace(state, calls=state.calls.set_help(Team.AWAY, help_call))


def run(state, ticks=20):
    """Help logic only, players standing where they are, for `ticks` ticks."""
    events = []
    for _ in range(ticks):
        state = replace(state, tick=state.tick + 1)
        state, new = help_the_ball(state, HZ)
        events += new
    return state, events


def kinds(events, kind):
    return [e for e in events if e.kind == kind]


def test_a_loose_drive_draws_one_helper_into_his_path_who_keeps_his_man():
    state = drive()
    after, events = run(state)
    (helped,) = kinds(events, "Helped")
    d = after.player(helped.defender)
    assert helped.holder == "home-1" and d.id != "away-1"
    assert d.assignment == state.player(d.id).assignment
    assert after.helping.helper == d.id
    assert in_lane(d.target, DRIVER, state.basket)


def test_a_helper_beaten_too_hands_the_drive_to_the_next_defender():
    state, events = run(drive())
    (first,) = kinds(events, "Helped")
    beaten = replace(state.player(first.defender), held_until=10_000)
    state = replace(state, players=tuple(beaten if p.id == beaten.id else p for p in state.players))
    after, events = run(state)
    (second,) = kinds(events, "Helped")
    assert second.defender not in (first.defender, "away-1")
    assert after.helping.helper == second.defender


def test_the_helper_meets_the_driver_where_he_gets_there_first():
    """A helper beside the lane steps up into it; one farther off meets him deeper."""
    state = drive()
    holder, d = state.player("home-1"), state.player("away-5")
    near = meet_spot(replace(d, position=Point(12.0, 20.0)), holder, state.basket)
    deep = meet_spot(replace(d, position=Point(8.0, 14.0)), holder, state.basket)
    assert near.distance_to(state.basket) > deep.distance_to(state.basket)


def test_a_helper_who_can_no_longer_beat_the_driver_still_gets_in_his_path():
    """Once sent, the helper does not freeze when the drive outruns his meet spot: he goes
    to the path anyway, deep in front of the rim if that is all he can still reach."""
    after, events = run(drive())
    (helped,) = kinds(events, "Helped")
    gone = replace(after, players=tuple(replace(p, position=Point(12.0, 25.0))
                                        if p.id == "home-1" else p for p in after.players))
    assert meet_spot(gone.player(helped.defender), gone.player("home-1"), gone.basket) is None
    steered, _ = run(gone, ticks=1)
    d = steered.player(helped.defender)
    assert d.target != d.position
    assert in_lane(d.target, Point(12.0, 25.0), steered.basket) \
        or d.target.distance_to(steered.basket) <= 4.5


def test_the_defense_helps_off_the_non_shooter():
    def helper(ratings):
        _, events = run(drive(ratings, **GAPS))
        return kinds(events, "Helped")[0].defender

    assert helper({"home-2": {"three": 0.1}, "home-3": {"three": 0.9}}) == "away-2"
    assert helper({"home-2": {"three": 0.9}, "home-3": {"three": 0.1}}) == "away-3"


def test_stay_home_keeps_them_on_shooters_and_load_up_sends_help_anyway():
    shooters = {f"home-{i}": {"three": 0.8, "mid": 0.8, "finishing": 0.8} for i in range(2, 6)}

    def helped(call):
        return bool(kinds(run(drive(shooters, call, **GAPS))[1], "Helped"))

    assert not helped(Help.STAY_HOME)
    assert helped(Help.LOAD)


def test_an_aware_helper_reacts_sooner():
    def tick_helped(awareness):
        state = drive({"away-2": {"awareness": awareness}},
                      **{**GAPS, "away-3": Point(18.0, 3.0)})  # away-2 the only one in reach
        (helped,) = kinds(run(state)[1], "Helped")
        assert helped.defender == "away-2"
        return helped.tick

    assert tick_helped(0.9) < tick_helped(0.1)


# Spec change (fix/deeper-arc-spots, 2026-12-29): the rotation tests sag the wing's
# defender a step into the gap, from (20.6, 37.8) to (19.0, 37.0). From the 25.5 ft wing
# with the corner at 23.5 ft, his X-out to the corner costs 1.524 s against HELP_BUDGET 1.5
# (main: 1.485), so in this standing fixture nobody rotates; sagged, 1.465. In whole games
# the rotation rate held at 1.5 (96 games, rotations per 100 drives, docs/working_plan.md),
# so the budget stays.
NEAR_WING = {"away-2": Point(19.0, 37.0)}


def test_once_help_has_gone_another_rotates_goal_side_of_the_helpers_man():
    """The big helps off the corner; the wing above him sinks to the corner."""
    after, events = run(drive(**NEAR_WING), 40)
    (helped,), (rotated,) = kinds(events, "Helped"), kinds(events, "Rotated")
    helper = after.player(helped.defender)
    assert rotated.man == helper.assignment
    assert rotated.defender not in (helper.id, "away-1")
    man = after.player(helper.assignment)
    assert after.player(rotated.defender).target == rotate_spot(after, man)
    assert rotated.tick > helped.tick


def test_nobody_rotates_when_the_helpers_man_is_out_of_everyones_reach():
    """The wing helps from the gap: no one can get to his man, deep on the wing, inside the
    budget."""
    far = {"home-2": Point(30.0, 47.0), "home-3": Point(30.0, 3.0)}
    _, events = run(drive(**GAPS, **far), 40)
    assert kinds(events, "Helped") and not kinds(events, "Rotated")


def test_when_the_drive_ends_the_helper_and_rotator_keep_each_others_men():
    state, events = run(drive(**NEAR_WING), 40)
    helper, rotator = state.helping.helper, state.helping.rotator
    his, theirs = state.player(helper).assignment, state.player(rotator).assignment
    # the helper ended up by the rotator's man, the rotator on the helper's man; the drive stops
    spots = {helper: state.player(theirs).position, rotator: state.player(his).position}
    state = replace(state, players=tuple(
        replace(p, position=spots[p.id]) if p.id in spots
        else replace(p, target=p.position) if p.id == "home-1" else p
        for p in state.players))
    state, events = run(state, 1)
    assert kinds(events, "Scrambled")
    assert state.helping is None
    assert state.player(helper).assignment == theirs and state.player(rotator).assignment == his


def test_once_the_rotation_has_gone_another_backfills_between_his_man_and_the_rotators():
    """User, 2026-12-31: "Help should backfill". The big helps off the corner, the wing
    rotates down to the corner, and the other big sinks to split his man and the wing's."""
    after, events = run(drive(**NEAR_WING), 40)
    (rotated,), (backfilled,) = kinds(events, "Rotated"), kinds(events, "Backfilled")
    assert backfilled.man == after.player(rotated.defender).assignment
    assert backfilled.defender not in (rotated.defender, kinds(events, "Helped")[0].defender)
    assert backfilled.tick > rotated.tick
    back = after.player(backfilled.defender)
    assert back.target == backfill_spot(after, back, backfilled.man)


def _backfill_tick(awareness):
    """The wing on the far side backfills (the other big is slow to read it)."""
    ratings = {"away-3": {"awareness": awareness}, "away-5": {"awareness": 0.05}}
    _, events = run(drive(ratings, **NEAR_WING), 40)
    (backfilled,) = kinds(events, "Backfilled")
    assert backfilled.defender == "away-3"
    return backfilled.tick


def test_an_aware_backfill_goes_sooner():
    """The backfill's read starts at the rotation and takes his reaction time."""
    assert _backfill_tick(0.95) < _backfill_tick(0.5) < _backfill_tick(0.3)


def test_an_aware_backfill_splits_where_the_men_are_going():
    """How truly he picks his spot: he reads the men by his awareness (`read_point`), an
    aware one where they are going, an unaware one where they were."""
    state, _ = run(drive(**NEAR_WING), 40)
    man = state.player("away-2").assignment
    state = replace(state, players=tuple(replace(p, velocity=Point(0.0, -10.0)) if p.id == man
                                         else p for p in state.players))
    back = state.player("away-5")
    aware, unaware = (backfill_spot(state, replace(back, profile=replace(back.profile, awareness=a)),
                                    man) for a in (0.95, 0.05))
    assert aware.y < unaware.y


def test_a_kick_out_is_a_race_the_nearest_of_the_chain_closes_out():
    """A kick-out to the rotator's man: the backfill, nearest him at the catch, takes him
    (the X-out); the rotator takes the backfill's man."""
    state, events = run(drive(**NEAR_WING), 40)
    h = state.helping
    target = state.player(h.rotator).assignment
    his = state.player(h.backfill).assignment
    catch = state.player(target).position
    near = Point(catch.x + 2.0, catch.y)
    state = replace(state, players=tuple(replace(p, position=near) if p.id == h.backfill else p
                                         for p in state.players),
                    ball=BallInFlight("home-1", target, DRIVER, catch, state.tick, state.tick + 5))
    state, events = run(state, 1)
    assert state.helping is None
    assert state.player(h.backfill).assignment == target
    assert his in {state.player(h.rotator).assignment, state.player(h.helper).assignment}


def test_a_defender_behind_the_play_cannot_help():
    behind = {p: Point(40.0, y) for p, y in
              (("away-2", 40.0), ("away-3", 10.0), ("away-4", 45.0), ("away-5", 5.0))}
    assert not kinds(run(drive(**behind))[1], "Helped")


def test_no_help_while_his_own_man_is_still_in_front():
    after, events = run(drive(**{"away-1": Point(26.0, 25.0)}))
    assert after.helping is None and not events


def test_no_help_when_the_handler_is_not_driving():
    state = drive()
    walking = replace(state, players=tuple(replace(p, target=Point(12.0, 20.0)) if p.id == "home-1"
                                           else p for p in state.players))
    assert run(walking)[0].helping is None


def test_a_defender_already_in_the_drivers_path_is_the_one_who_helps():
    """A drop big waiting in the paint is the cheapest help: he is sent, and held, in front
    of the driver rather than left to drift back to his man."""
    after, events = run(drive(**{"away-5": Point(12.0, 25.5)}))
    (helped,) = kinds(events, "Helped")
    assert helped.defender == "away-5"
    assert in_lane(after.player("away-5").target, DRIVER, after.basket)


def test_a_drive_nobody_has_picked_up_yet_draws_help():
    """Early in a break nobody may guard the ball: a drive at the rim past nobody is
    beaten all the same, and draws help."""
    state = drive()
    loose = replace(state, players=tuple(replace(p, assignment=None) if p.id == "away-1" else p
                                         for p in state.players))
    assert run(loose)[0].helping is not None


def test_no_swap_backs_while_help_is_on():
    crossed = {"away-2": "home-5", "away-5": "home-2"}
    state, _ = run(drive(**GAPS))
    state = replace(state, players=tuple(replace(p, assignment=crossed[p.id]) if p.id in crossed
                                         else p for p in state.players))
    rng = random.Random(0)
    assert not any(swap_back(state, rng, HZ)[1] for _ in range(200))


def test_the_help_call_is_a_command():
    state = five_out_vs_man()
    result = step(state, [SetHelp(Team.AWAY, Help.STAY_HOME)], random.Random(0))
    assert result.state.calls.help(Team.AWAY) is Help.STAY_HOME
    assert [e.kind for e in result.events] == ["HelpSet"]


def test_the_denier_never_helps_or_rotates():
    """Away denies the man whose defender would help: someone else helps, and he stays on
    his man through the rotation too."""
    _, events = run(drive(), 40)
    (helped,) = kinds(events, "Helped")
    state = drive()
    man = state.player(helped.defender).assignment
    state = replace(state, calls=state.calls.set_deny(Team.AWAY, int(man.rsplit("-", 1)[1])))
    _, events = run(state, 40)
    assert all(e.defender != helped.defender
               for e in kinds(events, "Helped") + kinds(events, "Rotated"))


def test_a_steered_run_that_passes_the_rim_draws_help():
    """User log keypress02.jsonl, 2026-12-24: help never saw ten steered drives to dunks,
    as a steered handler runs to the lines, not to the drive's stop. A run past the rim on
    its way to the baseline is a drive at it."""
    state = drive()
    past = replace(state, players=tuple(replace(p, target=Point(1.0, 22.0)) if p.id == "home-1"
                                        else p for p in state.players))
    assert run(past)[0].helping is not None



def test_a_handler_penetrating_inside_the_arc_draws_help_whatever_his_line():
    """User logs refs, refspbp and refspbp02, 2026-12-27: steered down the side of the lane
    or across the free-throw line, the handler turned in at the rim before help read a
    drive. Inside the arc and coming at the rim fast, he is driving, whatever his target;
    standing there, going across or away, or outside the arc, he is not."""
    def moving(at, velocity):
        state = drive(**{"home-1": at, "away-1": Point(at.x + 4.0, at.y + 2.0)})
        return replace(state, players=tuple(
            replace(p, target=Point(1.0, 40.0), velocity=velocity) if p.id == "home-1"
            else p for p in state.players))

    assert run(moving(Point(20.0, 35.0), Point(-15.0, 0.0)))[0].helping is not None
    assert run(moving(Point(18.0, 8.0), Point(0.0, 15.0)))[0].helping is not None
    assert run(moving(Point(20.0, 35.0), Point(0.0, 0.0)))[0].helping is None
    assert run(moving(Point(20.0, 35.0), Point(0.0, 15.0)))[0].helping is None
    assert run(moving(Point(30.0, 35.0), Point(-15.0, 0.0)))[0].helping is None


def test_a_steered_run_down_the_lane_line_draws_help_from_outside_the_arc():
    """User log refspbp02.jsonl, 2026-12-27: steered toward the baseline down the side of
    the lane, from outside the arc, the handler turned in at the rim before help read a
    drive. A run down the side of the lane is a drive; one along the far wing, or back up
    the lane line, is not."""
    def steered(at, to):
        state = drive(**{"home-1": at, "away-1": Point(at.x + 4.0, at.y + 2.0)})
        return replace(state, players=tuple(replace(p, target=to) if p.id == "home-1"
                                            else p for p in state.players))

    assert run(steered(Point(27.0, 35.5), Point(1.0, 35.5)))[0].helping is not None
    assert run(steered(Point(25.0, 45.0), Point(1.0, 45.0)))[0].helping is None
    assert run(steered(Point(12.0, 35.0), Point(40.0, 35.0)))[0].helping is None


SIDE = {"home-1": Point(24.0, 39.0), "away-1": Point(28.0, 41.0),  # a drive from the left wing
        "home-2": Point(32.0, 47.0), "away-2": Point(31.0, 45.5),
        "home-3": Point(32.0, 3.0), "away-3": Point(31.0, 4.5),
        "home-4": Point(5.25, 47.0), "away-4": Point(8.0, 40.0),  # strong corner, sagged
        "home-5": Point(5.25, 3.0), "away-5": Point(8.0, 14.0)}  # weak corner, sagged


def test_normal_help_comes_from_the_weak_side_and_load_up_takes_the_strong_corner():
    """The strong-corner man is nearer the drive, but the kick to his man is one short pass;
    the weak corner is a skip across the floor (`exposure.exposure`)."""
    _, events = run(drive(help_call=Help.NORMAL, **SIDE), 40)
    assert [e.defender for e in kinds(events, "Helped")] == ["away-5"]
    _, events = run(drive(help_call=Help.LOAD, **SIDE), 40)
    assert [e.defender for e in kinds(events, "Helped")] == ["away-4"]


def test_a_quick_strong_side_man_does_not_jump_ahead_of_the_weak_side_help():
    """Sim trace, 2026-12-25: help went to whoever reacted first, so the strong side jumped
    in while the weak-side help was still reacting. A sharper reader in the strong corner,
    a slower one in the weak corner: the weak corner still helps. Far slower, and he can
    no longer get ahead of the drive, so the strong corner goes."""
    ratings = {"away-4": {"awareness": 0.6}, "away-5": {"awareness": 0.4}}
    _, events = run(drive(ratings=ratings, help_call=Help.NORMAL, **SIDE), 40)
    assert [e.defender for e in kinds(events, "Helped")] == ["away-5"]
    ratings = {"away-4": {"awareness": 1.0}, "away-5": {"awareness": 0.0}}
    _, events = run(drive(ratings=ratings, help_call=Help.NORMAL, **SIDE), 40)
    assert [e.defender for e in kinds(events, "Helped")] == ["away-4"]


DUNKER_SPOT = {"home-5": Point(8.0, 33.0), "away-5": Point(9.0, 31.0),
               "home-2": Point(30.0, 47.0), "away-2": Point(29.0, 46.0),
               "home-3": Point(30.0, 3.0), "away-3": Point(29.0, 4.0)}


def test_the_dunker_spot_man_s_defender_helps_only_with_a_rotation_behind_him():
    """User log cutfix.jsonl, 2026-12-24, tick 4488: the dunker spot left with nobody
    behind is a dump-off dunk. Load up sends him anyway."""
    alone = {**DUNKER_SPOT, "home-4": Point(5.25, 3.0), "away-4": Point(5.25, 4.0)}
    _, events = run(drive(help_call=Help.NORMAL, **alone), 40)
    assert kinds(events, "Helped") == []
    _, events = run(drive(help_call=Help.LOAD, **alone), 40)
    assert [e.defender for e in kinds(events, "Helped")] == ["away-5"]
    behind = {**DUNKER_SPOT, "home-4": Point(5.25, 49.0), "away-4": Point(6.0, 38.0)}
    _, events = run(drive(help_call=Help.NORMAL, **behind), 40)
    assert [e.defender for e in kinds(events, "Helped")] == ["away-5"]
    assert [e.defender for e in kinds(events, "Rotated")] == ["away-4"]


def test_a_man_with_the_ball_at_the_rim_draws_the_defender_beside_him():
    """Inside the deepest help spot there is no path left to meet him on: the help goes at
    him. A defender beside a man who has it at the rim does not walk back to his own man
    while he scores (sim game trace, 2026-12-26)."""
    state = drive(**{"home-1": Point(9.0, 25.0), "away-1": Point(14.0, 25.0),
                     "away-5": Point(9.0, 29.0)})
    after, events = run(state)
    (helped,) = kinds(events, "Helped")
    assert helped.defender == "away-5"
    assert after.player("away-5").target.distance_to(Point(9.0, 25.0)) < 1.0


def test_a_drive_nobody_can_get_in_front_of_still_draws_a_late_contest_at_the_rim():
    """User log hud.jsonl, 2026-12-27, tick 5381: a quick baseline drive outran every
    helper's meet spot, nobody was sent, and he laid it in at 9 ft. Somebody still goes to
    the rim, a step late, to contest the finish."""
    baseline = {"home-1": Point(9.5, 42.0), "away-1": Point(13.0, 46.0),
                "away-2": Point(20.0, 30.0), "away-3": Point(21.0, 26.0),
                "away-4": Point(10.0, 16.0), "away-5": Point(19.0, 34.0)}
    state = drive(**baseline)
    state = replace(state, players=tuple(
        replace(p, velocity=Point(-4.0, -15.0), target=state.basket) if p.id == "home-1" else p
        for p in state.players))
    holder = state.player("home-1")
    assert all(meet_spot(state.player(d), holder, state.basket, 0.0) is None
               for d in ("away-2", "away-3", "away-4", "away-5"))
    after, events = run(state)
    (helped,) = kinds(events, "Helped")
    d = after.player(helped.defender)
    assert d.target.distance_to(state.basket) <= 4.5


def test_a_helper_running_the_other_way_pays_to_turn():
    """User logs threat03.jsonl 9585 and hudNhelp.jsonl 8127: a helper sent while running
    away from the drive took most of a second to turn. Standing, or running at the spot,
    he runs it at full speed; running away he pays to stop and turn first."""
    d = five_out_vs_man().player("away-2")
    d = replace(d, position=Point(18.0, 33.0))
    spot = Point(10.0, 25.0)
    standing = run_time(replace(d, velocity=Point(0.0, 0.0)), spot)
    away = run_time(replace(d, velocity=Point(0.0, d.max_speed)), spot)
    toward = run_time(replace(d, velocity=Point(-0.7 * d.max_speed, -0.7 * d.max_speed)), spot)
    assert standing == toward == d.position.distance_to(spot) / d.max_speed
    assert away > standing + 0.4


def test_of_two_helpers_the_one_already_turned_the_wrong_way_is_not_sent():
    """Mirror-image gap helpers: the one running away from the drive is passed over."""
    state = drive(**GAPS)
    _, events = run(state)
    (first,) = kinds(events, "Helped")
    other = "away-3" if first.defender == "away-2" else "away-2"
    going = Point(0.0, 15.0) if first.defender == "away-2" else Point(0.0, -15.0)  # away from the lane
    state = replace(state, players=tuple(replace(p, velocity=going) if p.id == first.defender else p
                                         for p in state.players))
    _, events = run(state)
    assert [e.defender for e in kinds(events, "Helped")] == [other]


def _zone_closing(awareness=None):
    """Away in a settled 2-3 zone; home-4's zone closer (`closer_for`) starts closing out
    on him in the corner. `awareness`: the centre's (away-5), if given."""
    import random as _random

    from rogue_ball.sim.closeout import closer_for
    from rogue_ball.sim.commands import SetDefense
    from rogue_ball.sim.defense import update_defense_targets
    from rogue_ball.sim.state import Scheme

    rng = _random.Random(0)
    state = step(five_out_vs_man(), [SetDefense(Team.AWAY, Scheme.ZONE_2_3)], rng).state
    for _ in range(120):
        state = step(state, [], rng).state
    closer = closer_for(state, "home-4", state.player("home-4").position)

    def set_up(p):
        if p.id == closer:
            p = replace(p, closing=("home-4", state.tick))
        if p.id == "away-5" and awareness is not None:
            p = replace(p, profile=replace(p.profile, awareness=awareness))
        return p

    state = replace(state, players=tuple(set_up(p) for p in state.players))
    return update_defense_targets(state), closer


def _zone_backfill_tick(awareness):
    state, _ = _zone_closing(awareness)
    for k in range(40):
        after = zone_backfill(replace(state, tick=state.tick + k), HZ)
        if after.player("away-5").target != state.player("away-5").target:
            return k
    return None


def test_the_zone_backfills_behind_its_closer():
    """User, 2026-12-31: "yes, zone and low man close out by the same read". The forward
    steps out to the corner; once the centre has read it he splits his spot and the
    forward's, as he reads the ball's man."""
    state, closer = _zone_closing()
    assert zone_backfill(state, HZ) == state  # still reacting
    later = replace(state, tick=state.tick + 20)
    after = zone_backfill(later, HZ)
    back = after.player("away-5")
    assert back.target == zone_spot_read(later, later.player("away-5"), later.player(closer),
                                         later.player("home-4"))
    assert [p.id for p, q in zip(later.players, after.players) if p.target != q.target] == ["away-5"]


def test_an_aware_zone_backfill_goes_sooner():
    assert _zone_backfill_tick(0.95) < _zone_backfill_tick(0.5) < _zone_backfill_tick(0.2)


def test_a_look_is_priced_against_the_zones_backfill_and_its_closers_read():
    """Spec, 2026-12-31 (feature/closeout-pricing): the computer prices a look against the
    sim's own defense (sim/autopilot.py `defended`), so against the zone's closeout as its
    closer reads it and the backfill behind him once he has read it, not the zone
    standing in its shape."""
    from rogue_ball.sim.autopilot import defended
    from rogue_ball.sim.defense import FLY, SHORT, update_defense_targets

    state, closer = _zone_closing()
    shooter = state.player("home-4")
    look = defended(state, shooter, shooter.position, 1.0)
    assert look.player(closer).closeout in (SHORT, FLY)
    read = replace(state, tick=state.tick + HZ, ball=BallHeld("home-4", caught=state.tick),
                   players=tuple(replace(p, closing=look.player(p.id).closing,
                                         closeout=look.player(p.id).closeout)
                                 for p in state.players))
    shape = update_defense_targets(read)
    filled = zone_backfill(shape, HZ)
    backs = [p.id for p, q in zip(shape.players, filled.players) if p.target != q.target]
    assert len(backs) == 1
    assert look.player(backs[0]).target == filled.player(backs[0]).target


def test_an_aware_helper_leaves_on_his_read_of_the_drive_before_the_beat():
    """User, 2027-01-01: help leaves "On the read". The handler is a step from beating his
    man: an aware helper reads the drive's line and speed past him and goes; an average
    one waits for the beat itself."""
    def helped(awareness):
        state = drive({"away-2": {"awareness": awareness}},
                      **{**GAPS, "away-3": Point(18.0, 3.0), "away-1": Point(29.2, 25.0)})
        return [e.defender for e in kinds(run(state)[1], "Helped")]

    assert helped(0.9) == ["away-2"]
    assert helped(0.5) == []
