import math
import random
from dataclasses import replace

import pytest

from rogue_ball.court import Point
from rogue_ball.sim.commands import Drive, Pass, PullBack, SetBreakDefense, Steer
from rogue_ball.sim.defense import GUARD_DISTANCE
from rogue_ball.sim.events import CommandRejected, CommonFoul, Crossed, PickedUp
from rogue_ball.sim.onball import (
    BASE_BEATEN,
    BASE_PICKUP,
    BASE_STRIP,
    BEATEN_TICKS,
    DEEP_PICKUP,
    DUEL_TICKS,
    PICKUP_WITHIN,
    PRESS_DUEL_TICKS,
    ball_in_reach,
    beaten_ticks,
    deep_pickup,
    duel,
    duel_every,
    duel_odds,
    in_post,
    point,
    swipe_foul,
)
from rogue_ball.sim.referees import REACH_IN
from rogue_ball.sim.setup import five_out_vs_man
from rogue_ball.sim.state import BallDead, BallHeld, BallInFlight, Body, BreakDefense, Team
from rogue_ball.sim.step import TICK_HZ, step


def rated(player, **ratings):
    return replace(player, profile=replace(player.profile, **ratings))


@pytest.fixture
def pair():
    """home-1 with the ball against away-1, built alike (both slot 1)."""
    state = five_out_vs_man()
    return state, state.player("away-1"), state.player("home-1")


def test_two_average_players_built_alike_duel_at_the_base_odds(pair):
    state, defender, holder = pair
    odds = duel_odds(defender, holder)
    assert odds.strip == pytest.approx(BASE_STRIP)
    assert odds.beaten == pytest.approx(BASE_BEATEN)
    assert odds.pickup == pytest.approx(BASE_PICKUP)
    assert duel_every(state, holder, defender) == DUEL_TICKS
    assert beaten_ticks(defender) == BEATEN_TICKS


def test_a_good_handle_is_stripped_less_and_beats_his_man_more(pair):
    _, defender, holder = pair
    base, good = duel_odds(defender, holder), duel_odds(defender, rated(holder, handle=0.9))
    assert good.strip < base.strip
    assert good.beaten > base.beaten


def test_quick_hands_strip_more_and_a_rattled_handler_coughs_it_up(pair):
    _, defender, holder = pair
    base = duel_odds(defender, holder).strip
    assert duel_odds(rated(defender, hands=0.9), holder).strip > base
    assert duel_odds(defender, rated(holder, composure=0.1)).strip > base


def test_a_good_on_ball_defender_is_beaten_less(pair):
    # spec change 2026-12-31, feature/stance-gait: the contain is the bodies' (sim/hips.py),
    # so on-ball D no longer tightens a contain pace; it still sets the dice
    _, defender, holder = pair
    stopper = rated(defender, on_ball_d=0.9)
    assert duel_odds(stopper, holder).beaten < duel_odds(defender, holder).beaten


def test_a_gambler_strips_more_and_is_beaten_more(pair):
    _, defender, holder = pair
    base, gambler = duel_odds(defender, holder), duel_odds(rated(defender, discipline=0.1), holder)
    assert gambler.strip > base.strip
    assert gambler.beaten > base.beaten


def test_a_slow_big_is_beaten_more_than_a_guard(pair):
    state, guard, holder = pair
    big = state.player("away-5")
    assert duel_odds(big, holder).beaten > duel_odds(guard, holder).beaten


def test_motor_attacks_the_ball_more_often_and_awareness_recovers_sooner(pair):
    state, defender, holder = pair
    assert duel_every(state, holder, rated(defender, motor=0.9)) < DUEL_TICKS
    assert beaten_ticks(rated(defender, awareness=0.9)) < BEATEN_TICKS


def test_the_press_raises_how_often_the_ball_is_attacked_in_the_backcourt(pair):
    state, defender, holder = pair
    state = step(state, [SetBreakDefense(Team.AWAY, BreakDefense.PRESS)], random.Random(0)).state
    backcourt_x = 94.0 - state.basket.x
    holder = replace(holder, position=Point(backcourt_x, 25.0))
    state = replace(state, transition=True, players=tuple(holder if p.id == holder.id else p
                                                          for p in state.players))
    assert duel_every(state, holder, defender) == PRESS_DUEL_TICKS


def test_a_contain_leaves_the_bodies_to_hold_him(pair):
    """Spec change 2026-12-31, feature/stance-gait: a contain sets no pace on the handler;
    the defender square in front of him holds him in (sim/hips.py, tests/test_hips.py).
    (2026-12-31, feature/post-bodies: `contained_until` is gone with the post contain.)"""
    state, defender, holder = pair
    toward = state.basket
    holder = replace(holder, velocity=Point(-10.0 if toward.x < holder.position.x else 10.0, 0.0))
    near = Point(holder.position.x + (-3.0 if toward.x < holder.position.x else 3.0), 25.0)
    defender = replace(defender, position=near)
    state = replace(state, tick=DUEL_TICKS * 3, players=tuple(
        {holder.id: holder, defender.id: defender}.get(p.id, p) for p in state.players))
    assert random.Random(0).random() > BASE_STRIP + BASE_BEATEN + BASE_PICKUP  # a contain
    after, events = duel(state, random.Random(0))
    assert events == [] and after.ball == state.ball
    held = after.player(holder.id)
    assert held.dueled_by == defender.id


def test_a_defender_new_to_the_ball_duels_when_he_meets_it(pair):
    """Help arriving in front of a driver is a fresh contest: it does not wait for the duel
    schedule. The same defender again waits for it."""
    state, defender, holder = pair
    toward = state.basket
    holder = replace(holder, velocity=Point(-10.0 if toward.x < holder.position.x else 10.0, 0.0))
    near = Point(holder.position.x + (-3.0 if toward.x < holder.position.x else 3.0), 25.0)
    defender = replace(defender, position=near)
    off_schedule = DUEL_TICKS * 3 + 3
    state = replace(state, tick=off_schedule, players=tuple(
        {holder.id: holder, defender.id: defender}.get(p.id, p) for p in state.players))
    met, _ = duel(state, random.Random(0))
    assert met.player(holder.id).dueled_by == defender.id
    again = replace(met, tick=off_schedule + 1)
    after, events = duel(again, _Lowest())  # a roll of 0 would beat him, had he rolled
    assert events == [] and after == again


class _Lowest(random.Random):
    """An rng whose every roll is 0: the first outcome a duel allows always happens."""

    def random(self) -> float:
        return 0.0


def test_a_defender_meeting_the_ball_off_the_schedule_cannot_strip_it(pair):
    """Strip exposure is time on the ball: the scheduled duel carries it. A meeting adds
    a contest (contained, picked up) but no extra strip roll, so defenders trading the ball
    don't multiply the strips. (2026-12-31, feature/beat-hip-past: the beat is no longer a
    roll but his hip passed (`hip_beat`): the meeting's lowest roll now only contains him.)"""
    state, defender, holder = pair
    toward = state.basket
    holder = replace(holder, velocity=Point(-10.0 if toward.x < holder.position.x else 10.0, 0.0))
    near = Point(holder.position.x + (-3.0 if toward.x < holder.position.x else 3.0), 25.0)
    defender = replace(defender, position=near)
    players = tuple({holder.id: holder, defender.id: defender}.get(p.id, p) for p in state.players)
    met = replace(state, tick=DUEL_TICKS * 3 + 3, players=players)
    _, events = duel(met, _Lowest())
    assert "KnockedLoose" not in [e.kind for e in events]
    scheduled = replace(state, tick=DUEL_TICKS * 3, players=players)
    _, events = duel(scheduled, _Lowest())
    assert events[0].kind == "KnockedLoose"  # spec: a strip knocks it loose (sim/carom.py)


# spec change 2026-12-31, feature/stance-gait: "a beat frees a contained handler" is gone
# with the contain pace: a beaten defender held (`held_until`) is out of stance, so the
# bodies free him (sim/hips.py).


def test_in_the_post_size_and_finishing_win_the_duel_not_quickness_or_handle(pair):
    state, guard, holder = pair
    big = state.player("home-5")  # heavier and slower than the guard defending him
    assert duel_odds(guard, big, post=True).beaten > duel_odds(guard, holder, post=True).beaten
    assert duel_odds(guard, big, post=True).beaten > duel_odds(guard, big).beaten
    finisher = rated(holder, finishing=0.9)
    assert duel_odds(guard, finisher, post=True).beaten > duel_odds(guard, holder, post=True).beaten
    assert (duel_odds(guard, rated(holder, handle=0.9), post=True).beaten
            == duel_odds(guard, holder, post=True).beaten)
    assert duel_odds(guard, holder, post=True) == duel_odds(guard, holder)  # built alike


def test_a_handler_inside_the_short_zone_is_in_the_post(pair):
    state, _, holder = pair
    rim = state.basket
    near = replace(holder, position=Point(rim.x + 9.0, rim.y))
    assert in_post(state, near) and not in_post(state, holder)


def test_a_handler_pulling_back_can_be_stripped_but_not_held_or_blown_by(pair):
    """Retreating, he is giving the ground himself: no contain, no beaten; a reach still can.
    (Spec change 2026-12-31, feature/hand-fouls: the reach can also meet the man, a reach-in,
    called or missed.)"""
    state, defender, holder = pair
    away = -1.0 if state.basket.x > holder.position.x else 1.0  # away from the rim
    holder = replace(holder, velocity=Point(10.0 * away, 0.0))
    defender = replace(defender, position=Point(holder.position.x - 3.0 * away, 25.0))
    defender = rated(defender, hands=1.0, discipline=0.0)
    state = replace(state, tick=DUEL_TICKS * 3, players=tuple(
        {holder.id: holder, defender.id: defender}.get(p.id, p) for p in state.players))
    kinds = set()
    for seed in range(300):
        _, events = duel(state, random.Random(seed))
        kinds |= {e.kind for e in events}
    assert "KnockedLoose" in kinds  # spec: a strip knocks it loose; the race decides
    assert kinds <= {"KnockedLoose", "CommonFoul", "CallMissed"}


def test_a_stopper_forces_more_pickups_and_a_composed_handler_keeps_his_dribble(pair):
    _, defender, holder = pair
    base = duel_odds(defender, holder).pickup
    assert duel_odds(rated(defender, on_ball_d=0.9), holder).pickup > base
    assert duel_odds(defender, rated(holder, handle=0.9)).pickup < base
    assert duel_odds(defender, rated(holder, composure=0.9)).pickup < base


def driving_into(pair, from_rim=15.0):
    """home-1 driving at away-1, who is set 3 ft in front of him, on a duel tick."""
    state, defender, holder = pair
    toward = -1.0 if state.basket.x < holder.position.x else 1.0
    holder = replace(holder, velocity=Point(10.0 * toward, 0.0),
                     position=Point(state.basket.x - toward * from_rim, 25.0), target=state.basket)
    defender = replace(defender, position=Point(holder.position.x + 3.0 * toward, 25.0))
    return replace(state, tick=DUEL_TICKS * 3, players=tuple(
        {holder.id: holder, defender.id: defender}.get(p.id, p) for p in state.players))


def pickup_seed(state):
    """A seed whose first roll lands in the pickup band of this duel. (2026-12-31,
    feature/beat-hip-past: no beaten band before it: the beat is geometry, `hip_beat`.)"""
    odds = duel_odds(state.player("away-1"), state.player("home-1"))
    low = odds.strip
    return next(s for s in range(1000) if low <= random.Random(s).random() < low + odds.pickup)


def picking_up(pair):
    """The state a pickup leaves."""
    state = driving_into(pair)
    return duel(state, random.Random(pickup_seed(state)))


def test_stopped_farther_out_he_keeps_his_dribble(pair):
    # spec change 2026-12-31, feature/stance-gait: no contain pace is set; the bodies hold him
    state = driving_into(pair, from_rim=PICKUP_WITHIN + 5.0)
    state, events = duel(state, random.Random(pickup_seed(state)))
    assert events == [] and state.ball.holder == "home-1" and not state.ball.picked_up


# spec change 2026-12-31, feature/stance-gait: `give_ground` is gone with the contain pace.
# A contained drive stalls short of the rim on the bodies (the defender backpedals at
# hips.BACKPEDAL of his top speed) and on the deepening pickup odds below.


def test_the_deeper_a_contained_drive_the_likelier_the_pickup(pair):
    """Spec (user, 2026-12-16: contained drives inch to the rim; force more pickups): the
    pickup odds are those at PICKUP_WITHIN, rising to 1 + DEEP_PICKUP times at the rim."""
    assert deep_pickup(PICKUP_WITHIN) == 1.0 and deep_pickup(PICKUP_WITHIN + 5.0) == 1.0
    assert deep_pickup(0.0) == pytest.approx(1.0 + DEEP_PICKUP)
    assert 1.0 < deep_pickup(10.0) < deep_pickup(5.0)

    def pickups(from_rim):
        state = driving_into(pair, from_rim=from_rim)
        return sum(any(isinstance(e, PickedUp) for e in duel(state, random.Random(s))[1])
                   for s in range(2000))
    assert pickups(PICKUP_WITHIN - 1.0) < pickups(6.0)


def test_a_forced_pickup_kills_the_dribble_and_brakes_him_to_a_stop(pair):
    """Spec change (stage 1b, docs/physicality_eval.md): no stop is instant. Picked up at
    10 ft/s he brakes at his acceleration, never faster, and comes to rest within his
    braking distance (`Player.pull_up`), then takes no more steps."""
    state, events = picking_up(pair)
    assert events == [PickedUp(state.tick, "home-1", "away-1")]
    assert state.ball == BallHeld("home-1", picked_up=True)
    start = state.player("home-1")
    brake = start.acceleration / TICK_HZ
    rest = start.position.distance_to(start.pull_up)
    speeds = [math.hypot(start.velocity.x, start.velocity.y)]
    for _ in range(TICK_HZ):
        state = step(state, [], random.Random(0)).state
        v = state.player("home-1").velocity
        speeds.append(math.hypot(v.x, v.y))
    assert all(0.0 <= a - b <= brake + 1e-9 for a, b in zip(speeds, speeds[1:]))
    assert speeds[1] > 0.0 and speeds[-1] == 0.0
    assert state.player("home-1").position.distance_to(start.position) <= rest + 0.5


def test_with_his_dribble_picked_up_he_can_only_pass_or_shoot(pair):
    state, _ = picking_up(pair)
    result = step(state, [Drive("home-1"), PullBack("home-1")], random.Random(0))
    rejected = [e for e in result.events if isinstance(e, CommandRejected)]
    assert len(rejected) == 2
    passed = step(state, [Pass("home-1", "home-2")], random.Random(0)).state
    assert isinstance(passed.ball, BallInFlight)


def test_a_catch_is_a_fresh_dribble(pair):
    state, _ = picking_up(pair)
    rng = random.Random(0)
    state = step(state, [Pass("home-1", "home-2")], rng).state
    while not isinstance(state.ball, BallHeld):
        state = step(state, [], rng).state
    assert state.ball.holder == "home-2"


def test_a_hard_redirect_on_the_move_is_a_move_and_a_drift_or_a_standing_turn_is_not(pair):
    _, _, holder = pair
    running = replace(holder, velocity=Point(-10.0, 0.0), target=Point(holder.position.x - 20.0,
                                                                         holder.position.y))
    across = Point(holder.position.x - 5.0, holder.position.y + 15.0)  # 72 degrees off
    drift = Point(holder.position.x - 20.0, holder.position.y + 5.0)  # 14 degrees off
    assert point(running, across, 7).moved_at == 7
    assert point(running, drift, 7).moved_at is None
    assert point(replace(running, velocity=Point(0.0, 0.0)), across, 7).moved_at is None


# spec change 2026-12-31, feature/beat-hip-past: a move no longer multiplies rolled beaten
# odds (`move_odds`, `sold`, by handle and how far the man bit): the beat is the hip
# getting past (`hip_beat`), and a move gets it there only if the handle's cut turns
# faster than the defender's slide and read follow (docs/working_plan.md, the sweep).


def test_the_strip_goes_with_where_the_ball_is(pair):
    """Spec change (2026-12-30, stage 4 on-ball as bodies): a move tripled the strip odds,
    more for a poor handle (a rule). Now the ball's place does it: crossing in front of the
    defender it is nearer his hand than a protected dribble, the more so the tighter he is,
    and a man sagged off reaches it less. The handle's own risk is `duel_odds`, everywhere.
    (2026-12-31, feature/beat-hip-past: measured from his hand, out at his reach, not his
    body, so the wingspan's edge is where his hand gets to, not a squared ratio on the odds;
    priced against an average arm.)"""
    _, defender, holder = pair
    defender = replace(defender, body=replace(defender.body, wingspan_in=Body().wingspan_in))
    at = lambda gap: replace(defender, position=Point(holder.position.x - gap, holder.position.y))
    long = lambda gap: replace(at(gap), body=replace(defender.body, wingspan_in=90.0))
    assert ball_in_reach(at(GUARD_DISTANCE), holder, False) == pytest.approx(1.0)
    assert ball_in_reach(at(GUARD_DISTANCE), holder, True) > 1.0
    assert ball_in_reach(at(5.5), holder, True) > ball_in_reach(at(6.0), holder, True)
    assert ball_in_reach(at(6.0), holder, False) < 1.0
    assert ball_in_reach(long(6.0), holder, False) > ball_in_reach(at(6.0), holder, False)


def test_a_swipe_meets_the_body_as_deep_as_it_is_inside_his_reach(pair):
    """Reach-ins from the hand (2026-12-31): a swipe at a protected dribble meets the
    handler's body as often as the body is deep inside the defender's reach (hands.depth);
    a ball crossing in front meets his hand first; a body past his fingertips is air."""
    _, defender, holder = pair
    at = lambda gap: replace(defender, position=Point(holder.position.x - gap, holder.position.y))
    assert swipe_foul(at(2.2), holder, False) > swipe_foul(at(3.0), holder, False) > 0.0
    assert swipe_foul(at(2.2), holder, True) == 0.0
    past = holder.body.radius + defender.body.wingspan_in / 24.0 + 0.1
    assert swipe_foul(at(past), holder, False) == 0.0
    long = replace(at(past), body=replace(defender.body, wingspan_in=defender.body.wingspan_in + 8))
    assert swipe_foul(long, holder, False) > 0.0  # wingspan: his hand gets to the body


def test_discipline_and_on_ball_d_make_the_swipe_cleaner(pair):
    _, defender, holder = pair
    tight = replace(defender, position=Point(holder.position.x - 2.5, holder.position.y))
    foul = lambda **r: swipe_foul(rated(tight, **r), holder, False)
    assert foul(discipline=0.1) > foul() > foul(discipline=0.9)
    assert foul(on_ball_d=0.1) > foul() > foul(on_ball_d=0.9)


class _At(random.Random):
    """An rng whose every roll is `at`."""

    def __init__(self, at: float) -> None:
        super().__init__(0)
        self.at = at

    def random(self) -> float:
        return self.at


def test_a_swipe_that_meets_the_man_is_a_reach_in_and_the_offense_keeps_it(pair):
    """The swipe's other end, the top of the roll inside the reach-in's share, is the foul:
    with no crew it is called; out of the bonus the offense throws it in."""
    state, defender, holder = pair
    toward = -1.0 if state.basket.x < holder.position.x else 1.0
    holder = replace(holder, velocity=Point(10.0 * toward, 0.0))
    defender = replace(defender, position=Point(holder.position.x + 2.5 * toward, 25.0))
    state = replace(state, tick=DUEL_TICKS * 3, crew=None, players=tuple(
        {holder.id: holder, defender.id: defender}.get(p.id, p) for p in state.players))
    strip = duel_odds(defender, holder).strip * ball_in_reach(defender, holder, False)
    foul = swipe_foul(defender, holder, False)
    after, events = duel(state, _At(1.0 - foul / 2))
    fouls = [e for e in events if isinstance(e, CommonFoul)]
    assert [(e.defender, e.call, e.shots) for e in fouls] == [(defender.id, REACH_IN, 0)]
    assert isinstance(after.ball, BallDead)
    assert strip < 1.0 - foul
    _, clean = duel(state, _At(1.0 - foul - 1e-9))
    assert not [e for e in clean if isinstance(e, CommonFoul)]


def test_a_move_is_spent_on_the_next_duel_and_goes_stale_after_one_duel_time(pair):
    state = driving_into(pair, from_rim=PICKUP_WITHIN + 5.0)
    holder = state.player("home-1")
    fresh = replace(state, players=tuple(replace(p, moved_at=state.tick - 2) if p.id == holder.id
                                         else p for p in state.players))
    after, events = duel(fresh, random.Random(pickup_seed(state)))
    assert events[0] == Crossed(state.tick, "home-1", "away-1")
    assert after.player("home-1").moved_at is None
    stale = replace(state, players=tuple(replace(p, moved_at=state.tick - DUEL_TICKS - 1)
                                         if p.id == holder.id else p for p in state.players))
    assert not any(isinstance(e, Crossed) for e in duel(stale, random.Random(0))[1])


def test_steering_hard_across_a_drive_marks_a_move(pair):
    state = driving_into(pair, from_rim=PICKUP_WITHIN + 5.0)
    toward = -1.0 if state.basket.x < state.player("home-1").position.x else 1.0
    def crossed(steer):  # a duel tick: the move is spent in the same step
        return any(isinstance(e, Crossed) for e in step(state, [steer], random.Random(0)).events)
    assert crossed(Steer("home-1", 0.0, 1.0))  # straight across
    assert not crossed(Steer("home-1", toward, 0.0))  # still at the rim
