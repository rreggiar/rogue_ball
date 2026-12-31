import math
import random
from dataclasses import replace

import pytest

from rogue_ball.court import Point
from rogue_ball.sim.commands import Drive, Pass, PullBack, SetBreakDefense, Steer
from rogue_ball.sim.defense import GUARD_DISTANCE
from rogue_ball.sim.events import CommandRejected, Crossed, PickedUp
from rogue_ball.sim.onball import (
    BASE_BEATEN,
    BASE_PICKUP,
    BASE_STRIP,
    BEATEN_TICKS,
    CONTAIN_PACE,
    DEEP_PICKUP,
    DRIBBLE_OUT,
    DUEL_TICKS,
    PICKUP_WITHIN,
    PRESS_DUEL_TICKS,
    ball_in_reach,
    beaten_ticks,
    contain_pace,
    deep_pickup,
    duel,
    duel_every,
    duel_odds,
    give_ground,
    in_post,
    move_odds,
    point,
)
from rogue_ball.sim.setup import five_out_vs_man
from rogue_ball.sim.state import BallHeld, BallInFlight, BreakDefense, Team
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
    assert contain_pace(defender) == pytest.approx(CONTAIN_PACE * defender.max_speed)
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


def test_a_good_on_ball_defender_is_beaten_less_and_contains_tighter(pair):
    _, defender, holder = pair
    stopper = rated(defender, on_ball_d=0.9)
    assert duel_odds(stopper, holder).beaten < duel_odds(defender, holder).beaten
    assert contain_pace(stopper) < contain_pace(defender)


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


def test_a_contained_handler_moves_no_faster_than_his_defender_gives_ground(pair):
    state, defender, holder = pair
    toward = state.basket
    holder = replace(holder, velocity=Point(-10.0 if toward.x < holder.position.x else 10.0, 0.0))
    near = Point(holder.position.x + (-3.0 if toward.x < holder.position.x else 3.0), 25.0)
    defender = replace(defender, position=near)
    state = replace(state, tick=DUEL_TICKS * 3, players=tuple(
        {holder.id: holder, defender.id: defender}.get(p.id, p) for p in state.players))
    assert random.Random(0).random() > BASE_STRIP + BASE_BEATEN + BASE_PICKUP  # a contain
    state, events = duel(state, random.Random(0))
    assert events == []
    held = state.player(holder.id)
    assert held.contained_until == state.tick + DUEL_TICKS
    assert held.contain_pace == pytest.approx(contain_pace(defender))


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
    assert met.player(holder.id).contained_until > 0
    assert met.player(holder.id).dueled_by == defender.id
    again = replace(met, tick=off_schedule + 1, players=tuple(
        replace(p, contained_until=0) if p.id == holder.id else p for p in met.players))
    after, events = duel(again, random.Random(0))
    assert events == [] and after.player(holder.id).contained_until == 0


class _Lowest(random.Random):
    """An rng whose every roll is 0: the first outcome a duel allows always happens."""

    def random(self) -> float:
        return 0.0


def test_a_defender_meeting_the_ball_off_the_schedule_cannot_strip_it(pair):
    """Strip exposure is time on the ball: the scheduled duel carries it. A meeting adds
    a contest (beaten, contained) but no extra strip roll, so defenders trading the ball
    don't multiply the strips."""
    state, defender, holder = pair
    toward = state.basket
    holder = replace(holder, velocity=Point(-10.0 if toward.x < holder.position.x else 10.0, 0.0))
    near = Point(holder.position.x + (-3.0 if toward.x < holder.position.x else 3.0), 25.0)
    defender = replace(defender, position=near)
    players = tuple({holder.id: holder, defender.id: defender}.get(p.id, p) for p in state.players)
    met = replace(state, tick=DUEL_TICKS * 3 + 3, players=players)
    _, events = duel(met, _Lowest())
    assert [e.kind for e in events] == ["BeatenOnBall"]
    scheduled = replace(state, tick=DUEL_TICKS * 3, players=players)
    _, events = duel(scheduled, _Lowest())
    assert events[0].kind == "KnockedLoose"  # spec: a strip knocks it loose (sim/carom.py)


def test_a_beat_frees_a_contained_handler(pair):
    """Held in by a contain, then past his man off the schedule (help met him): nobody is
    holding him in any more, so he drives at his own speed."""
    state, defender, holder = pair
    toward = state.basket
    holder = replace(holder, velocity=Point(-10.0 if toward.x < holder.position.x else 10.0, 0.0),
                     contained_until=DUEL_TICKS * 4, contain_pace=2.0)
    near = Point(holder.position.x + (-3.0 if toward.x < holder.position.x else 3.0), 25.0)
    defender = replace(defender, position=near)
    players = tuple({holder.id: holder, defender.id: defender}.get(p.id, p) for p in state.players)
    after, events = duel(replace(state, tick=DUEL_TICKS * 3 + 3, players=players), _Lowest())
    assert [e.kind for e in events] == ["BeatenOnBall"]
    assert after.player(holder.id).contained_until == 0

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
    """Retreating, he is giving the ground himself: no contain, no beaten; a reach still can."""
    state, defender, holder = pair
    away = -1.0 if state.basket.x > holder.position.x else 1.0  # away from the rim
    holder = replace(holder, velocity=Point(10.0 * away, 0.0))
    defender = replace(defender, position=Point(holder.position.x - 3.0 * away, 25.0))
    defender = rated(defender, hands=1.0, discipline=0.0)
    state = replace(state, tick=DUEL_TICKS * 3, players=tuple(
        {holder.id: holder, defender.id: defender}.get(p.id, p) for p in state.players))
    kinds = set()
    for seed in range(300):
        after, events = duel(state, random.Random(seed))
        kinds |= {e.kind for e in events}
        assert after.player(holder.id).contained_until == 0
    assert kinds == {"KnockedLoose"}  # spec: a strip knocks it loose; the race decides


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
    """A seed whose first roll lands in the pickup band of this duel."""
    odds = duel_odds(state.player("away-1"), state.player("home-1"))
    low = odds.strip + odds.beaten
    return next(s for s in range(1000) if low <= random.Random(s).random() < low + odds.pickup)


def picking_up(pair):
    """The state a pickup leaves."""
    state = driving_into(pair)
    return duel(state, random.Random(pickup_seed(state)))


def test_stopped_farther_out_he_keeps_his_dribble_and_is_contained(pair):
    state = driving_into(pair, from_rim=PICKUP_WITHIN + 5.0)
    state, events = duel(state, random.Random(pickup_seed(state)))
    assert events == [] and state.ball.holder == "home-1"
    assert state.player("home-1").contained_until > state.tick


def test_inside_pickup_range_a_defender_gives_ground_in_proportion_to_what_is_left(pair):
    """Spec (user, 2026-12-16: contained drives inch to the rim): a defender with his feet in
    the paint stops backing up, so a contained drive stalls short of the rim."""
    assert give_ground(PICKUP_WITHIN + 5.0) == 1.0 and give_ground(PICKUP_WITHIN) == 1.0
    assert give_ground(PICKUP_WITHIN / 2) == pytest.approx(0.5)
    state = driving_into(pair, from_rim=PICKUP_WITHIN / 2)
    low = sum(vars(duel_odds(state.player("away-1"), state.player("home-1"))).values())
    seed = next(s for s in range(1000) if random.Random(s).random() > low * deep_pickup(10.0))
    state, events = duel(state, random.Random(seed))
    assert events == []
    assert state.player("home-1").contain_pace == pytest.approx(
        contain_pace(state.player("away-1")) / 2)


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


def test_a_move_puts_the_duel_to_the_handle(pair):
    _, defender, holder = pair
    good, poor = rated(holder, handle=0.8), rated(holder, handle=0.2)
    gain = {h.profile.handle: move_odds(duel_odds(defender, h), defender, h).beaten
            / duel_odds(defender, h).beaten for h in (good, poor)}
    assert gain[0.8] > 2.0 > gain[0.2]  # a great handle wrong-foots his man, a poor one barely


def test_the_strip_goes_with_where_the_ball_is(pair):
    """Spec change (2026-12-30, stage 4 on-ball as bodies): a move tripled the strip odds,
    more for a poor handle (a rule). Now the ball's place does it: crossing in front of the
    defender it is nearer his hand than a protected dribble, the more so the tighter he is,
    and a man sagged off reaches it less. The handle's own risk is `duel_odds`, everywhere."""
    _, defender, holder = pair
    at = lambda gap: replace(defender, position=Point(holder.position.x - gap, holder.position.y))
    out = holder.body.radius + DRIBBLE_OUT
    assert ball_in_reach(at(GUARD_DISTANCE), holder, False) == pytest.approx(1.0)
    assert ball_in_reach(at(GUARD_DISTANCE), holder, True) \
        == pytest.approx((GUARD_DISTANCE + out) / (GUARD_DISTANCE - out))
    assert ball_in_reach(at(2.5), holder, True) > ball_in_reach(at(3.5), holder, True) > 1.0
    assert ball_in_reach(at(6.0), holder, False) < 1.0


def test_a_move_beats_only_a_defender_who_bit_on_the_run_it_left(pair):
    """User log steering_2.jsonl: rapid h/k toggles beat 17 of 21 duels. A man wiggled at
    has not moved off his spot, so the move has nothing to wrong-foot."""
    _, defender, holder = pair
    holder = rated(holder, handle=0.8)
    left, right = Point(0.0, -1.0), Point(holder.position.x, holder.position.y + 20.0)
    crossing = replace(holder, target=right, moved_from=left)  # was going left, now right
    base = duel_odds(defender, crossing).beaten
    square = replace(defender, velocity=Point(0.0, 0.0))
    sliding = replace(defender, velocity=Point(0.0, -0.5 * defender.max_speed))  # with the run
    assert move_odds(duel_odds(square, crossing), square, crossing).beaten == base
    assert move_odds(duel_odds(sliding, crossing), sliding, crossing).beaten \
        == move_odds(duel_odds(sliding, holder), sliding, holder).beaten > 2.0 * base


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
