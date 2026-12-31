import math
import random
from dataclasses import replace

from rogue_ball.court import Point
from rogue_ball.sim.commands import Pass, Shoot
from rogue_ball.sim.events import CommandRejected, ShotTaken
from rogue_ball.sim.gather import gathering_left, release_seconds, turn_seconds
from rogue_ball.sim.profile import Profile
from rogue_ball.sim.setup import five_out_vs_man
from rogue_ball.sim.state import BallHeld
from rogue_ball.sim.step import TICK_HZ, step


def caught(gather=None, at=None):
    """home-2 has just caught it (this tick), gathering in `gather` seconds (None: his body's)."""
    state = five_out_vs_man()
    return replace(state, ball=BallHeld("home-2", caught=state.tick if at is None else at, gather=gather))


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
    for gather in (0.3, 0.9):
        state = caught(gather)
        assert shot_tick(state) == state.tick + math.ceil(gather * TICK_HZ)


def test_a_shot_after_the_gather_goes_up_at_once():
    state = caught(0.9, at=-2 * TICK_HZ)
    assert shot_tick(state) == state.tick + 1


def test_a_holder_off_the_dribble_shoots_at_once():
    state = five_out_vs_man()  # home-1 has it from the start, not off a pass
    result = step(state, [Shoot("home-1")], random.Random(0))
    assert any(isinstance(e, ShotTaken) for e in result.events)


def test_a_gathering_shooter_is_committed():
    state = step(caught(0.9), [Shoot("home-2")], random.Random(0)).state
    assert state.ball.shot_at is not None and state.ball.picked_up
    events = step(state, [Pass("home-2", "home-1")], random.Random(0)).events
    assert any(isinstance(e, CommandRejected) for e in events)


def _caught_as(heading_off=0.0, velocity=Point(0.0, 0.0), **ratings):
    """home-2 catching where he stands, his hips `heading_off` radians off the rim, moving
    at `velocity`, with `ratings`."""
    state = caught()
    me = state.player("home-2")
    h = me.position.angle_to(state.basket) + heading_off
    me = replace(me, heading=h, hips=None, velocity=velocity, profile=Profile(**ratings))
    return replace(state, players=tuple(me if p.id == "home-2" else p for p in state.players))


def test_the_gather_is_his_body_at_the_catch():
    """(2026-12-31, feature/body-gather: the shot-ready roll is gone.) Set and square to
    the rim, he only releases; side on or back to it, he turns his hips first; running
    across, he brakes first; running into his shot costs nothing."""
    def gather(state):
        return gathering_left(state, TICK_HZ)

    set_square = _caught_as()
    me = set_square.player("home-2")
    release = release_seconds(set_square, me)
    assert math.isclose(gather(set_square), math.ceil(release * TICK_HZ) / TICK_HZ)
    side_on, back_to = _caught_as(math.pi / 2), _caught_as(math.pi)
    assert gather(set_square) < gather(side_on) < gather(back_to)
    assert math.isclose(turn_seconds(back_to, back_to.player("home-2")), math.pi / me.turn_rate)
    a = me.position.angle_to(set_square.basket)
    across = _caught_as(velocity=Point(-12.0 * math.sin(a), 12.0 * math.cos(a)))
    assert gather(across) >= release + 12.0 / me.acceleration - 1.0 / TICK_HZ
    into = _caught_as(velocity=Point(8.0 * math.cos(a), 8.0 * math.sin(a)))
    assert gather(into) == gather(set_square)


def test_a_better_shooter_releases_quicker():
    """home-2 stands behind the arc: his three sets his release."""
    assert (gathering_left(_caught_as(three=0.9), TICK_HZ) < gathering_left(_caught_as(), TICK_HZ)
            < gathering_left(_caught_as(three=0.1), TICK_HZ))


def _catching_on_the_move(speed):
    """home-2 has just caught it 10 ft out, running straight at the rim at `speed` ft/s."""
    state = caught()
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
    for _ in range(state.ball.shot_at - state.tick - 1):
        state = step(state, [], random.Random(0)).state
    gone = state.player("home-2").position.distance_to(state.basket)
    assert CUT_STOP - 0.5 <= gone < start - 3.0


def test_a_man_caught_standing_still_gathers_where_he_stands():
    state = _catching_on_the_move(0.0)
    before = state.player("home-2").position
    state = step(state, [Shoot("home-2")], random.Random(0)).state
    assert not state.ball.stride
    for _ in range(state.ball.shot_at - state.tick - 1):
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
    state = caught()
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
