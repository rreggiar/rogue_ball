import random

from rogue_ball.sim.commands import Drive
from rogue_ball.sim.driving import DRIVE_STOP
from rogue_ball.sim.setup import five_out_vs_man
from rogue_ball.sim.shooting import OPEN_AT, shot_odds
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


def test_only_the_ball_handler_can_drive():
    _, (event,) = drive(seconds=0, driver="home-2")
    assert event.kind == "CommandRejected"
    assert "does not hold" in event.reason
