import math
import random
from dataclasses import replace

from rogue_ball.sim.commands import Pass, Shoot
from rogue_ball.sim.events import CommandRejected, ShotTaken
from rogue_ball.sim.gather import (
    READY_GATHER,
    READY_SHARE,
    UNREADY_GATHER,
    ready_odds,
)
from rogue_ball.sim.profile import Profile
from rogue_ball.sim.setup import five_out_vs_man
from rogue_ball.sim.state import BallHeld
from rogue_ball.sim.step import TICK_HZ, step


def caught(ready, at=None):
    """home-2 has just caught it (this tick), ready or not."""
    state = five_out_vs_man()
    return replace(state, ball=BallHeld("home-2", caught=state.tick if at is None else at, ready=ready))


def shot_tick(state, rng=None):
    """Press shoot now; the tick the shot goes up."""
    rng = rng or random.Random(0)
    commands = [Shoot("home-2")]
    for _ in range(3 * TICK_HZ):
        result = step(state, commands, rng)
        commands, state = [], result.state
        for e in result.events:
            if isinstance(e, ShotTaken):
                return e.tick
    raise AssertionError("no shot")


def test_a_shot_on_the_catch_waits_for_the_gather():
    for ready, gather in ((True, READY_GATHER), (False, UNREADY_GATHER)):
        state = caught(ready)
        assert shot_tick(state) == state.tick + math.ceil(gather * TICK_HZ)


def test_a_shot_after_the_gather_goes_up_at_once():
    state = caught(False, at=-2 * TICK_HZ)
    assert shot_tick(state) == state.tick + 1


def test_a_holder_off_the_dribble_shoots_at_once():
    state = five_out_vs_man()  # home-1 has it from the start, not off a pass
    result = step(state, [Shoot("home-1")], random.Random(0))
    assert any(isinstance(e, ShotTaken) for e in result.events)


def test_a_gathering_shooter_is_committed():
    state = step(caught(False), [Shoot("home-2")], random.Random(0)).state
    assert state.ball.shot_at is not None and state.ball.picked_up
    events = step(state, [Pass("home-2", "home-1")], random.Random(0)).events
    assert any(isinstance(e, CommandRejected) for e in events)


def test_an_average_catcher_is_ready_at_the_share_and_skill_and_confidence_raise_it():
    state = caught(False)
    assert math.isclose(ready_odds(state, "home-2"), READY_SHARE)

    def with_profile(**ratings):
        players = tuple(replace(p, profile=Profile(**ratings)) if p.id == "home-2" else p
                        for p in state.players)
        return ready_odds(replace(state, players=players), "home-2")

    assert with_profile(three=0.9) > READY_SHARE  # home-2 stands behind the arc
    assert with_profile(confidence=0.9) > READY_SHARE
    assert with_profile(three=0.1, confidence=0.1) < READY_SHARE
