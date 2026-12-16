"""The shot clock on the HUD: a box at the top of the window with the seconds left and a
bar that drains smoothly between ticks.

Over URGENT_SECONDS it reads whole seconds, rounded up, as an arena shows them; under it,
tenths, in a colour that runs to red, with the box pulsing on every whole second. When the
clock (re)starts the box flashes white for effects.RESET_FLASH_SECONDS. While the clock is
off it shows "--", dimmed.
"""

import math
from functools import cache

import pygame

from rogue_ball.render.effects import RESET_FLASH_SECONDS, fade
from rogue_ball.sim.shot_clock import SHOT_CLOCK_SECONDS

URGENT_SECONDS = 5.0
CALM = (235, 235, 235)
URGENT = (240, 60, 45)
OFF = (110, 112, 120)
PANEL = (16, 17, 21)
BAR_BACK = (48, 50, 58)
FLASH = (255, 255, 255)
BOX = (96, 58)  # width, height in pixels
TOP = 34  # pixels from the window's top (under "PAUSED")
DIGITS_SIZE = 46  # font size of the seconds


def clock_text(left: float | None) -> str:
    """'--' while off; whole seconds rounded up; tenths (truncated) under URGENT_SECONDS."""
    if left is None:
        return "--"
    if left < URGENT_SECONDS:
        return f"{math.floor(left * 10) / 10:.1f}"
    return str(math.ceil(left))


def urgency(left: float | None) -> float:
    """0 at URGENT_SECONDS or more (or off) .. 1 at zero."""
    if left is None:
        return 0.0
    return min(max(1.0 - left / URGENT_SECONDS, 0.0), 1.0)


def pulse(left: float | None) -> float:
    """0..1, peaking as each whole second passes while urgent, then decaying."""
    if left is None or left >= URGENT_SECONDS or left <= 0.0:
        return 0.0
    since_second = math.ceil(left) - left  # 0 right as a whole second passes
    return max(0.0, 1.0 - since_second / 0.4)


def _mix(a: tuple[int, ...], b: tuple[int, ...], t: float) -> tuple[int, ...]:
    return tuple(round(x + (y - x) * t) for x, y in zip(a, b, strict=True))


@cache
def _digits_font() -> pygame.font.Font:
    return pygame.font.Font(None, DIGITS_SIZE)


def draw_shot_clock(surface: pygame.Surface, left: float | None, since_start: float) -> None:
    """Draw the clock box centred at the top of `surface`. `left` is seconds remaining
    (None: off); `since_start` seconds since it last started."""
    w, h = BOX
    beat = pulse(left)
    grow = round(4 * beat)
    rect = pygame.Rect(0, 0, w + 2 * grow, h + 2 * grow)
    rect.midtop = (surface.get_width() // 2, TOP - grow)
    flash = fade(since_start, RESET_FLASH_SECONDS)
    hot = urgency(left)
    pygame.draw.rect(surface, _mix(_mix(PANEL, (90, 20, 15), hot * beat), FLASH, flash * 0.8),
                     rect, border_radius=6)
    edge = OFF if left is None else _mix(CALM, URGENT, hot)
    pygame.draw.rect(surface, edge, rect, 2 + round(2 * beat), border_radius=6)
    digits = _digits_font().render(clock_text(left), True,
                                   OFF if left is None else _mix(CALM, URGENT, hot))
    surface.blit(digits, digits.get_rect(center=(rect.centerx, rect.top + rect.height * 0.42)))
    bar = pygame.Rect(rect.left + 8, rect.bottom - 11, rect.width - 16, 5)
    pygame.draw.rect(surface, BAR_BACK, bar)
    if left is not None:
        share = min(left / SHOT_CLOCK_SECONDS, 1.0)
        pygame.draw.rect(surface, edge, (bar.left, bar.top, round(bar.width * share), bar.height))
