import itertools
import math
import random
from dataclasses import replace

import pytest

from rogue_ball import court
from rogue_ball.court import Point
from rogue_ball.sim.commands import CallPlay
from rogue_ball.sim.contact import separate
from rogue_ball.sim.dribble import FOOTWORK, footwork
from rogue_ball.sim.driving import INSIDE_LINES
from rogue_ball.sim.gait import jog_share, run_share
from rogue_ball.sim.movement import (
    anticipate,
    gait_shares,
    in_the_way,
    steer,
    update_movement,
)
from rogue_ball.sim.plays import load_playbook
from rogue_ball.sim.setup import five_out_vs_man
from rogue_ball.sim.state import BallHeld, BallOut, BallShot, BoxingOut, Team
from rogue_ball.sim.step import DT, step


def speed(v: Point) -> float:
    return math.hypot(v.x, v.y)


def walk(p, ticks):
    trail = [p]
    for _ in range(ticks):
        pos, vel = steer(p, DT)
        p = replace(p, position=pos, velocity=vel)
        trail.append(p)
    return trail


@pytest.fixture
def player():
    return five_out_vs_man().player("home-2")


@pytest.mark.parametrize("distance", [0.5, 6.0, 30.0])
def test_arrives_and_stops(player, distance):
    start = player.position
    p = replace(player, target=Point(start.x + distance * 0.6, start.y - distance * 0.8))
    end = walk(p, 200)[-1]
    assert end.position == p.target
    assert end.velocity == Point(0.0, 0.0)


def test_speed_and_acceleration_limits(player):
    # spec change 2026-12-31, feature/stance-gait: a man runs at his top speed only ahead
    # of his hips (sim/hips.py), and `steer` alone does not turn them: square him to the run
    p = replace(player, target=Point(player.position.x + 40, player.position.y), hips=0.0)
    trail = walk(p, 120)
    for before, after in itertools.pairwise(trail):
        assert speed(after.velocity) <= p.max_speed + 1e-9
        dv = Point(after.velocity.x - before.velocity.x, after.velocity.y - before.velocity.y)
        assert speed(dv) <= p.acceleration * DT + 1e-9
    assert max(speed(t.velocity) for t in trail) == pytest.approx(p.max_speed)


def test_reverses_without_exceeding_acceleration(player):
    # running full speed in +x, target 10 ft behind: must brake, turn around and arrive
    p = replace(player, velocity=Point(player.max_speed, 0.0),
                target=Point(player.position.x - 10, player.position.y))
    trail = walk(p, 200)
    for before, after in itertools.pairwise(trail):
        dv = Point(after.velocity.x - before.velocity.x, after.velocity.y - before.velocity.y)
        assert speed(dv) <= p.acceleration * DT + 1e-9
    assert trail[-1].position == p.target


def test_stays_in_bounds(player):
    """Spec change (sideline throw-ins): the floor runs SIDELINE_APRON past each sideline,
    where a sideline inbounder stands, as BASELINE_APRON does behind each baseline."""
    p = replace(player, target=Point(-20.0, court.WIDTH + 20.0))
    for t in walk(p, 200):
        assert -court.BASELINE_APRON <= t.position.x <= court.LENGTH + court.BASELINE_APRON
        assert -court.SIDELINE_APRON <= t.position.y <= court.WIDTH + court.SIDELINE_APRON


def walk_inside(p, ticks):
    trail = [p]
    for _ in range(ticks):
        pos, vel = steer(p, DT, inside=True)
        p = replace(p, position=pos, velocity=vel)
        trail.append(p)
    return trail


def test_minding_the_lines_he_stops_short_of_a_target_past_them(player):
    p = replace(player, target=Point(player.position.x, court.WIDTH + 10.0))
    end = walk_inside(p, 300)[-1]
    assert end.position.y == pytest.approx(court.WIDTH - INSIDE_LINES)
    assert not court.out_of_bounds(end.position)


def test_minding_the_lines_he_brakes_for_a_line_he_is_running_at(player):
    # full speed straight at the baseline, target just across the lane beyond it: he
    # bends off rather than running over the line
    p = replace(player, position=Point(8.0, 25.0), velocity=Point(-player.max_speed, 0.0),
                target=Point(0.5, 10.0))
    for t in walk_inside(p, 300):
        assert not court.out_of_bounds(t.position)


def test_minding_the_lines_he_walks_back_in_from_out_of_bounds(player):
    p = replace(player, position=Point(-2.0, 30.0), velocity=Point(0.0, 0.0),
                target=Point(6.0, 30.0))
    assert walk_inside(p, 200)[-1].position == Point(6.0, 30.0)


def test_an_inbounder_taking_the_ball_out_crosses_the_line():
    state = five_out_vs_man()
    p = state.player("home-2")
    behind = Point(-court.BASELINE_APRON + 1.0, 25.0)
    p = replace(p, position=Point(3.0, 25.0), velocity=Point(0.0, 0.0), target=behind)
    state = replace(state, players=tuple(p if q.id == p.id else q for q in state.players),
                    ball=BallOut(inbounder=p.id, receiver="home-1", spot=behind, since=0))
    for _ in range(100):
        state = update_movement(state, DT)
    assert state.player(p.id).position == behind


def _at(p, pos, target=None):
    return replace(p, position=pos, target=target or pos, velocity=Point(0.0, 0.0))


def _toward(p, speed=15.0):
    dx, dy = p.target.x - p.position.x, p.target.y - p.position.y
    d = (dx * dx + dy * dy) ** 0.5
    return Point(dx / d * speed, dy / d * speed)


def _running(p, pos, target):
    """At `pos`, running at 15 ft/s for `target`."""
    p = _at(p, pos, target)
    return replace(p, velocity=_toward(p))


def test_a_runner_sidesteps_a_standing_man_on_the_side_he_is_already_on():
    state = five_out_vs_man()
    runner = _running(state.player("home-1"), Point(40.0, 25.0), Point(20.0, 25.0))
    wall = _at(state.player("away-1"), Point(35.0, 25.5))  # just right-of-path (larger y)
    v = anticipate(runner, _toward(runner), (wall,), runner.target)
    assert v.y < 0.0  # goes by on the low-y side
    assert abs((v.x ** 2 + v.y ** 2) ** 0.5 - 15.0) < 1e-9  # a sidestep, not a brake


def test_anyone_passes_behind_a_man_crossing_his_path():
    """Crossing to the low-y side, the man is passed behind him (high y, the side he is
    leaving): where the prediction puts the runner, not a rule for rollers (spec change,
    refactor/physics-core: only a roller did this under the old static detour)."""
    state = five_out_vs_man()
    runner = _running(state.player("home-1"), Point(40.0, 25.0), Point(20.0, 25.0))
    crossing = replace(_at(state.player("away-1"), Point(35.0, 25.5)), velocity=Point(0.0, -6.0))
    assert anticipate(runner, _toward(runner), (crossing,), runner.target).y > 0.0


def test_no_sidestep_when_the_way_is_clear_or_the_meeting_is_beyond_the_horizon():
    state = five_out_vs_man()
    runner = _running(state.player("home-1"), Point(40.0, 25.0), Point(20.0, 25.0))
    aside = _at(state.player("away-1"), Point(35.0, 30.0))
    far = _at(state.player("away-2"), Point(20.0, 25.0))  # 20 ft at 15 ft/s: past HORIZON
    v = _toward(runner)
    assert anticipate(runner, v, (aside, far), runner.target) == v


def test_two_men_running_at_each_other_both_give_and_pass():
    state = five_out_vs_man()
    # spec change 2026-12-31, feature/stance-gait: update_movement alone does not turn
    # the hips (sim/hips.py), so each man starts square to his run
    a = replace(_at(state.player("home-1"), Point(40.0, 25.0), Point(20.0, 25.0)), hips=math.pi)
    b = replace(_at(state.player("home-2"), Point(30.0, 25.2), Point(50.0, 25.2)), hips=0.0)
    state = replace(state, players=tuple(a if p.id == a.id else b if p.id == b.id
                                         else replace(p, position=Point(80.0, 5.0 + 4 * i),
                                                      target=Point(80.0, 5.0 + 4 * i))
                                         for i, p in enumerate(state.players)))
    closest = 99.0
    for _ in range(40):
        state = separate(update_movement(state, DT))
        pa, pb = state.player(a.id), state.player(b.id)
        closest = min(closest, pa.position.distance_to(pb.position) - pa.body.radius - pb.body.radius)
    assert closest > 0.0  # they never touched
    assert state.player(a.id).position.x < 26.0 and state.player(b.id).position.x > 44.0


def test_a_screener_heads_straight_at_the_defender_he_means_to_hit():
    state = five_out_vs_man()
    screener = replace(state.player("home-5"), screen_for="home-1")
    avoided = {o.id for o in in_the_way(state, screener)}
    assert "away-1" not in avoided and len(avoided) == 8  # everyone else, teammates too
    assert len(in_the_way(state, state.player("home-2"))) == 9


def contained_run(target_offset: Point, pace: float, ticks: int = 40):
    """The home 1 contained (until well after `ticks`), run at `target_offset` from where
    he stands; everyone else stays put. His positions, tick by tick."""
    state = five_out_vs_man()
    one = state.player("home-1")
    target = Point(one.position.x + target_offset.x, one.position.y + target_offset.y)
    players = tuple(replace(p, target=target, contained_until=10_000, contain_pace=pace)
                    if p.id == "home-1" else replace(p, target=p.position)
                    for p in state.players)
    state = replace(state, players=players)
    trail = [one.position]
    for _ in range(ticks):
        state = update_movement(replace(state, tick=state.tick + 1), DT)
        trail.append(state.player("home-1").position)
    return state, trail


def test_a_contained_handler_gives_up_ground_toward_the_rim_only_at_the_contain_pace():
    state, trail = contained_run(Point(-20.0, 0.0), pace=4.0)  # straight at the rim (x≈5)
    for before, after in itertools.pairwise(trail):
        gained = before.distance_to(state.basket) - after.distance_to(state.basket)
        assert gained <= 4.0 * DT + 1e-9


def test_a_contained_handler_moves_sideways_at_his_own_speed():
    _, trail = contained_run(Point(0.0, 12.0), pace=4.0, ticks=30)  # across the floor
    moved = trail[-1].distance_to(trail[0])
    assert moved > 4.0 * DT * 30 * 2  # far more than the contain pace would allow


def test_a_contained_handler_running_the_sideline_is_not_turned_over_it():
    # running the sideline at the rim: the contain cuts his run at the rim, which alone
    # would leave him heading out
    state = five_out_vs_man()
    one = state.player("home-1")
    start = Point(40.0, court.WIDTH - INSIDE_LINES)
    players = tuple(replace(p, position=start, velocity=Point(-p.max_speed, 0.0),
                            target=Point(10.0, court.WIDTH - INSIDE_LINES),
                            contained_until=10_000, contain_pace=2.0)
                    if p.id == one.id else replace(p, target=p.position) for p in state.players)
    state = replace(state, players=players)
    for _ in range(40):
        state = update_movement(replace(state, tick=state.tick + 1), DT)
        assert not court.out_of_bounds(state.player(one.id).position)


def _dribbler(handle: float, dribbled: bool = True, velocity: Point = Point(0.0, 0.0),
              ahead: Point = Point(0.0, 12.0)):
    """home-1 up top on a dribble at `handle`, moving at `velocity`, aimed `ahead` of him."""
    state = five_out_vs_man()
    h = state.player("home-1")
    h = replace(h, profile=replace(h.profile, handle=handle), velocity=velocity,
                target=Point(h.position.x + ahead.x, h.position.y + ahead.y))
    return replace(state, players=tuple(h if p.id == h.id else p for p in state.players),
                   ball=BallHeld("home-1", dribbled=dribbled))


def _moved(state, ticks: int):
    for _ in range(ticks):
        state = update_movement(state, DT)
    return state.player("home-1")


def test_the_dribble_does_not_cost_the_burst():
    free = speed(_moved(_dribbler(0.5, dribbled=False), 4).velocity)
    for handle in (0.2, 0.5, 0.8):
        assert speed(_moved(_dribbler(handle), 4).velocity) == pytest.approx(free)


def test_a_better_handler_turns_his_run_sharper_on_the_dribble():
    def turned(handle: float, dribbled: bool = True) -> float:
        v = _moved(_dribbler(handle, dribbled, Point(12.0, 0.0), Point(0.0, 20.0)), 3).velocity
        return math.atan2(v.y, v.x)

    assert turned(0.2) < turned(0.5) < turned(0.8) <= turned(0.5, dribbled=False)


def test_a_better_handler_stops_shorter_on_the_dribble():
    def slid(handle: float) -> float:  # how far past the spot he is stopping on he slides
        state = _dribbler(handle, velocity=Point(0.0, 14.0), ahead=Point(0.0, 0.0))
        start, far = state.player("home-1").position, 0.0
        for _ in range(20):
            state = update_movement(state, DT)
            far = max(far, state.player("home-1").position.distance_to(start))
        return far

    assert slid(0.8) < slid(0.5) < slid(0.2)


def test_footwork_grows_with_the_handle_to_all_of_his_acceleration():
    h = five_out_vs_man().player("home-1")
    shares = [footwork(replace(h, profile=replace(h.profile, handle=x)))
              for x in (0.0, 0.2, 0.5, 0.8, 1.0)]
    assert shares == sorted(shares)
    assert shares[2] == pytest.approx(FOOTWORK)
    assert shares[-1] == 1.0


def _sent_off(state, pid, by: Point):
    p = state.player(pid)
    moved = replace(p, target=Point(p.position.x + by.x, p.position.y + by.y))
    return replace(state, players=tuple(moved if q.id == pid else q for q in state.players))


def test_a_free_man_off_his_spot_in_the_half_court_goes_at_his_pace():
    """The ball is up: a man more than a step off his spot is out of the offense and is
    needed there now (user, 2026-12-31: "4 was taking too long to get to his spot")."""
    state = _sent_off(five_out_vs_man(), "home-4", Point(0.0, -20.0))
    assert gait_shares(state, DT)["home-4"] == 1.0


def test_a_free_man_within_a_step_of_his_spot_drifts_at_a_jog():
    state = _sent_off(five_out_vs_man(), "home-4", Point(0.0, -2.0))
    assert gait_shares(state, DT)["home-4"] == pytest.approx(jog_share(state.player("home-4")))


def test_bringing_it_up_the_shape_is_timed_to_the_handler():
    """Short of the half court a man goes at what gets him to his spot when the handler
    gets there, at least his run."""
    state = five_out_vs_man()
    h = state.player("home-1")
    rim = state.basket
    far = Point(rim.x + 60.0, rim.y)  # 60 ft out: 30 ft to bring it up, at 10 ft/s: 3 s
    h = replace(h, position=far, target=rim, velocity=Point(-10.0, 0.0))
    state = replace(state, players=tuple(h if q.id == h.id else q for q in state.players))
    near = _sent_off(state, "home-4", Point(0.0, -15.0))  # 5 ft/s: his run is more
    assert gait_shares(near, DT)["home-4"] == pytest.approx(run_share(near.player("home-4")))
    late = _sent_off(state, "home-4", Point(0.0, -42.0))  # 14 ft/s
    p = late.player("home-4")
    assert gait_shares(late, DT)["home-4"] == pytest.approx(min(1.0, 14.0 / p.max_speed))


def test_the_play_waiting_on_its_screener_sends_him_at_his_pace():
    state = step(five_out_vs_man(), [CallPlay(Team.HOME, load_playbook()["high pick and roll"])],
                 random.Random(0)).state
    assert state.player("home-5").screen_for == "home-1"
    assert gait_shares(state, DT)["home-5"] == 1.0


def test_more_motor_jogs_and_runs_harder():
    p = five_out_vs_man().player("home-4")
    lazy, keen = (replace(p, profile=replace(p.profile, motor=m)) for m in (0.2, 0.8))
    assert jog_share(lazy) < jog_share(p) < jog_share(keen)
    assert run_share(lazy) < run_share(p) < run_share(keen) < 1.0


def test_a_boxer_runs_to_his_man_as_hard_as_his_motor_takes_him():
    state = five_out_vs_man()
    shooter = state.player("home-1")
    shot = BallShot("home-1", shooter.position, state.basket, 0, 20, made=False, points=3)
    boxer = state.player("away-5")
    shares = []
    for motor in (0.2, 0.8):
        keen = replace(boxer, profile=replace(boxer.profile, motor=motor), target=boxer.position)
        on = replace(state, ball=shot, boxing=(BoxingOut("away-5", "home-5", False),),
                     players=tuple(keen if p.id == keen.id else p for p in state.players))
        shares.append(gait_shares(on, DT)["away-5"])
    assert shares[0] < 1.0 < shares[1]  # an average man's burst is his pace
