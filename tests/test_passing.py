import math
import random
from dataclasses import replace

import pytest

from rogue_ball.sim.commands import Pass
from rogue_ball.sim.events import CommandRejected, PassCaught, PassStarted
from rogue_ball.sim.passing import flight_ticks, launch_pass, pass_seconds
from rogue_ball.sim.setup import five_out_vs_man
from rogue_ball.sim.state import BallHeld, BallInFlight, Body
from rogue_ball.sim.step import TICK_HZ, step


def run_until_caught(state, rng, limit=100):
    events = []
    for _ in range(limit):
        result = step(state, [], rng)
        state = result.state
        events.extend(result.events)
        if isinstance(state.ball, BallHeld):
            return state, events
    raise AssertionError("pass never arrived")


def test_pass_completes_at_expected_tick():
    state, rng = five_out_vs_man(), random.Random(0)
    result = step(state, [Pass("home-1", "home-2")], rng)
    (started,) = result.events
    assert isinstance(started, PassStarted)
    assert isinstance(result.state.ball, BallInFlight)
    # the flight of the pass as thrown at the launch tick (the men have moved since tick 0)
    passer = result.state.player("home-1")
    expected = flight_ticks(pass_seconds(passer, started.distance), TICK_HZ)
    assert started.arrival_tick == started.tick + expected

    state, events = run_until_caught(result.state, rng)
    assert state.ball.holder == "home-2"
    assert state.tick == started.arrival_tick
    assert [type(e) for e in events] == [PassCaught]


@pytest.mark.parametrize("cmd, reason", [
    (Pass("home-2", "home-3"), "passer does not hold the ball"),
    (Pass("home-1", "home-1"), "cannot pass to self"),
    (Pass("home-1", "away-2"), "receiver is not a teammate"),
    (Pass("home-1", "nobody"), "unknown player"),
])
def test_invalid_pass_rejected(cmd, reason):
    state = five_out_vs_man()
    result = step(state, [cmd], random.Random(0))
    (event,) = result.events
    assert isinstance(event, CommandRejected) and event.reason == reason
    assert result.state.ball == state.ball


def test_second_pass_same_tick_rejected():
    result = step(five_out_vs_man(), [Pass("home-1", "home-2"), Pass("home-1", "home-3")],
                  random.Random(0))
    assert [type(e) for e in result.events] == [PassStarted, CommandRejected]


def test_flight_ticks_minimum_one():
    assert flight_ticks(0.0, TICK_HZ) == 1


def test_a_better_passer_throws_a_crisper_ball():
    from rogue_ball.sim.passing import PASS_SPEED, pass_speed

    passer = replace(five_out_vs_man().player("home-1"), body=Body())  # an average body
    assert pass_speed(passer) == PASS_SPEED
    sharp = replace(passer, profile=replace(passer.profile, passing=1.0))
    assert pass_speed(sharp) > PASS_SPEED
    assert pass_seconds(sharp, 30.0) < pass_seconds(passer, 30.0)


def _running(state, pid, to, speed=15.0):
    """`pid` running at `speed` toward `to`."""
    from rogue_ball.court import Point

    p = state.player(pid)
    a = p.position.angle_to(to)
    run = replace(p, target=to, velocity=Point(speed * math.cos(a), speed * math.sin(a)))
    return replace(state, players=tuple(run if q.id == pid else q for q in state.players))


def test_a_runner_sliding_past_his_spot_is_led_to_where_he_stops():
    """User log leadPasses.jsonl, tick 7573: a corner man running at 14 ft/s at a spot
    1.4 ft ahead slid 5 ft past it; the pass thrown at the spot rolled out behind him."""
    from rogue_ball.court import Point
    from rogue_ball.sim.passing import lead_spot

    base = five_out_vs_man()
    mate = base.player("home-5")
    ahead = Point(mate.position.x + 1.0, mate.position.y)
    state = _running(base, "home-5", ahead, speed=14.0)
    mate = state.player("home-5")
    led = lead_spot(state, state.player("home-1"), mate)
    assert led.distance_to(mate.pull_up) < 0.5
    assert mate.position.distance_to(led) > mate.position.distance_to(ahead) + 2.0


def _with(state, pid, **kw):
    return replace(state, players=tuple(replace(p, **kw) if p.id == pid else p
                                        for p in state.players))


def test_a_pass_is_thrown_ahead_of_a_runner_and_behind_him_by_an_unaware_passer():
    from rogue_ball.sim.passing import lead_spot

    state = _running(five_out_vs_man(), "home-5", five_out_vs_man().basket)
    passer, mate = state.player("home-1"), state.player("home-5")
    led = lead_spot(state, passer, mate)
    assert led.distance_to(state.basket) < mate.position.distance_to(state.basket)
    unaware = replace(passer, profile=replace(passer.profile, awareness=0.0))
    late = lead_spot(state, unaware, mate)
    assert mate.position.distance_to(late) < mate.position.distance_to(led)
    still = replace(mate, velocity=type(mate.velocity)(0.0, 0.0))
    assert lead_spot(state, passer, still) == mate.position
    thrown, _ = launch_pass(state, Pass("home-1", "home-5"), TICK_HZ)
    assert thrown.ball.end == led  # without an error roll, thrown where he reads the run


def test_placement_error_grows_with_length_and_shrinks_with_passing():
    from rogue_ball.sim.passing import placement_sd

    passer = five_out_vs_man().player("home-1")
    sharp = replace(passer, profile=replace(passer.profile, passing=1.0))
    assert placement_sd(passer, 30.0) == pytest.approx(2 * placement_sd(passer, 15.0))
    assert placement_sd(sharp, 30.0) < placement_sd(passer, 30.0)


def test_length_and_hands_widen_the_catch():
    from rogue_ball.sim.passing import CATCH_REACH, catch_reach
    from rogue_ball.sim.state import Body

    p = replace(five_out_vs_man().player("home-2"), body=Body())
    assert catch_reach(p) == pytest.approx(CATCH_REACH)
    long = replace(p, body=replace(p.body, wingspan_in=p.body.wingspan_in + 8))
    soft = replace(p, profile=replace(p.profile, hands=1.0))
    assert catch_reach(long) > catch_reach(p) and catch_reach(soft) > catch_reach(p)


def _arriving(state, end):
    """The pass from home-1 to home-2, thrown to `end`, on its arrival tick."""
    from rogue_ball.sim.state import BallInFlight as Flight

    start = state.player("home-1").position
    return replace(state, ball=Flight("home-1", "home-2", start, end, state.tick - 10, state.tick))


def test_a_pass_beyond_his_reach_is_loose_and_rolls_on():
    from rogue_ball.court import Point
    from rogue_ball.sim.events import PassMissed
    from rogue_ball.sim.passing import catch_reach, resolve_flight
    from rogue_ball.sim.state import BallLoose

    state = five_out_vs_man()
    at = state.player("home-2").position
    far = Point(at.x, at.y + catch_reach(state.player("home-2")) + 1.0)
    after, events = resolve_flight(_arriving(state, far), TICK_HZ)
    assert [type(e) for e in events] == [PassMissed]
    assert isinstance(after.ball, BallLoose) and after.ball.passed_by == "home-1"
    assert after.ball.start == far and after.ball.end.distance_to(far) > 0
    near = Point(at.x, at.y + 1.0)
    caught, events = resolve_flight(_arriving(state, near), TICK_HZ)
    assert [type(e) for e in events] == [PassCaught] and caught.ball.holder == "home-2"


def test_a_ball_behind_a_runner_ends_his_run_and_he_is_not_shot_ready():
    """Spec change (stage 1b, docs/physicality_eval.md): his run ends, but not in one
    tick: he keeps his speed on the catch and pulls up (`Player.pull_up`). (2026-12-31,
    feature/body-gather: shot-ready is his body at the catch, no roll: led on a run at the
    rim and squared to it he is ready; reaching back he sheds that run first. Away from
    the rim, as here, he sheds it either way.)"""
    from rogue_ball.court import Point
    from rogue_ball.sim.gather import ready_up
    from rogue_ball.sim.passing import resolve_flight

    state = _running(five_out_vs_man(), "home-2", Point(60.0, 25.0))
    p = state.player("home-2")
    a = p.position.angle_to(p.target)
    behind = Point(p.position.x - 2.0 * math.cos(a), p.position.y - 2.0 * math.sin(a))
    after, _ = resolve_flight(_arriving(state, behind), TICK_HZ)
    assert after.ball.reached_back
    caught = after.player("home-2")
    assert caught.velocity == p.velocity and caught.target == p.pull_up and not caught.route

    assert not ready_up(after).ball.ready
    at_rim = _running(five_out_vs_man(), "home-2", state.basket, speed=12.0)
    q = at_rim.player("home-2")
    a = q.position.angle_to(state.basket)
    q = replace(q, heading=a)
    at_rim = replace(at_rim, players=tuple(q if o.id == q.id else o for o in at_rim.players))
    for off, ready in ((-2.0, False), (2.0, True)):
        ball = Point(q.position.x + off * math.cos(a), q.position.y + off * math.sin(a))
        held, _ = resolve_flight(_arriving(at_rim, ball), TICK_HZ)
        assert held.ball.reached_back is not ready and ready_up(held).ball.ready is ready


def test_the_receiver_comes_to_the_ball_unless_led_in_stride_at_the_rim():
    from rogue_ball.court import Point
    from rogue_ball.sim.passing import lead_spot, meet_the_ball

    state = five_out_vs_man()
    end = Point(state.player("home-2").position.x + 4.0, state.player("home-2").position.y)
    met = meet_the_ball(_arriving(_with(state, "home-2", target=Point(10.0, 40.0)), end), TICK_HZ)
    assert met.player("home-2").target == end
    cutting = _running(state, "home-2", state.basket)
    led = lead_spot(cutting, cutting.player("home-1"), cutting.player("home-2"))
    flight = replace(_arriving(cutting, led), tick=cutting.tick - 10)
    kept = meet_the_ball(flight, TICK_HZ)
    assert kept.player("home-2").target == state.basket


def test_a_rim_runner_carried_off_his_line_breaks_off_his_cut_for_the_lob():
    """Seed 7 tick 1156 (96 games on 3512948, 2026-12-29): a cutter heading 7 degrees
    wide of his rim spot (round away-4), a lob 2.05 s out coming down 2.4 ft off the spot.
    A straight run to the spot would have him within reach, so he ran on, turned for the
    ball with 0.45 s left and missed by 9.3; on the line he is really on he is not, so he
    goes for the ball now."""
    from rogue_ball.court import Point
    from rogue_ball.sim.passing import catch_reach, meet_the_ball, short_of

    state = five_out_vs_man()
    rim = state.basket
    spot, end = Point(rim.x + 4.0, rim.y), Point(rim.x + 3.6, rim.y - 2.34)
    cutter = _with(state, "home-2", position=Point(rim.x + 30.38, rim.y - 6.58),
                   velocity=Point(-17.14, 6.45), target=spot, route=())
    flight = replace(_arriving(cutter, end), tick=cutter.tick - 41)
    p = flight.player("home-2")
    assert short_of(p.position, spot, 0.0).distance_to(end) <= catch_reach(p)
    assert meet_the_ball(flight, TICK_HZ).player("home-2").target == end


def test_a_loose_pass_rolled_over_a_line_is_out_off_the_passer():
    from rogue_ball.court import Point
    from rogue_ball.sim.events import OutOfBounds
    from rogue_ball.sim.state import BallDead, BallLoose

    state = five_out_vs_man()
    ball = BallLoose(Point(30.0, 1.0), Point(30.0, -6.0), state.tick - 2, state.tick + 4,
                     passed_by="home-1")
    result = step(replace(state, ball=ball), [], random.Random(0))
    out = [e for e in result.events if isinstance(e, OutOfBounds)]
    assert out and out[0].player == "home-1"
    assert isinstance(result.state.ball, BallDead) and result.state.offense is not state.offense


def test_a_loose_pass_is_a_race_without_the_defensive_edge():
    """(2026-12-31, feature/loose-hands: the race is no longer rolled by `board_weight`; a
    hand on it takes it at `take_chance`, the same for both teams. He takes it once he has
    read it, so the pass came loose a second ago.)"""
    from rogue_ball.sim.events import LooseBallRecovered
    from rogue_ball.sim.rebounding import take_chance
    from rogue_ball.sim.state import BallLoose

    state = five_out_vs_man()
    d = state.player("away-2")
    ball = BallLoose(d.position, d.position, state.tick - 20, state.tick + 1, passed_by="home-1")
    loose = replace(state, ball=ball)
    o = state.player("home-2")
    assert take_chance(loose, d, 0.5) == pytest.approx(
        take_chance(loose, replace(o, position=d.position, body=d.body, profile=d.profile), 0.5))
    result = step(loose, [], random.Random(0))
    got = [e for e in result.events if isinstance(e, LooseBallRecovered)]
    assert got and got[0].player == "away-2" and not got[0].offensive
    assert got[0].passer == "home-1" and result.state.offense is not state.offense


def test_a_receiver_caught_at_a_run_slows_over_ticks_within_his_acceleration():
    """Stage 1b (docs/physicality_eval.md): a catch on the move ends in a stop his body
    can make, not a dead stop: his speed falls by no more than his acceleration allows
    each tick until he is at rest. His man is put out of the play: a closeout run into him
    is a collision (sim/contact.py), not his braking."""
    from rogue_ball.court import Point
    from rogue_ball.sim.passing import resolve_flight

    state = _running(five_out_vs_man(), "home-2", Point(60.0, 25.0))
    away = Point(80.0, 45.0)
    state = replace(state, players=tuple(replace(q, position=away, target=away)
                                         if q.id == "away-2" else q for q in state.players))
    p = state.player("home-2")
    after, _ = resolve_flight(_arriving(state, p.position), TICK_HZ)
    assert after.ball.holder == "home-2"
    brake = p.acceleration / TICK_HZ
    speeds = []
    for _ in range(TICK_HZ):
        v = after.player("home-2").velocity
        speeds.append(math.hypot(v.x, v.y))
        after = step(after, [], random.Random(0)).state
    assert speeds[0] == pytest.approx(15.0)
    assert all(a - b <= brake + 1e-9 for a, b in zip(speeds, speeds[1:]))
    assert speeds[1] > 0.0 and speeds[-1] < 0.5
