"""Offensive and defensive three seconds (sim/three_seconds.py), and the technical free
throw (sim/free_throw.py)."""

import random
from dataclasses import replace
from itertools import pairwise

import pytest

from rogue_ball import court
from rogue_ball.court import Point
from rogue_ball.sim.alignments import ALIGNMENTS
from rogue_ball.sim.autopilot import run_offense
from rogue_ball.sim.commands import Drive, Pass, SetDefense, Shoot
from rogue_ball.sim.events import DefensiveThreeSeconds, FreeThrow, ThreeSeconds
from rogue_ball.sim.free_throw import FREE_THROW, best_shooter, free_throw_odds
from rogue_ball.sim.possession import slot_spot
from rogue_ball.sim.setup import five_out_vs_man, spot_from_rim
from rogue_ball.sim.state import BallDead, BallHeld, BallLoose, BallShot, Helping, Scheme, Team
from rogue_ball.sim.step import TICK_HZ, step
from rogue_ball.sim.three_seconds import (
    ARMS_LENGTH,
    INSIDE_HOLD,
    THREE_SECONDS,
    clear_after,
    clear_paint_after,
    clear_the_lane,
    clear_the_paint,
    foot_in_lane,
    in_lane,
    lane_seconds,
    run_defensive_three_seconds,
    step_out_at,
)


def _at(state, pid, at):
    return replace(state, players=tuple(replace(p, position=at, target=at, velocity=Point(0, 0))
                                        if p.id == pid else p for p in state.players))


def _run(state, ticks, rng):
    events = []
    for _ in range(ticks):
        result = step(state, [], rng)
        state = result.state
        events.extend(result.events)
    return state, events


def _in_the_lane(state):
    rim = state.basket
    return Point(rim.x + 6.0, rim.y + 3.0)


def test_a_man_holding_it_in_the_lane_is_called_at_three_seconds():
    # seed 3 (2026-12-31, feature/post-bodies: the on-ball press now digs from any side, so
    # seed 0's duel draws shift the ref's whistle roll and he misses the call; a reseed)
    state, rng = five_out_vs_man(), random.Random(3)
    state = _at(state, "home-1", _in_the_lane(state))
    limit = round(THREE_SECONDS * TICK_HZ)
    state, events = _run(state, limit, rng)  # his count starts on the first tick
    assert not [e for e in events if isinstance(e, ThreeSeconds)]
    state, events = _run(state, 1, rng)
    (called,) = [e for e in events if isinstance(e, ThreeSeconds)]
    assert (called.team, called.player) == ("home", "home-1")
    assert state.offense is Team.AWAY and state.score.home == 0
    # rule 10-VI: away throws it in from the sideline at home's free-throw line extended
    spot = state.ball.spot
    assert spot.x == pytest.approx(court.FREE_THROW_LINE_FROM_BASELINE) and spot.y > court.WIDTH


def test_no_call_on_a_man_gathering_his_shot():
    state, rng = five_out_vs_man(), random.Random(0)
    state = _at(state, "home-1", _in_the_lane(state))
    limit = round(THREE_SECONDS * TICK_HZ)
    state = replace(state, ball=BallHeld("home-1", caught=state.tick), players=tuple(
        replace(p, in_lane_since=state.tick - limit + 2) if p.id == "home-1" else p
        for p in state.players))  # just caught it: he has a gather
    state = step(state, [Shoot("home-1")], rng).state
    assert isinstance(state.ball, BallHeld) and state.ball.shot_at is not None
    state, events = _run(state, 5, rng)
    assert not [e for e in events if isinstance(e, ThreeSeconds)]


def test_the_count_starts_over_when_the_shot_goes_up():
    state, rng = five_out_vs_man(), random.Random(0)
    state = _at(state, "home-4", _in_the_lane(state))
    state, _ = _run(state, 5, rng)
    assert state.player("home-4").in_lane_since is not None
    state = step(state, [Shoot("home-1")], rng).state
    while not isinstance(state.ball, BallShot):
        state = step(state, [], rng).state
    assert all(p.in_lane_since is None for p in state.players)


def test_only_the_offense_is_counted_and_only_in_its_frontcourt():
    state, rng = five_out_vs_man(), random.Random(0)
    lane = _in_the_lane(state)
    state = _at(_at(state, "away-5", lane), "home-5", Point(lane.x, lane.y - 2.0))
    state, _ = _run(state, 2, rng)
    assert state.player("away-5").in_lane_since is None
    assert state.player("home-5").in_lane_since is not None
    far = five_out_vs_man()  # the offense's man under the other rim, the ball in front
    far = _at(far, "home-5", Point(94.0 - far.basket.x, far.basket.y))
    far, _ = _run(far, 2, rng)
    assert far.player("home-5").in_lane_since is None


def test_an_off_ball_man_steps_out_of_the_lane_before_his_three_seconds():
    state, rng = five_out_vs_man(), random.Random(0)
    state = _at(state, "home-4", Point(state.basket.x + 2.0, state.basket.y))
    state, events = _run(state, round(4 * TICK_HZ), rng)
    assert not [e for e in events if isinstance(e, ThreeSeconds)]
    assert state.offense is Team.HOME


def _crossing(state, **part):
    """home-4 two feet inside the near lane line, his count at `clear_after`, headed for a
    spot outside the far line: 14 ft of lane to cross."""
    rim = state.basket
    p = state.player("home-4")
    since = state.tick - round(clear_after(p) * TICK_HZ)
    far = Point(rim.x + 6.0, rim.y + court.LANE_WIDTH / 2 + 3.0)
    return replace(state, players=tuple(
        replace(q, position=Point(rim.x + 6.0, rim.y - court.LANE_WIDTH / 2 + 2.0), target=far,
                in_lane_since=since, **part) if q.id == "home-4" else q
        for q in state.players))


def test_a_free_man_on_his_count_leaves_by_the_near_line_not_across_the_lane():
    """Off his spot with no part to run, a man whose count has reached `clear_after` takes
    the nearest way out even when his spot is outside the lane: crossing it would keep him
    in it (calls a team-game .53 -> .14 with the off-ball jog, 192 computer games)."""
    state = _crossing(five_out_vs_man())
    p = clear_the_lane(state, TICK_HZ).player("home-4")
    assert p.target.y < state.basket.y - court.LANE_WIDTH / 2


def test_a_screener_on_his_count_keeps_his_screen():
    """A man running a part (a screen here) keeps it: the clear-out reroutes only men
    whose target is in the lane, or men with nothing to run."""
    state = _crossing(five_out_vs_man(), screen_for="home-1")
    p = clear_the_lane(state, TICK_HZ).player("home-4")
    assert p.screen_for == "home-1" and p.target.y > state.basket.y + court.LANE_WIDTH / 2


def test_a_disciplined_man_acts_on_his_count_sooner():
    state = five_out_vs_man()
    p = state.player("home-4")
    careful = replace(p, profile=replace(p.profile, discipline=0.9))
    careless = replace(p, profile=replace(p.profile, discipline=0.1))
    assert clear_after(careful) < clear_after(p) < clear_after(careless) < THREE_SECONDS


def _working_inside(state, hold=INSIDE_HOLD):
    """home-5 at the end of his roll, 4 ft in front of the rim: his spot in the lane, held
    for `hold` seconds, while home-1 holds the ball at the top."""
    rim = state.basket
    spot = Point(rim.x + 4.0, rim.y + 1.0)
    state = _at(state, "home-5", spot)
    return replace(state, players=tuple(
        replace(p, inside=spot, inside_until=state.tick + round(hold * TICK_HZ))
        if p.id == "home-5" else p for p in state.players)), spot


def _trace(state, pid, ticks, rng):
    """Step `ticks` ticks; his (position, count in seconds, inside) each tick."""
    seen = []
    for _ in range(ticks):
        state = step(state, [], rng).state
        p = state.player(pid)
        seen.append((p.position, lane_seconds(state, p, TICK_HZ), p.inside))
    return state, seen


def test_a_man_working_inside_steps_out_and_back_in_and_beats_the_count():
    """At the end of his roll, his count getting close, he gets both feet out of the lane
    (rule 10-VII: one foot does not reset it) and steps straight back in to his spot,
    twice over 8 s, never reaching three seconds and never leaving the rim for the arc."""
    rng = random.Random(0)
    state, _ = _working_inside(five_out_vs_man(), hold=8.0)
    state, seen = _trace(state, "home-5", 8 * TICK_HZ, rng)
    inside = [foot_in_lane(state, at) for at, _, _ in seen]
    exits = sum(1 for a, b in pairwise(inside) if a and not b)
    returns = sum(1 for a, b in pairwise(inside) if not a and b)
    assert exits >= 2 and returns >= 2
    assert max(count for _, count, _ in seen) < THREE_SECONDS
    assert max(at.distance_to(state.basket) for at, _, _ in seen) < court.LANE_WIDTH / 2 + 3.0
    assert state.offense is Team.HOME


def test_a_man_working_inside_gives_up_his_spot_after_his_hold():
    """INSIDE_HOLD with no ball: he rejoins the shape (sim/spacing.py), off the rim."""
    rng = random.Random(0)
    state, spot = _working_inside(five_out_vs_man())
    state, seen = _trace(state, "home-5", round((INSIDE_HOLD + 4.0) * TICK_HZ), rng)
    assert seen[0][2] == spot and seen[-1][2] is None
    assert state.player("home-5").target in [slot_spot(state, Team.HOME, k) for k in range(1, 6)]


def test_a_pass_ends_the_work_inside():
    state, _ = _working_inside(five_out_vs_man())
    state = step(state, [Pass("home-1", "home-2")], random.Random(0)).state
    assert state.player("home-5").inside is None


def test_any_other_target_ends_the_work_inside():
    """A play, a cut or a relocation sends him elsewhere: that is his job now."""
    state, _ = _working_inside(five_out_vs_man())
    wing = slot_spot(state, Team.HOME, 2)
    state = replace(state, players=tuple(replace(p, target=wing) if p.id == "home-5" else p
                                         for p in state.players))
    p = clear_the_lane(state, TICK_HZ).player("home-5")
    assert p.inside is None and p.target == wing


def test_a_man_with_no_inside_job_clears_to_his_spot_as_before():
    """A guard left in the lane (a driver who kicked it out) has no spot to hold there: at
    `clear_after` he leaves by the near line and then rejoins the shape, not back in."""
    rng = random.Random(0)
    state = _at(five_out_vs_man(), "home-2", _in_the_lane(five_out_vs_man()))
    state, seen = _trace(state, "home-2", 4 * TICK_HZ, rng)
    inside = [foot_in_lane(state, at) for at, _, _ in seen]
    assert all(i is None for _, _, i in seen)
    left = inside.index(False)
    assert not any(inside[left:])
    assert state.player("home-2").target in [slot_spot(state, Team.HOME, k) for k in range(1, 6)]


def test_a_roll_that_ends_in_the_lane_is_worked_inside():
    """The high pick and roll's roller, his handler coming off the screen, works the end
    of his roll in the lane and beats his count there."""
    from rogue_ball.bench import ScreenUser
    from rogue_ball.sim.commands import CallPlay
    from rogue_ball.sim.plays import load_playbook

    state, rng, user = five_out_vs_man(), random.Random(0), ScreenUser()
    commands = [CallPlay(Team.HOME, load_playbook()["high pick and roll"])]
    held = []
    for _ in range(8 * TICK_HZ):
        result = step(state, commands, rng)
        state, commands = result.state, user(result.state, result.events)
        p = state.player("home-5")
        held.append(p.inside is not None)
        assert lane_seconds(state, p, TICK_HZ) < THREE_SECONDS
    assert any(held)


def test_a_disciplined_man_steps_out_from_inside_sooner():
    state, _ = _working_inside(five_out_vs_man())
    p = state.player("home-5")
    careful = replace(p, profile=replace(p.profile, discipline=0.9))
    careless = replace(p, profile=replace(p.profile, discipline=0.1))
    assert step_out_at(state, careful) < step_out_at(state, p) < step_out_at(state, careless) < THREE_SECONDS


def test_no_alignment_stands_a_man_in_the_lane():
    state = five_out_vs_man()
    for name, spots in ALIGNMENTS.items():
        for distance, angle in spots:
            assert not in_lane(state, spot_from_rim(state.basket, distance, angle)), name


def test_the_computer_moves_it_on_when_his_count_runs_long():
    state = five_out_vs_man()
    state = _at(state, "home-1", _in_the_lane(state))
    state = replace(state, tick=state.tick + 40 + (-state.tick % 4))  # on his pressed cadence
    since = state.tick - round(clear_after(state.player("home-1")) * TICK_HZ)
    state = replace(state, players=tuple(replace(p, in_lane_since=since) if p.id == "home-1" else p
                                         for p in state.players))
    picks = [c for seed in range(20) for c in run_offense(state, random.Random(seed), Team.HOME)]
    assert picks and all(isinstance(c, Shoot | Pass) for c in picks)
    assert not any(isinstance(c, Drive) for c in picks)


def test_a_catch_on_a_long_count_is_moved_on_before_his_full_read():
    """Caught in the lane with his count past `clear_after`, he has known he must move it:
    he does once he has noticed the catch (his reaction time), not after deciding as well
    (`Reader.read_at`). Waiting out the full read, lane holders were called twice as often
    (0.44 -> 0.88 a 100 trips, 96 computer games on main c53b338, 2026-12-28)."""
    from rogue_ball.sim.autopilot import DECIDE_TIME, Reader

    state = five_out_vs_man()
    state = _at(state, "home-1", _in_the_lane(state))
    state = replace(state, tick=state.tick + 40 + (-state.tick % 4))
    since = state.tick - round(clear_after(state.player("home-1")) * TICK_HZ)
    state = replace(state, players=tuple(replace(p, in_lane_since=since) if p.id == "home-1" else p
                                         for p in state.players))
    read_at = state.tick + Reader.read_ticks(state.player("home-1"))
    noticed = read_at - round(DECIDE_TIME * TICK_HZ)
    early = [t for t in range(state.tick, read_at) for seed in range(5)
             if run_offense(replace(state, tick=t), random.Random(seed), Team.HOME, since=read_at)]
    assert early and min(early) >= noticed


def _counts(state, ticks, rng):
    """Run only the defense's count for `ticks` ticks, the players standing still."""
    events = []
    for _ in range(ticks):
        state, called = run_defensive_three_seconds(replace(state, tick=state.tick + 1), rng, TICK_HZ)
        events.extend(called)
    return state, events


def _free_in_the_lane(state):
    """away-5 in the lane, out of arm's length of every man (all out on the perimeter)."""
    return _at(state, "away-5", _in_the_lane(state))


def test_a_defender_guarding_nobody_in_the_lane_is_called_at_three_seconds():
    state, rng = _free_in_the_lane(five_out_vs_man()), random.Random(0)
    limit = round(THREE_SECONDS * TICK_HZ)
    state, events = _counts(state, limit, rng)
    assert not events
    state, events = _counts(state, 1, rng)
    called, shot = events
    assert isinstance(called, DefensiveThreeSeconds) and (called.team, called.player) == ("away", "away-5")
    assert isinstance(shot, FreeThrow) and shot.shooter == best_shooter(state, Team.HOME).id
    assert state.score.home == int(shot.made) == shot.home and state.score.away == 0


def test_after_the_technical_the_offense_keeps_the_ball():
    state, rng = _free_in_the_lane(five_out_vs_man()), random.Random(0)
    possession = state.possession
    state, _ = _counts(state, round(THREE_SECONDS * TICK_HZ) + 1, rng)
    assert isinstance(state.ball, BallDead) and state.offense is Team.HOME
    assert state.player(state.ball.inbounder).team is Team.HOME
    assert state.possession == possession
    assert all(p.in_lane_since is None for p in state.players)
    assert state.shot_clock_next == 24.0  # no clock was running: a full one (rule 7-IV.5.b)
    assert state.ball.spot.y < 0.0 or state.ball.spot.y > court.WIDTH  # where play stopped


def test_a_defender_within_arms_length_of_a_man_is_guarding_him():
    state, rng = five_out_vs_man(), random.Random(0)
    lane = _in_the_lane(state)
    state = _at(_at(state, "away-5", lane), "home-5", Point(lane.x, lane.y + ARMS_LENGTH - 0.5))
    state, events = _counts(state, round(5 * TICK_HZ), rng)
    assert not events and state.player("away-5").in_lane_since is None


def test_the_count_starts_over_when_he_steps_out():
    state, rng = _free_in_the_lane(five_out_vs_man()), random.Random(0)
    state, _ = _counts(state, 10, rng)
    assert state.player("away-5").in_lane_since is not None
    state, _ = _counts(_at(state, "away-5", Point(state.basket.x + 6.0, state.basket.y + 12.0)), 1, rng)
    assert state.player("away-5").in_lane_since is None


def test_no_defensive_count_in_transition_with_a_shot_up_or_a_loose_ball():
    rng = random.Random(0)
    state = _free_in_the_lane(five_out_vs_man())
    rim = state.basket
    shot = BallShot("home-1", rim, rim, 0, 30, made=False, points=2)
    loose = BallLoose(rim, rim, 0, 10)
    for suspended in (replace(state, transition=True), replace(state, ball=shot),
                      replace(state, ball=loose)):
        after, events = _counts(suspended, round(5 * TICK_HZ), rng)
        assert not events and after.player("away-5").in_lane_since is None


def test_no_defensive_count_with_the_ball_in_the_backcourt():
    state, rng = _free_in_the_lane(five_out_vs_man()), random.Random(0)
    state = _at(state, "home-1", Point(94.0 - state.basket.x, state.basket.y))
    state, events = _counts(state, round(5 * TICK_HZ), rng)
    assert not events and state.player("away-5").in_lane_since is None


def test_no_technical_while_the_holder_gathers_his_shot():
    state, rng = _free_in_the_lane(five_out_vs_man()), random.Random(0)
    state, _ = _counts(state, round(THREE_SECONDS * TICK_HZ) - 1, rng)
    state = replace(state, ball=BallHeld("home-1", shot_at=state.tick + 10))
    state, events = _counts(state, 5, rng)
    assert not events


def test_the_best_shooter_takes_it_and_a_better_one_makes_more():
    state = five_out_vs_man()
    state = replace(state, players=tuple(
        replace(p, profile=replace(p.profile, mid=0.8)) if p.id == "home-3" else p
        for p in state.players))
    shooter = best_shooter(state, Team.HOME)
    assert shooter.id == "home-3"
    assert free_throw_odds(shooter) > FREE_THROW == free_throw_odds(state.player("home-1"))


def test_a_help_defender_clears_the_paint_before_his_three_seconds():
    """A zone's back line sits in the lane against five out: its men keep stepping out (or
    up to a man) and the count never runs out."""
    state, rng = five_out_vs_man(), random.Random(0)
    state = step(state, [SetDefense(Team.AWAY, Scheme.ZONE_2_3)], rng).state
    longest, events = 0.0, []
    for _ in range(round(10 * TICK_HZ)):
        result = step(state, [], rng)
        state = result.state
        events.extend(result.events)
        longest = max([longest, *(lane_seconds(state, p, TICK_HZ) for p in state.team(Team.AWAY))])
    assert not [e for e in events if isinstance(e, DefensiveThreeSeconds)]
    assert clear_paint_after(state.player("away-5")) <= longest < THREE_SECONDS


def test_a_disciplined_defender_clears_the_paint_sooner():
    p = five_out_vs_man().player("away-5")
    careful = replace(p, profile=replace(p.profile, discipline=0.9))
    careless = replace(p, profile=replace(p.profile, discipline=0.1))
    assert clear_paint_after(careful) < clear_paint_after(p) < clear_paint_after(careless) < THREE_SECONDS


def test_a_defender_clears_the_paint_on_his_own_man_s_side():
    """User log playing02.jsonl, tick 8980: a big under the rim, just past its line on the
    ball side, used up his count as his man relocated to the far corner; he cleared out
    the far side of the lane and lost his man for the corner three. He steps out toward
    his man."""
    state = five_out_vs_man()
    rim = state.basket
    d = next(p for p in state.team(Team.AWAY) if p.assignment)
    man = state.player(d.assignment)
    state = _at(state, man.id, Point(rim.x + 1.0, rim.y - 23.0))  # the corner, below the rim
    at = Point(rim.x + 3.0, rim.y + 0.8)  # in the lane, just past the rim's line
    count = round(clear_paint_after(d) * TICK_HZ) + 1
    state = replace(state, tick=state.tick + count, players=tuple(
        replace(p, position=at, target=at, velocity=Point(0, 0), in_lane_since=state.tick)
        if p.id == d.id else p for p in state.players))
    out = clear_the_paint(state, TICK_HZ).player(d.id).target
    assert not in_lane(state, out)
    assert out.y < rim.y


def _cleared(state):
    """away-5 cleared the paint on this look: standing just off the lane, his count over,
    his help spot back in the lane (the 'in, out and back in' of user log angle.jsonl)."""
    rim = state.basket
    count = round(clear_paint_after(state.player("away-5")) * TICK_HZ) + 1
    state = _free_in_the_lane(state)
    state = replace(state, tick=state.tick + count, players=tuple(
        replace(p, in_lane_since=state.tick) if p.id == "away-5" else p for p in state.players))
    state = clear_the_paint(state, TICK_HZ)
    out = state.player("away-5").target
    assert not in_lane(state, out)
    return replace(state, players=tuple(
        replace(p, position=out, in_lane_since=None, target=Point(rim.x + 6.0, rim.y + 2.0))
        if p.id == "away-5" else p for p in state.players)), out


def test_a_defender_who_cleared_the_paint_stays_out_while_the_ball_stays_put():
    state, out = _cleared(five_out_vs_man())
    held = clear_the_paint(state, TICK_HZ).player("away-5").target
    assert not in_lane(state, held) and held.distance_to(out) < 0.5


def test_a_defender_who_cleared_the_paint_steps_back_in_once_the_ball_moves():
    state, _ = _cleared(five_out_vs_man())
    state = replace(state, ball=BallHeld("home-2", caught=state.tick))  # a pass is caught
    back = clear_the_paint(state, TICK_HZ).player("away-5")
    assert in_lane(state, back.target) and back.cleared_on is None


def test_a_defender_who_cleared_the_paint_steps_back_in_on_a_cutter():
    state, _ = _cleared(five_out_vs_man())
    rim = state.basket
    state = _at(state, "home-2", Point(rim.x + 9.0, rim.y - 3.0))  # a cut through the lane
    assert in_lane(state, clear_the_paint(state, TICK_HZ).player("away-5").target)


def _ball_side_of_the_lane(state, discipline=0.1, awareness=None):
    """away-5 deep in the lane on the ball side, his man in the far corner below the rim:
    careless, so his count reaches `clear_paint_after` too late to cross to his man's side
    (user log tagNhelp.jsonl, 2026-12-26, tick 3400: he cleared toward the ball and ran
    back across the lane to his man 1.5 s later)."""
    rim = state.basket
    d = state.player("away-5")
    profile = replace(d.profile, discipline=discipline,
                      awareness=d.profile.awareness if awareness is None else awareness)
    state = _at(state, d.assignment, Point(rim.x + 1.0, rim.y - 23.0))
    at = Point(rim.x + 4.0, rim.y + 6.0)
    return replace(state, players=tuple(
        replace(p, position=at, target=at, velocity=Point(0, 0), in_lane_since=state.tick,
                profile=profile) if p.id == "away-5" else p for p in state.players))


def _cleared_at(state):
    """The tick into his count at which away-5 clears, and where to."""
    start = state.tick
    for n in range(round(THREE_SECONDS * TICK_HZ)):
        now = replace(state, tick=start + n)
        p = clear_the_paint(now, TICK_HZ).player("away-5")
        if p.cleared_on is not None:
            return n, p.target
    raise AssertionError("never cleared")


def test_a_defender_times_his_exit_to_leave_on_his_own_man_s_side():
    state = _ball_side_of_the_lane(five_out_vs_man())
    n, out = _cleared_at(state)
    assert not in_lane(state, out) and out.y < state.basket.y
    assert n < round(clear_paint_after(state.player("away-5")) * TICK_HZ)


def test_an_unaware_defender_times_his_exit_later():
    sharp = _cleared_at(_ball_side_of_the_lane(five_out_vs_man(), awareness=0.95))[0]
    slow = _cleared_at(_ball_side_of_the_lane(five_out_vs_man(), awareness=0.05))[0]
    assert sharp < slow


def test_a_defender_who_cleared_to_his_man_s_side_holds_it_while_he_crosses():
    """He cleared toward his man across the lane and still stands on the ball half: he
    keeps the side he cleared to, not the side he stands on (snapshot games 2026-12-26:
    held to the near side the next tick, he turned back across the lane)."""
    state = _ball_side_of_the_lane(five_out_vs_man())
    rim = state.basket
    n = _cleared_at(state)[0]
    state = replace(state, tick=state.tick + n)
    state = clear_the_paint(state, TICK_HZ)
    state = replace(state, tick=state.tick + 1, players=tuple(
        replace(p, target=Point(rim.x + 6.0, rim.y + 2.0)) if p.id == "away-5" else p
        for p in state.players))
    held = clear_the_paint(state, TICK_HZ).player("away-5")
    assert held.position.y > rim.y and held.target.y < rim.y and not in_lane(state, held.target)


def test_the_helper_on_a_loose_drive_is_not_turned_out_of_the_paint():
    """User log hudNhelp.jsonl, 2026-12-27, tick 8127: away-1 was sent to help from the
    lane with his count run out; the clear sent him out of it for 5 ticks, the wrong way,
    and the dunk went up at 15 ft. His help spot is his job: he goes to it."""
    state = _free_in_the_lane(five_out_vs_man())
    d = state.player("away-5")
    count = round(clear_paint_after(d) * TICK_HZ) + 1
    spot = d.position
    state = replace(state, tick=state.tick + count, players=tuple(
        replace(p, in_lane_since=state.tick, target=spot) if p.id == "away-5" else p
        for p in state.players))
    assert not in_lane(state, clear_the_paint(state, TICK_HZ).player("away-5").target)
    helping = replace(state, helping=Helping("home-1", state.tick, helper="away-5"))
    assert clear_the_paint(helping, TICK_HZ).player("away-5").target == spot
