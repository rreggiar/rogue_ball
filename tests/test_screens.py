import math
import random
from dataclasses import replace

from rogue_ball.court import Point
from rogue_ball.sim.screens import BLINDSIDE_HOLD, SCREEN_HOLD, end_screen, hold_ticks
from rogue_ball.sim.setup import five_out_vs_man
from rogue_ball.sim.step import step


def _with(state, pid, **changes):
    return replace(state, players=tuple(replace(p, **changes) if p.id == pid else p
                                        for p in state.players))


def _run_until(state, rng, kind, ticks=200):
    for _ in range(ticks):
        result = step(state, [], rng)
        state = result.state
        hits = [e for e in result.events if e.kind == kind]
        if hits:
            return state, hits
    raise AssertionError(f"no {kind} in {ticks} ticks")


def _ball_screen(state):
    """home-5 screens for the handler home-1, on his right."""
    return _with(state, "home-5", screen_for="home-1", screen_side="right")


def _use_screen(state):
    """The handler runs off the screener's hip toward the rim."""
    handler, screener = state.player("home-1"), state.player("home-5")
    through = Point(2 * screener.position.x - handler.position.x,
                    2 * screener.position.y - handler.position.y)
    return _with(state, "home-1", target=through)


def test_screener_sets_beside_the_handlers_defender():
    state, rng = _ball_screen(five_out_vs_man()), random.Random(0)
    state, (event,) = _run_until(state, rng, "ScreenSet")
    screener, defender = state.player("home-5"), state.player("away-1")
    assert event.screener == "home-5" and event.screened_for == "home-1"
    assert screener.screen_set and screener.position.distance_to(defender.position) < 4.0


def test_screen_catches_the_handlers_defender_not_the_screeners():
    state, rng = _ball_screen(five_out_vs_man()), random.Random(0)
    state, _ = _run_until(state, rng, "ScreenSet")
    state = _use_screen(state)
    state, (event,) = _run_until(state, rng, "Screened", ticks=60)
    assert event.defender == "away-1" and event.screener == "home-5"
    assert event.hold_ticks in (SCREEN_HOLD, BLINDSIDE_HOLD)
    held_at = state.player("away-1").position
    for _ in range(event.hold_ticks - 1):
        state = step(state, [], rng).state
        assert state.player("away-1").position == held_at
    for _ in range(60):
        result = step(state, [], rng)
        state = result.state
        assert not any(e.kind == "Screened" and e.defender == "away-1" for e in result.events)
        assert not any(e.kind == "Screened" and e.defender == "away-5" for e in result.events)


def test_blindside_screen_holds_longer():
    defender = five_out_vs_man().player("away-1")
    ahead = Point(defender.position.x + 2 * math.cos(defender.heading),
                  defender.position.y + 2 * math.sin(defender.heading))
    behind = Point(2 * defender.position.x - ahead.x, 2 * defender.position.y - ahead.y)
    assert hold_ticks(defender, ahead) == SCREEN_HOLD
    assert hold_ticks(defender, behind) == BLINDSIDE_HOLD > SCREEN_HOLD


def test_end_screen_frees_the_screener():
    state, rng = _ball_screen(five_out_vs_man()), random.Random(0)
    state, _ = _run_until(state, rng, "ScreenSet")
    state = end_screen(state, "home-5")
    assert state.player("home-5").screen_for is None
    assert not state.player("home-5").screen_set
