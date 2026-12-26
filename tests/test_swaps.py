import random
from dataclasses import replace

from rogue_ball.court import Point
from rogue_ball.sim.events import MatchedUp, SwappedBack, Switched
from rogue_ball.sim.setup import five_out_vs_man
from rogue_ball.sim.state import BallDead, BallHeld, BallInFlight, Scheme
from rogue_ball.sim.swaps import AWAY, CROSS_GAP, SWAP_MIN, saving, swap_back

HZ = 20


def crossed(awareness=0.5, discipline=0.5, men=None, **changes):
    """Home has the ball with the 1; away's 2 and 5 have traded men: the guard is on the
    big and the big on the guard."""
    state = five_out_vs_man()
    men = men or {"away-2": "home-5", "away-5": "home-2"}
    players = tuple(replace(p, assignment=men.get(p.id, p.assignment),
                            profile=replace(p.profile, awareness=awareness,
                                            discipline=discipline))
                    for p in state.players)
    return replace(state, players=players, **changes)


WEAK_SIDE = {"men": {"away-2": "home-4", "away-4": "home-2"}, "ball": BallHeld("home-3")}
"""Home's 3 has the ball on the right wing; away's 2 and 4 have traded the men on the left
wing and in the left corner: both two passes away (`exposure.exposure`)."""


def ticks_to_swap(state, seed, limit=40 * HZ):
    rng = random.Random(seed)
    for t in range(limit):
        state, events = swap_back(state, rng, HZ)
        if events:
            return t, state, events
    return limit, state, []


def test_a_crossed_pair_off_the_ball_trades_back():
    state = crossed()
    assert saving(state, state.player("away-2"), state.player("away-5")) >= SWAP_MIN
    _, after, events = ticks_to_swap(state, 0)
    assert events in ([SwappedBack(state.tick, "away-2", "away-5")],
                      [MatchedUp(state.tick, "away-2", "home-2"),
                       MatchedUp(state.tick, "away-5", "home-5")])
    assert after.player("away-2").assignment == "home-2"
    assert after.player("away-5").assignment == "home-5"


def test_a_natural_matchup_does_not_trade():
    _, _, events = ticks_to_swap(five_out_vs_man(), 0)
    assert events == []


def test_no_trade_while_one_of_the_men_has_the_ball():
    _, _, events = ticks_to_swap(crossed(ball=BallHeld("home-5")), 0)
    assert events == []


def test_no_trade_in_the_break_before_the_men_are_over_half_court_or_in_a_zone():
    state = crossed()
    backcourt = replace(state, transition=True, players=tuple(
        replace(p, position=Point(60.0 + p.position.x, p.position.y)) for p in state.players))
    assert ticks_to_swap(backcourt, 0)[2] == []
    zone = replace(state, calls=state.calls.set(state.offense.opponent, Scheme.ZONE_2_3))
    assert ticks_to_swap(zone, 0)[2] == []


def test_an_aware_pair_trades_back_sooner():
    sharp = sum(ticks_to_swap(crossed(awareness=1.0), s)[0] for s in range(40))
    lost = sum(ticks_to_swap(crossed(awareness=0.0), s)[0] for s in range(40))
    assert sharp < lost


def test_a_disciplined_group_calls_the_match_up_sooner():
    sharp = sum(ticks_to_swap(on_their_men(crossed(discipline=1.0, **WEAK_SIDE)), s)[0]
                for s in range(40))
    loose = sum(ticks_to_swap(on_their_men(crossed(discipline=0.0, **WEAK_SIDE)), s)[0]
                for s in range(40))
    assert sharp < loose


def test_a_crossed_pair_switches_on_the_spot_when_their_men_cross():
    state = crossed()
    at = state.player("home-2").position
    state = replace(state, players=tuple(
        replace(p, position=Point(at.x + CROSS_GAP - 1.0, at.y)) if p.id == "home-5" else p
        for p in state.players))
    after, events = swap_back(state, random.Random(0), HZ)
    assert events == [Switched(state.tick, "away-2", "away-5")]
    assert after.player("away-2").assignment == "home-2"


def on_their_men(state):
    """Each defender stands at the man he guards: no run is free."""
    return replace(state, players=tuple(
        replace(p, position=state.player(p.assignment).position) if p.assignment else p
        for p in state.players))


def test_a_crossed_pair_away_from_the_ball_calls_the_match_up_however_far_apart_their_men():
    state = on_their_men(crossed(**WEAK_SIDE))
    assert saving(state, state.player("away-2"), state.player("away-4")) < SWAP_MIN
    _, after, events = ticks_to_swap(state, 0)
    assert events == [MatchedUp(state.tick, "away-2", "home-2"),
                      MatchedUp(state.tick, "away-4", "home-4")]
    assert after.player("away-4").assignment == "home-4"


def test_a_crossed_pair_beside_the_ball_waits_rather_than_leave_a_man_open_on_the_run():
    """User log cutfix.jsonl, 2026-12-24: a call sent two defenders 22 and 29 ft beside the
    ball, and a cutter dunked. The guard on the corner big would run 2.6 s to the wing, one
    pass from the ball at the top: the trade waits for a dead ball."""
    _, _, events = ticks_to_swap(on_their_men(crossed()), 0)
    assert events == []
    rim = Point(5.25, 25.0)
    made = BallDead(rim, rim, 0, 10, "away-1", "away-2", Point(5.25, -1.0))
    _, after, events = ticks_to_swap(on_their_men(crossed(ball=made)), 0)
    assert after.player("away-2").assignment == "home-2"


def test_the_call_deals_three_crossed_men_back_at_once():
    """The ball in the right corner: the left wing, the left corner and the top are two
    passes away, or close to it. At a dead ball all three go home at once; on the live
    ball the run to the top loses to the pass there, so the deal leaves the top's man
    where he is and trades the other two (spec change 2026-12-26, user log playing02.jsonl:
    a trade waits while the ball would beat a defender to his new man)."""
    men = {"away-1": "home-4", "away-4": "home-2", "away-2": "home-1"}
    rim = Point(5.25, 25.0)
    made = BallDead(rim, rim, 0, 10, "away-1", "away-2", Point(5.25, -1.0))
    _, after, events = ticks_to_swap(on_their_men(crossed(men=men, ball=made)), 0)
    assert len(events) == 3
    assert {d: after.player(d).assignment for d in men} == \
        {"away-1": "home-1", "away-2": "home-2", "away-4": "home-4"}
    _, after, events = ticks_to_swap(on_their_men(crossed(men=men, ball=BallHeld("home-5"))), 0)
    assert {e.defender for e in events} == {"away-1", "away-4"}
    assert after.player("away-2").assignment == "home-1"


def test_the_call_goes_while_a_pass_is_in_the_air_but_leaves_the_receiver_alone():
    to = five_out_vs_man().player("home-3").position
    in_the_air = BallInFlight("home-1", "home-3", Point(0, 0), to, 0, 20)
    state = on_their_men(crossed(men=WEAK_SIDE["men"], ball=in_the_air))
    _, _, events = ticks_to_swap(state, 0)
    assert {e.defender for e in events} == {"away-2", "away-4"}
    caught = on_their_men(crossed(men=WEAK_SIDE["men"], ball=replace(in_the_air, receiver="home-2")))
    assert ticks_to_swap(caught, 0)[2] == []


def test_the_ball_s_defender_keeps_the_handler():
    men = {"away-1": "home-5", "away-5": "home-1"}
    state = on_their_men(crossed(men=men, ball=BallHeld("home-1")))
    assert ticks_to_swap(state, 0)[2] == []


def test_a_crossed_pair_does_not_scram_with_one_man_near_the_ball():
    state = on_their_men(crossed())
    near = state.player("home-2").position
    state = replace(state, players=tuple(
        replace(p, position=Point(near.x + AWAY - 3.0, near.y)) if p.id == "home-1" else p
        for p in state.players))
    _, _, events = ticks_to_swap(state, 0)
    assert events == []


def test_the_break_calls_the_match_up_once_the_ball_is_up():
    state = replace(on_their_men(crossed(**WEAK_SIDE)), transition=True)
    _, after, events = ticks_to_swap(state, 0)
    assert {e.defender for e in events} == {"away-2", "away-4"}
    assert after.player("away-4").assignment == "home-4"


def test_the_call_leaves_a_man_cutting_at_the_rim_to_the_man_on_him():
    """User log onethru3.jsonl, 2026-12-24: the call handed a cutter from the man 10 ft
    behind him to one 24 ft off, for a dunk. A man cutting at the rim is in the action."""
    state = on_their_men(crossed())
    rim = state.basket
    cutting = replace(state, players=tuple(replace(p, target=rim) if p.id == "home-5" else p
                                           for p in state.players))
    assert ticks_to_swap(cutting, 0)[2] == []


def test_a_called_trade_waits_while_the_ball_would_beat_a_defender_to_his_new_man():
    """User log playing02.jsonl, tick 6549: as the break ended the calls sent two defenders
    30 and 36 ft across the floor on a live ball; the skip beat the big to the corner, an
    open three. Away's 4 and 5 are called on each other's corner men, the ball on the left
    wing: the 3-s runs lose to the passes, so the trade waits, and goes at a dead ball."""
    calls = (None, None, None, 5, 4)
    state = on_their_men(crossed(men={}, ball=BallHeld("home-2")))
    state = replace(state, matchups=replace(state.matchups, away=calls))
    _, _, events = ticks_to_swap(state, 0)
    assert events == []
    rim = Point(5.25, 25.0)
    made = BallDead(rim, rim, 0, 10, "away-1", "away-2", Point(5.25, -1.0))
    _, after, _ = ticks_to_swap(replace(state, ball=made), 0)
    assert after.player("away-4").assignment == "home-5"
