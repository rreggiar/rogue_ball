import random

import pytest

from rogue_ball.fastcopy import replace
from rogue_ball.sim.commands import CallPlay
from rogue_ball.sim.defense import goal_side
from rogue_ball.sim.events import KnockedLoose, PickedUp
from rogue_ball.sim.onball import _guard, press_standing, stand_risk
from rogue_ball.sim.plays import load_playbook
from rogue_ball.sim.setup import five_out_vs_man
from rogue_ball.sim.stall import (
    HARRIED,
    STALL_FROM,
    STALL_FULL,
    count_stall,
    harried,
    stall,
    standing,
)
from rogue_ball.sim.state import BallHeld, Team
from rogue_ball.sim.step import TICK_HZ, step


def _stood(state, seconds):
    """home-1 has stood on it `seconds`."""
    return replace(state, stand=("home-1", state.tick - round(seconds * TICK_HZ)))


def _on_him(state, feet=1.5):
    """His man up on him, goal side."""
    at = goal_side(state.player("home-1").position, state.basket, feet)
    return replace(state, players=tuple(replace(p, position=at, target=at)
                                        if p.id == "away-1" else p for p in state.players))


def test_the_count_starts_when_he_stands_and_restarts_with_a_new_holder():
    state = count_stall(five_out_vs_man())
    assert state.stand == ("home-1", state.tick)
    later = count_stall(replace(state, tick=state.tick + 30))
    assert later.stand == state.stand  # still standing: the same count
    caught = count_stall(replace(later, ball=BallHeld("home-2")))
    assert caught.stand == ("home-2", later.tick)


def test_the_stall_is_nothing_until_stall_from_then_full_at_stall_full():
    state = five_out_vs_man()
    assert stall(_stood(state, STALL_FROM), TICK_HZ) == 0.0
    assert stall(_stood(state, (STALL_FROM + STALL_FULL) / 2), TICK_HZ) == pytest.approx(0.5)
    assert stall(_stood(state, STALL_FULL + 3), TICK_HZ) == 1.0


def test_waiting_on_a_play_run_through_him_is_not_standing():
    state = five_out_vs_man()
    assert standing(state, state.player("home-1"))
    played = step(state, [CallPlay(Team.HOME, load_playbook()["high pick and roll"])],
                  random.Random(0)).state
    assert not standing(played, played.player("home-1"))


def test_a_pass_out_of_a_full_stall_is_harried_only_with_a_man_on_him():
    state = _stood(five_out_vs_man(), STALL_FULL)
    holder = state.player("home-1")
    assert harried(_on_him(state), holder, TICK_HZ) == pytest.approx(1 + HARRIED)
    assert harried(_on_him(state, feet=8.0), holder, TICK_HZ) == 1.0
    assert harried(_on_him(five_out_vs_man()), holder, TICK_HZ) == 1.0  # just caught it


def test_his_man_goes_at_a_standing_holder_and_wins_at_the_duels_odds():
    """Fully stalled with his man on him, the reach-in comes on the duel's schedule: some
    take it (strip odds), more make a dribbler pick it up (pickup odds). Not before the
    stall: a man who has just stopped is not challenged."""
    fresh, full = _on_him(_stood(five_out_vs_man(), 0.0)), _on_him(_stood(five_out_vs_man(),
                                                                          STALL_FULL))
    dribbled = replace(full, ball=replace(full.ball, dribbled=True))
    kinds = {"fresh": [], "full": [], "dribbled": []}
    for seed in range(2000):
        for name, s in (("fresh", fresh), ("full", full), ("dribbled", dribbled)):
            _, events = press_standing(s, random.Random(seed))
            kinds[name].extend(type(e) for e in events)
    assert kinds["fresh"] == []
    # spec (feature/ball-bounce): a strip knocks it loose (sim/carom.py); the race decides
    assert KnockedLoose in kinds["full"] and PickedUp not in kinds["full"]
    assert kinds["dribbled"].count(PickedUp) > kinds["dribbled"].count(KnockedLoose) > 0


def test_a_stand_risks_nothing_fresh_or_unguarded_and_more_the_longer_he_stands():
    s = five_out_vs_man()
    s = replace(s, ball=BallHeld("home-1"))
    far = _stood(s, STALL_FULL)
    if _guard(far, far.player("home-1")) is None:
        assert stand_risk(far, far.player("home-1"), 1.5) == 0.0
    near = _on_him(s)
    assert stand_risk(_stood(near, 0.0), near.player("home-1"), 1.0) == 0.0
    early = stand_risk(_stood(near, STALL_FROM), near.player("home-1"), 1.5)
    late = stand_risk(_stood(near, STALL_FULL), near.player("home-1"), 1.5)
    assert 0.0 < early < late


def test_a_stand_risks_only_the_strips_the_defense_comes_up_with(monkeypatch):
    """stand_risk is the chance he loses the ball: a strip the offense gets back is not."""
    from rogue_ball.sim import onball

    near = _stood(_on_him(replace(five_out_vs_man(), ball=BallHeld("home-1"))), STALL_FULL)
    priced = stand_risk(near, near.player("home-1"), 1.5)
    monkeypatch.setattr(onball, "STRIP_LOST", 1.0)  # every strip a steal, as before ball bounce
    assert 0.0 < priced < stand_risk(near, near.player("home-1"), 1.5)
