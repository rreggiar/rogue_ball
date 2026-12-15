import random
from dataclasses import replace

from rogue_ball.sim.commands import Drive
from rogue_ball.sim.driving import DRIVE_STOP
from rogue_ball.sim.setup import ARCHETYPES, five_out_vs_man
from rogue_ball.sim.shooting import OPEN_AT, shot_odds
from rogue_ball.sim.state import BallHeld
from rogue_ball.sim.step import TICK_HZ, step


def drive(seconds: float = 3.0, driver: str = "home-1"):
    state = five_out_vs_man()
    rng = random.Random(0)
    result = step(state, [Drive(driver)], rng)
    events = result.events
    state = result.state
    for _ in range(int(seconds * TICK_HZ)):
        state = step(state, [], rng).state
    return state, events


def test_driver_reaches_the_rim_zone():
    state, (event,) = drive()
    assert event.kind == "DriveStarted"
    driver = state.player("home-1")
    assert driver.position.distance_to(state.basket) <= DRIVE_STOP + 0.2
    assert shot_odds(state, "home-1").zone == "rim"


def test_on_ball_defender_follows_the_drive():
    state, _ = drive()
    odds = shot_odds(state, "home-1")
    assert odds.contest < OPEN_AT


def _drive_at(slot: int, seed: int) -> float | None:
    """Contest on home-1's drive, when he reaches the rim zone, with his on-ball defender
    built like slot `slot`; None if he never gets there (stripped)."""
    kind = ARCHETYPES[slot]
    state = five_out_vs_man()
    state = replace(state, players=tuple(
        replace(p, body=kind.body, max_speed=kind.max_speed, acceleration=kind.acceleration,
                turn_rate=kind.turn_rate) if p.id == "away-1" else p for p in state.players))
    rng = random.Random(seed)
    state = step(state, [Drive("home-1")], rng).state
    for _ in range(int(4.0 * TICK_HZ)):
        state = step(state, [], rng).state
        driver = state.player("home-1")
        if not isinstance(state.ball, BallHeld) or state.ball.holder != driver.id:
            return None
        if driver.position.distance_to(state.basket) <= DRIVE_STOP + 0.2:
            return shot_odds(state, "home-1").contest
    return None


def _mean_contest(slot: int, seeds: int = 20) -> float:
    contests = [c for c in (_drive_at(slot, k) for k in range(seeds)) if c is not None]
    return sum(contests) / len(contests)


def test_a_quick_guard_beats_a_slow_big_off_the_dribble():
    """The duel's odds, not a rule: a slow big is beaten more often, so on average the
    driver arrives at the rim far more open than against a guard his size."""
    assert _mean_contest(5) > _mean_contest(1) + 2.0


def test_only_the_ball_handler_can_drive():
    _, (event,) = drive(seconds=0, driver="home-2")
    assert event.kind == "CommandRejected"
    assert "does not hold" in event.reason
