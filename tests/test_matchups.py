import random
from dataclasses import replace

from rogue_ball.input import CallMatchup, action_to_command
from rogue_ball.sim.commands import SetMatchup
from rogue_ball.sim.defense import switches
from rogue_ball.sim.events import CommandRejected, MatchupSet
from rogue_ball.sim.matchups import apply_matchup_call, called_man
from rogue_ball.sim.setup import five_out_vs_man
from rogue_ball.sim.state import Coverage, Team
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
    trade them (it would rather keep size on size), but the call does."""
    state = on_their_men(called(called(five_out_vs_man(), 2, 5), 5, 2))
    after = run_swaps(state)
    assert after.player("away-2").assignment == "home-5"
    assert after.player("away-5").assignment == "home-2"


def test_a_called_defender_on_his_man_is_not_traded_back_for_size():
    state = five_out_vs_man()
    men = {"away-2": "home-5", "away-5": "home-2"}
    state = on_their_men(replace(state, players=tuple(
        replace(p, assignment=men.get(p.id, p.assignment)) for p in state.players)))
    assert run_swaps(state).player("away-2").assignment == "home-2"  # uncalled: back by size
    state = called(called(state, 2, 5), 5, 2)
    assert run_swaps(state).player("away-2").assignment == "home-5"  # called: he stays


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
