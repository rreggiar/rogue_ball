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


def _catching_on_the_move(speed):
    """home-2 has just caught it 10 ft out, running straight at the rim at `speed` ft/s."""
    from rogue_ball.court import Point

    state = caught(False)
    rim = state.basket
    at = Point(rim.x + 10.0, rim.y)
    a = at.angle_to(rim)
    me = replace(state.player("home-2"), position=at, target=rim,
                 velocity=Point(speed * math.cos(a), speed * math.sin(a)))
    return replace(state, players=tuple(me if p.id == "home-2" else p for p in state.players))


def test_a_man_caught_going_at_the_rim_gathers_in_his_steps_to_it():
    """A cutter does not stop dead to gather: he keeps going at the rim and goes up nearer
    it, no nearer than CUT_STOP."""
    from rogue_ball.sim.driving import CUT_STOP

    state = _catching_on_the_move(12.0)
    start = state.player("home-2").position.distance_to(state.basket)
    state = step(state, [Shoot("home-2")], random.Random(0)).state
    assert state.ball.stride
    for _ in range(math.ceil(UNREADY_GATHER * TICK_HZ) - 2):
        state = step(state, [], random.Random(0)).state
    gone = state.player("home-2").position.distance_to(state.basket)
    assert CUT_STOP - 0.5 <= gone < start - 3.0


def test_a_man_caught_standing_still_gathers_where_he_stands():
    state = _catching_on_the_move(0.0)
    before = state.player("home-2").position
    state = step(state, [Shoot("home-2")], random.Random(0)).state
    assert not state.ball.stride
    for _ in range(math.ceil(UNREADY_GATHER * TICK_HZ) - 2):
        state = step(state, [], random.Random(0)).state
    assert state.player("home-2").position == before


def _speeds(state, pid, ticks):
    """`pid`'s speed now and after each of `ticks` steps with no commands."""
    speeds = []
    for _ in range(ticks + 1):
        v = state.player(pid).velocity
        speeds.append(math.hypot(v.x, v.y))
        state = step(state, [], random.Random(0)).state
    return speeds


def test_a_man_caught_on_a_run_away_from_the_rim_brakes_through_his_gather_and_shoots():
    """Stage 1b (docs/physicality_eval.md): a shot on the catch from a run across the
    floor is not in stride; he pulls up at his acceleration, never faster, comes to rest
    within his braking distance, and the shot still goes."""
    from rogue_ball.court import Point

    state = caught(False)
    rim = state.basket
    at = Point(rim.x + 22.0, rim.y - 8.0)
    me = replace(state.player("home-2"), position=at, target=Point(at.x, at.y + 20.0),
                 velocity=Point(0.0, 12.0))
    state = replace(state, players=tuple(me if p.id == "home-2" else p for p in state.players))
    shooting = step(state, [Shoot("home-2")], random.Random(0)).state
    assert shooting.ball.picked_up and not shooting.ball.stride
    speeds = _speeds(shooting, "home-2", 12)
    brake = me.acceleration / TICK_HZ
    assert all(0.0 <= a - b <= brake + 1e-9 for a, b in zip(speeds, speeds[1:]))
    assert speeds[0] > 0.0 and speeds[-1] == 0.0
    assert shot_tick(state) is not None


def test_a_shot_in_stride_still_goes():
    state = _catching_on_the_move(12.0)
    assert shot_tick(state) is not None
