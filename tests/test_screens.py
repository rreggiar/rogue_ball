import math
import random
from dataclasses import replace

from rogue_ball.court import Point
from rogue_ball.sim.screens import (
    BLINDSIDE_HOLD,
    SCREEN_HOLD,
    catch_on_screens,
    end_screen,
    hold_ticks,
)
from rogue_ball.sim.setup import ARCHETYPES, five_out_vs_man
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
    weight = ARCHETYPES[5].body.weight_lb / ARCHETYPES[1].body.weight_lb  # the 5 on the 1
    assert event.hold_ticks in (round(SCREEN_HOLD * weight), round(BLINDSIDE_HOLD * weight))
    held_at = state.player("away-1").position
    for _ in range(event.hold_ticks - 1):
        state = step(state, [], rng).state
        assert state.player("away-1").position == held_at
    for _ in range(60):
        result = step(state, [], rng)
        state = result.state
        assert not any(e.kind == "Screened" and e.defender == "away-1" for e in result.events)
        assert not any(e.kind == "Screened" and e.defender == "away-5" for e in result.events)


def _screener_at(state, at, slot=1, **ratings):
    """home-`slot` standing at `at`, with these ratings."""
    s = state.player(f"home-{slot}")
    return replace(s, position=at, profile=replace(s.profile, **ratings))


def test_blindside_screen_holds_longer():
    state = five_out_vs_man()
    defender = state.player("away-1")
    ahead = Point(defender.position.x + 2 * math.cos(defender.heading),
                  defender.position.y + 2 * math.sin(defender.heading))
    behind = Point(2 * defender.position.x - ahead.x, 2 * defender.position.y - ahead.y)
    assert hold_ticks(defender, _screener_at(state, ahead)) == SCREEN_HOLD
    assert hold_ticks(defender, _screener_at(state, behind)) == BLINDSIDE_HOLD > SCREEN_HOLD


def test_a_heavy_skilled_screener_holds_longer_and_an_aware_defender_slips_it():
    state = five_out_vs_man()
    defender = state.player("away-1")
    ahead = Point(defender.position.x + 2 * math.cos(defender.heading),
                  defender.position.y + 2 * math.sin(defender.heading))
    assert hold_ticks(defender, _screener_at(state, ahead, slot=5)) > SCREEN_HOLD
    assert hold_ticks(defender, _screener_at(state, ahead, screening=1.0)) > SCREEN_HOLD
    aware = replace(defender, profile=replace(defender.profile, awareness=1.0))
    assert hold_ticks(aware, _screener_at(state, ahead)) < SCREEN_HOLD


def test_end_screen_frees_the_screener():
    state, rng = _ball_screen(five_out_vs_man()), random.Random(0)
    state, _ = _run_until(state, rng, "ScreenSet")
    state = end_screen(state, "home-5")
    assert state.player("home-5").screen_for is None
    assert not state.player("home-5").screen_set


def test_two_screens_side_by_side_catch_a_defender_once_each():
    """Seed 56 cvc: two set screens half a foot apart traded a defender back and forth every
    tick (one remembered screener at a time) and pinned him for seven seconds. (Spec change,
    2026-12-18: a ball screen is talked through, so the first hold is the event's own,
    not a blindside one recomputed here.)"""
    state = five_out_vs_man()
    d = state.player("away-1")
    beyond = Point(d.position.x - 6.0, d.position.y)  # where he is trying to go
    state = _with(state, "away-1", target=beyond)
    for slot, dy in ((2, -0.25), (5, 0.25)):
        state = _with(state, f"home-{slot}", position=Point(d.position.x - 2.0, d.position.y + dy),
                      screen_for="home-1", screen_set=True)
    caught = []
    for tick in range(state.tick, state.tick + 60):
        state, events = catch_on_screens(replace(state, tick=tick))
        caught += [(e.tick, e.screener, e.hold_ticks) for e in events if e.defender == "away-1"]
    assert sorted(c[1] for c in caught) == ["home-2", "home-5"]
    first_hold_ends = caught[0][0] + caught[0][2]
    assert caught[1][0] >= first_hold_ends
