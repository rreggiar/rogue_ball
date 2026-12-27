"""Triple threat: a new holder has not dribbled; a fake from there keeps his dribble, a fake
after dribbling ends it; moving with the ball starts the dribble (sim/dribble.py)."""

import math
import random
from dataclasses import replace

from rogue_ball.court import Point
from rogue_ball.input import DEFAULT_KEYMAP, FakeShot, PassTo
from rogue_ball.intent import intent
from rogue_ball.options import on_ball_options
from rogue_ball.session import Session, Steering
from rogue_ball.sim.autopilot import fake_value
from rogue_ball.sim.commands import Drive, Pass, Shoot, ShotFake, Steer
from rogue_ball.sim.fake import FAKE_TICKS
from rogue_ball.sim.setup import five_out_vs_man
from rogue_ball.sim.state import BallHeld, BallInFlight, GameState, Team
from rogue_ball.sim.step import step


def _closed_out(dribbled: bool = False) -> GameState:
    """home-2 holds it on the wing; his man away-2 flies at him from 8 ft in front."""
    state = five_out_vs_man()
    man = state.player("home-2")
    a = man.position.angle_to(state.basket)
    at = Point(man.position.x + 8.0 * math.cos(a), man.position.y + 8.0 * math.sin(a))
    players = tuple(
        replace(p, position=at, velocity=Point(-math.cos(a) * p.max_speed,
                                               -math.sin(a) * p.max_speed))
        if p.id == "away-2" else p for p in state.players)
    return replace(state, players=players, ball=BallHeld("home-2", dribbled=dribbled))


def _run(state: GameState, ticks: int, rng: random.Random) -> GameState:
    for _ in range(ticks):
        state = step(state, [], rng).state
    return state


def _rejected(result) -> list[str]:
    return [e.reason for e in result.events if e.kind == "CommandRejected"]


def test_a_catch_off_a_pass_is_triple_threat():
    rng = random.Random(0)
    state = step(five_out_vs_man(), [Pass("home-1", "home-2")], rng).state
    while isinstance(state.ball, BallInFlight):
        state = step(state, [], rng).state
    assert state.ball.holder == "home-2" and state.ball.caught is not None
    assert not state.ball.dribbled and not state.ball.picked_up
    assert intent(state, state.player("home-2")) == "triple threat"


def test_a_fake_from_triple_threat_keeps_his_dribble_to_drive():
    rng = random.Random(0)
    faked = step(_closed_out(), [ShotFake("home-2")], rng)
    assert [e.kind for e in faked.events][0] == "ShotFaked"
    assert not faked.state.ball.picked_up
    state = _run(faked.state, FAKE_TICKS, rng)
    driven = step(state, [Drive("home-2")], rng)
    assert _rejected(driven) == []
    assert driven.state.ball.dribbled and not driven.state.ball.picked_up


def test_a_fake_after_dribbling_picks_up_his_dribble():
    rng = random.Random(0)
    faked = step(_closed_out(dribbled=True), [ShotFake("home-2")], rng)
    assert faked.state.ball.picked_up
    state = _run(faked.state, FAKE_TICKS, rng)
    assert _rejected(step(state, [Drive("home-2")], random.Random(0))) == [
        "he has picked up his dribble"]
    assert _rejected(step(state, [Steer("home-2", 1.0, 0.0)], random.Random(0))) == [
        "he has picked up his dribble"]
    assert _rejected(step(state, [Pass("home-2", "home-1")], random.Random(0))) == []
    assert _rejected(step(state, [Shoot("home-2")], random.Random(0))) == []


def test_steering_from_triple_threat_starts_the_dribble_and_standing_does_not():
    rng = random.Random(0)
    standing = _run(_closed_out(), 5, rng)
    assert not standing.ball.dribbled
    steered = step(_closed_out(), [Steer("home-2", 1.0, 1.0)], random.Random(0)).state
    assert steered.ball.dribbled
    stopped = step(steered, [Steer("home-2", 0.0, 0.0)], random.Random(0)).state
    assert stopped.ball.dribbled  # once started, his for the rest of the hold


def test_the_computer_fakes_only_from_triple_threat():
    """The fake pays through the drive: off the dribble it would end his dribble."""
    fresh, dribbled = _closed_out(), _closed_out(dribbled=True)
    assert fake_value(fresh, fresh.player("home-2"), 1.0) is not None
    assert fake_value(dribbled, dribbled.player("home-2"), 1.0) is None


def test_the_menu_says_when_the_fake_ends_his_dribble():
    def fake_label(state):
        labels = [o.label for o in on_ball_options(state, DEFAULT_KEYMAP, Team.HOME)]
        return next(label for label in labels if label.startswith("shot fake"))
    assert "ends dribble" not in fake_label(_closed_out())
    assert fake_label(_closed_out(dribbled=True)).endswith(", ends dribble")


def test_the_user_catches_fakes_and_then_puts_it_down_through_the_session():
    """The app's path: pass to 2, fake on the catch, then steer him away."""
    session = Session(five_out_vs_man(), random.Random(0), [], Team.HOME)
    session.act(PassTo(2))
    session.advance()
    while isinstance(session.state.ball, BallInFlight):
        session.advance()
    assert not session.state.ball.dribbled
    assert session.act(FakeShot()) == ShotFake("home-2")
    session.advance()
    for _ in range(FAKE_TICKS):
        session.advance()
    assert not session.state.ball.picked_up and not session.state.ball.dribbled
    session.steer(Steering(1.0, 1.0, True))
    session.advance()
    assert session.state.ball.dribbled and not session.state.ball.picked_up
