import random
from dataclasses import replace

from rogue_ball.court import Point
from rogue_ball.sim.events import MatchedUp, SwappedBack, Switched
from rogue_ball.sim.setup import five_out_vs_man
from rogue_ball.sim.state import BallHeld, BallInFlight, Scheme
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
    sharp = sum(ticks_to_swap(on_their_men(crossed(discipline=1.0)), s)[0] for s in range(40))
    loose = sum(ticks_to_swap(on_their_men(crossed(discipline=0.0)), s)[0] for s in range(40))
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
    state = on_their_men(crossed())
    assert saving(state, state.player("away-2"), state.player("away-5")) < SWAP_MIN
    _, after, events = ticks_to_swap(state, 0)
    assert events == [MatchedUp(state.tick, "away-2", "home-2"),
                      MatchedUp(state.tick, "away-5", "home-5")]
    assert after.player("away-5").assignment == "home-5"


def test_the_call_deals_three_crossed_men_back_at_once():
    men = {"away-2": "home-5", "away-5": "home-4", "away-4": "home-2"}
    _, after, events = ticks_to_swap(on_their_men(crossed(men=men)), 0)
    assert len(events) == 3
    assert {d: after.player(d).assignment for d in men} == \
        {"away-2": "home-2", "away-4": "home-4", "away-5": "home-5"}


def test_the_call_goes_while_a_pass_is_in_the_air_but_leaves_the_receiver_alone():
    in_the_air = BallInFlight("home-1", "home-3", Point(0, 0), Point(0, 0), 0, 20)
    state = on_their_men(crossed(ball=in_the_air))
    _, _, events = ticks_to_swap(state, 0)
    assert {e.defender for e in events} == {"away-2", "away-5"}
    caught = on_their_men(crossed(ball=replace(in_the_air, receiver="home-2")))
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
    state = replace(on_their_men(crossed()), transition=True)
    _, after, events = ticks_to_swap(state, 0)
    assert {e.defender for e in events} == {"away-2", "away-5"}
    assert after.player("away-5").assignment == "home-5"


def test_the_call_leaves_a_man_cutting_at_the_rim_to_the_man_on_him():
    """User log onethru3.jsonl, 2026-12-24: the call handed a cutter from the man 10 ft
    behind him to one 24 ft off, for a dunk. A man cutting at the rim is in the action."""
    state = on_their_men(crossed())
    rim = state.basket
    cutting = replace(state, players=tuple(replace(p, target=rim) if p.id == "home-5" else p
                                           for p in state.players))
    assert ticks_to_swap(cutting, 0)[2] == []
