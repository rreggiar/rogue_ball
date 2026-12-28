import pytest

from rogue_ball.clock import FixedStepClock, MenuPause, pause_on_timeout
from rogue_ball.sim.events import PassCaught, TimeoutCalled


def test_steps_match_elapsed_time():
    clock = FixedStepClock(step_seconds=1 / 20)
    total = sum(clock.advance(1 / 60) for _ in range(60 * 3))
    assert total == 60


def test_paused_clock_runs_no_steps_and_keeps_no_backlog():
    clock = FixedStepClock(step_seconds=1 / 20)
    clock.toggle_pause()
    assert sum(clock.advance(1 / 60) for _ in range(60)) == 0
    clock.toggle_pause()
    assert clock.advance(0.0) == 0


def test_backlog_is_capped():
    clock = FixedStepClock(step_seconds=1 / 20, max_steps_per_frame=5)
    assert clock.advance(10.0) == 5
    assert clock.advance(0.0) == 0


@pytest.mark.parametrize("elapsed", [0.0, 0.01, 0.049, 0.05, 0.07])
def test_alpha_in_unit_interval(elapsed):
    clock = FixedStepClock(step_seconds=1 / 20)
    clock.advance(elapsed)
    assert 0.0 <= clock.alpha < 1.0


@pytest.mark.parametrize("paused_before", [False, True])
def test_a_menu_holds_the_clock_and_closing_it_restores_the_pause(paused_before):
    clock = FixedStepClock(step_seconds=1 / 20, paused=paused_before)
    pause = MenuPause(clock)
    pause.menu(True)
    pause.menu(True)  # every key while open: still held
    assert clock.paused and clock.advance(1.0) == 0
    pause.menu(False)
    assert clock.paused is paused_before


def test_a_timeout_pauses_the_game_for_the_user_s_calls():
    clock = FixedStepClock(0.05)
    assert not pause_on_timeout(clock, [PassCaught(3, "home-1", "home-2")]) and not clock.paused
    assert pause_on_timeout(clock, [TimeoutCalled(3, "away", False, 6)]) and clock.paused
    assert clock.advance(1.0) == 0
