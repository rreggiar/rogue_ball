import pygame
import pytest

from rogue_ball.render.clock_hud import (
    BOX,
    TOP,
    clock_text,
    draw_shot_clock,
    pulse,
    urgency,
)


def test_whole_seconds_round_up_and_tenths_show_under_five():
    assert clock_text(None) == "--"
    assert clock_text(24.0) == "24"
    assert clock_text(12.05) == "13"
    assert clock_text(5.0) == "5"
    assert clock_text(4.99) == "4.9"
    assert clock_text(0.04) == "0.0"


def test_urgency_builds_only_under_five_seconds():
    assert urgency(None) == 0.0
    assert urgency(10.0) == 0.0
    assert urgency(2.5) == pytest.approx(0.5)
    assert urgency(0.0) == 1.0


def test_the_box_pulses_as_each_second_passes_while_urgent():
    assert pulse(8.0) == 0.0
    assert pulse(None) == 0.0
    assert pulse(3.999) == pytest.approx(1.0, abs=0.01)  # just past 4
    assert pulse(3.5) == 0.0  # half way to 3: settled


@pytest.fixture(scope="module")
def fonts():
    pygame.font.init()
    yield
    pygame.font.quit()


def _panel(surface):
    return surface.get_at((surface.get_width() // 2 - BOX[0] // 2 + 4, TOP + 4))[:3]


def test_the_box_flashes_white_right_after_a_reset_and_then_settles(fonts):
    surface = pygame.Surface((400, 120))
    draw_shot_clock(surface, 24.0, 0.0)
    flashing = _panel(surface)
    draw_shot_clock(surface, 20.0, 5.0)
    settled = _panel(surface)
    assert sum(flashing) > sum(settled) + 300
