import random
from dataclasses import replace

from rogue_ball.court import Point
from rogue_ball.input import CallMatchup, action_to_command
from rogue_ball.sim.commands import SetMatchup
from rogue_ball.sim.defense import switches
from rogue_ball.sim.events import CommandRejected, MatchupSet
from rogue_ball.sim.matchups import apply_matchup_call, called_man
from rogue_ball.sim.setup import five_out_vs_man
from rogue_ball.sim.state import BallDead, BallHeld, Coverage, Team
from rogue_ball.sim.step import step
from rogue_ball.sim.swaps import swap_back

HZ = 20
AWAY = Team.AWAY


def called(state, defender, man):
    return apply_matchup_call(state, SetMatchup(AWAY, defender, man))[0]


def on_their_men(state):
    """Each defender stands at the man he guards."""
    return replace(state, players=tuple(
        replace(p, position=state.player(p.assignment).position) if p.assignment else p
        for p in state.players))


def run_swaps(state, seed=0, limit=40 * HZ):
    rng = random.Random(seed)
    for _ in range(limit):
        state, _ = swap_back(state, rng, HZ)
    return state


def test_a_call_is_a_standing_call_with_an_event():
    state = five_out_vs_man()
    after, event = apply_matchup_call(state, SetMatchup(AWAY, 2, 5))
    assert after.matchups[AWAY] == (None, 5, None, None, None)
    assert event == MatchupSet(state.tick, "away", (None, 5, None, None, None))
    assert called_man(after, after.player("away-2")) == "home-5"
    assert called_man(after, after.player("away-5")) is None


def test_calling_a_called_man_hands_his_old_defender_the_new_one_s_call():
    state = called(called(five_out_vs_man(), 2, 5), 5, 2)
    state = called(state, 3, 5)
    assert state.matchups[AWAY] == (None, None, 5, None, 2)


def test_no_call_clears_one_defender_and_bad_slots_are_rejected():
    state = called(called(five_out_vs_man(), 2, 5), 2, None)
    assert state.matchups[AWAY] == (None,) * 5
    _, event = apply_matchup_call(state, SetMatchup(AWAY, 6, 1))
    assert isinstance(event, CommandRejected)


def test_the_step_takes_the_call():
    result = step(five_out_vs_man(), [SetMatchup(AWAY, 2, 5)], random.Random(0))
    assert result.state.matchups[AWAY][1] == 5
    assert any(isinstance(e, MatchupSet) for e in result.events)


def test_called_defenders_take_their_men_off_the_ball():
    """A guard called on the big and the big on the guard: the natural fit would never
    trade them (it would rather keep size on size), but the call does, at the first dead
    ball: on the live ball a pass beats the 38-ft runs (spec change 2026-12-26, user log
    playing02.jsonl)."""
    state = on_their_men(called(called(five_out_vs_man(), 2, 5), 5, 2))
    assert run_swaps(state).player("away-2").assignment == "home-2"
    rim = Point(5.25, 25.0)
    state = replace(state, ball=BallDead(rim, rim, 0, 10, "away-1", "away-2", Point(5.25, -1.0)))
    after = run_swaps(state)
    assert after.player("away-2").assignment == "home-5"
    assert after.player("away-5").assignment == "home-2"


def test_a_called_defender_on_his_man_is_not_traded_back_for_size():
    """Two passes away (the ball on the right wing), the 2 and 4 crossed on the left."""
    state = replace(five_out_vs_man(), ball=BallHeld("home-3"))
    men = {"away-2": "home-4", "away-4": "home-2"}
    state = on_their_men(replace(state, players=tuple(
        replace(p, assignment=men.get(p.id, p.assignment)) for p in state.players)))
    assert run_swaps(state).player("away-2").assignment == "home-2"  # uncalled: back by size
    state = called(called(state, 2, 4), 4, 2)
    assert run_swaps(state).player("away-2").assignment == "home-4"  # called: he stays


def test_a_screen_between_a_called_pair_does_not_switch_them_off_their_men():
    state = called(called(five_out_vs_man(), 2, 5), 5, 2)
    men = {"away-2": "home-5", "away-5": "home-2"}
    state = replace(state, players=tuple(
        replace(p, assignment=men.get(p.id, p.assignment),
                screen_for="home-2" if p.id == "home-5" else p.screen_for)
        for p in state.players))
    assert not switches(state, state.player("home-5"))
    switch = replace(state, calls=state.calls.set_coverage(AWAY, Coverage.SWITCH))
    assert switches(switch, switch.player("home-5"))  # a switch call still switches


def test_the_user_s_matchup_key_path_becomes_the_command():
    action = CallMatchup(2, 5)
    assert action_to_command(five_out_vs_man(), action, AWAY) == SetMatchup(AWAY, 2, 5)


def test_the_break_deals_a_called_man_when_he_costs_little_of_the_race():
    from rogue_ball.sim.transition import match_up

    state = five_out_vs_man()
    state = replace(state, players=tuple(replace(p, assignment=None) for p in state.players))
    far = called(state, 2, 3)  # home-3 is on the other wing: the race wins
    assert match_up(far, list(far.team(AWAY)))["away-2"] == "home-2"
    middle = Point(20.0, 25.0)  # both wings about as far: the call wins
    state = replace(state, players=tuple(
        replace(p, position=middle) if p.id in ("away-2", "away-3") else p for p in state.players))
    state = called(state, 2, 3)
    assert match_up(state, list(state.team(AWAY)))["away-2"] == "home-3"


def _near_the_ball():
    """Home's 1 has the ball; away's 2 is called on home-1's neighbour home-2, set 6 ft from
    the ball, but away-3 guards him and away-2 guards home-3."""
    state = called(five_out_vs_man(), 2, 2)
    ball = state.player("home-1").position
    men = {"away-2": "home-3", "away-3": "home-2"}
    state = replace(state, players=tuple(
        replace(p, assignment=men.get(p.id, p.assignment),
                position=Point(ball.x, ball.y + 6.0) if p.id == "home-2" else p.position)
        for p in state.players))
    return on_their_men(state)


def test_a_called_man_near_the_ball_is_traded_back_once_the_run_is_safe():
    """User log matchups.jsonl, 2026-12-24: a call on the other team's handler held 21% of
    the time 4-8 s into the trip, as he was always near the ball. Near it, he is still
    given back to his called defender, but not on a run the ball would beat (spec change
    2026-12-26, user log playing02.jsonl): with him 6 ft from the ball and his called
    defender across the floor, the trade waits; at a dead ball it goes."""
    state = _near_the_ball()
    assert run_swaps(state).player("away-2").assignment == "home-3"
    rim = Point(5.25, 25.0)
    state = replace(state, ball=BallDead(rim, rim, 0, 10, "away-1", "away-2", Point(5.25, -1.0)))
    assert run_swaps(state).player("away-2").assignment == "home-2"


def test_the_call_is_made_at_a_dead_ball():
    """An inbound: there is no action, so even the man with the ball is dealt. Away's 2 is
    called on home-1, whom away-1 guards: on a live ball away-1 keeps him."""
    from rogue_ball.sim.state import BallOut

    state = on_their_men(called(five_out_vs_man(), 2, 1))
    assert run_swaps(state).player("away-2").assignment == "home-2"
    out = replace(state, ball=BallOut("home-1", "home-2", Point(47.0, 0.0), state.tick))
    assert run_swaps(out).player("away-2").assignment == "home-1"


def test_a_trade_onto_a_standing_call_comes_within_a_second_mostly():
    """The call is talked through before the trip: CALLED_RATE, not CALL_RATE (at 0.5/s,
    about 40% of trades would come within a second)."""
    from rogue_ball.sim.state import BallOut

    state = on_their_men(called(five_out_vs_man(), 2, 1))
    state = replace(state, ball=BallOut("home-1", "home-2", Point(47.0, 0.0), state.tick))
    quick = sum(run_swaps(state, seed, limit=HZ).player("away-2").assignment == "home-1"
                for seed in range(40))
    assert quick >= 28
