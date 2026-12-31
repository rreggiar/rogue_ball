"""The ball's guard reads a ball screen over or under (sim/chase.py)."""

import random
from dataclasses import replace

from rogue_ball.bench import ScreenUser
from rogue_ball.sim import chase, screens
from rogue_ball.sim.commands import CallPlay, SetCoverage
from rogue_ball.sim.plays import load_playbook
from rogue_ball.sim.setup import five_out_vs_man
from rogue_ball.sim.state import Coverage, Team
from rogue_ball.sim.step import step

HIGH = load_playbook()["high pick and roll"]


def _with(state, pid, **profile):
    return replace(state, players=tuple(
        replace(p, profile=replace(p.profile, **profile)) if p.id == pid else p
        for p in state.players))


def _screen_window(coverage, shooter: float, seed: int = 0):
    """The high PnR against `coverage`, home-1 a `shooter` (his three and moving; his
    finishing the other way), his man a sharp reader. Each state while home-5's screen is
    set and home-1 has not come level with it, with the events so far."""
    state = _with(five_out_vs_man(), "home-1", three=shooter, moving=shooter,
                  finishing=1.0 - shooter)
    state = _with(state, "away-1", awareness=1.0, discipline=1.0)
    rng = random.Random(seed)
    commands = [SetCoverage(Team.AWAY, coverage), CallPlay(Team.HOME, HIGH)]
    events, user = [], ScreenUser()
    for _ in range(120):
        result = step(state, commands, rng)
        state, commands = result.state, user(result.state, result.events)
        events.extend(result.events)
        if chase.ball_screen_read(state, state.player("away-1"), state.player("home-1")):
            yield state, events


def _screened(events, defender):
    return [e for e in events if e.kind == "Screened" and e.defender == defender]


def test_a_ball_screen_read_is_over_or_under_never_a_top_lock():
    d, man = five_out_vs_man().player("away-1"), five_out_vs_man().player("home-1")
    rng = random.Random(0)
    assert {chase.pick(d, man, rng, chase.BALL_TECHNIQUES) for _ in range(200)} \
        == {"trail", "under"}


def test_a_sharp_guard_goes_under_for_a_man_who_cannot_shoot_and_the_screen_misses_him():
    """Spec change (refactor/physics-core, 2026-12-30): the under spot within 0.01 ft, not
    equal; the handler shaving the screen nudges the screener a hair after the guard's
    target is set that tick (0.0007 ft at tick 79), and he steps back onto his spot.
    Spec change 2026-12-31, feature/stance-gait: within 0.02 ft. In the stance gait the
    screener is still settling onto his spot when the read starts (0.017 ft off it, 0.8 ft/s
    at tick 71), so the spot he moves is 0.015 ft from the one the guard set that tick; the
    guard's target still follows the screener's body.
    Spec change 2026-12-31, feature/screen-set-snap: within a tick's step at STANDING. The
    screen sets once he has braked below STANDING, no longer by zeroing his velocity, so a
    set screener still sheds the last of his run (0.097 ft in the tick at 72) after the
    guard's target is set that tick."""
    window = list(_screen_window(Coverage.DROP, shooter=0.0))
    assert window
    for state, _ in window:
        guard = state.player("away-1")
        assert guard.chase == "under"
        if guard.held_until <= state.tick:
            assert guard.target.distance_to(chase.under_spot(state, state.player("home-5"))) \
                < screens.STANDING / 20
    _, events = window[-1]
    assert _screened(events, "away-1") == []


def test_a_sharp_guard_goes_over_for_a_shooter():
    window = list(_screen_window(Coverage.DROP, shooter=1.0))
    assert window
    assert all(state.player("away-1").chase == "trail" for state, _ in window)


def test_switch_blitz_and_ice_leave_no_read():
    for coverage in (Coverage.SWITCH, Coverage.BLITZ, Coverage.ICE):
        assert list(_screen_window(coverage, shooter=0.0)) == []
