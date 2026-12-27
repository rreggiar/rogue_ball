"""The clocks on the HUD, one cluster centred at the top of the window: the game clock and,
beside it on its right, the shot clock (`clock_cluster`).

The shot clock is an arena's LED unit: two seven-segment digits in a dark housing, the
unlit segments a faint dark red ("ghosts") behind the lit red-orange ones, and a bar under them that
drains smoothly between ticks. Over URGENT_SECONDS it reads whole seconds, rounded up, as
an arena shows them; under it, tenths (a lit decimal point between the digits), in a colour
that runs from red-orange to red, with the housing pulsing on every whole second. When the clock
(re)starts the housing flashes white, the digits dark on it, for
effects.RESET_FLASH_SECONDS. While the clock is off it shows "--", dimmed.

The game clock: the period over the minutes and seconds left in it, or FINAL. Once it
shows LATE_SECONDS or less the time turns red and grows (`late`).
"""

import math

import pygame

from rogue_ball.render.effects import RESET_FLASH_SECONDS, fade
from rogue_ball.render.text import Typeface
from rogue_ball.sim.periods import PERIODS
from rogue_ball.sim.shot_clock import SHOT_CLOCK_SECONDS
from rogue_ball.sim.state import GameClock

URGENT_SECONDS = 5.0
LIT = (255, 69, 0)  # a lit segment, the red-orange of an arena LED ...
URGENT = (255, 16, 16)  # ... running to red at zero
OFF = (110, 112, 120)  # the dashes while the shot clock is off
GHOST = (44, 10, 6)  # an unlit segment: faint dark red
HOUSING = (10, 10, 12)  # near black
BEZEL = (70, 72, 80)
BAR_BACK = (40, 40, 46)
FLASH = (255, 255, 255)
BOX = (112, 70)  # shot clock housing: width, height in pixels
GAME_BOX = (124, 70)  # game clock panel, to the shot clock's left
GAP = 6  # pixels between the two
TOP = 34  # pixels from the window's top (under "PAUSED")
DIGIT = (34, 48)  # one seven-segment digit: width, height
DIGIT_GAP = 10  # between the two digits (the decimal point sits in it)
DIGIT_TOP = 6  # from the housing's top to the digits'
SEGMENT = 7  # a segment's thickness
SLANT = 0.08  # the digits lean right: x shift per pixel up, as on an LED unit

# segments: a top, b upper right, c lower right, d bottom, e lower left, f upper left, g middle
DIGIT_SEGMENTS = {
    "0": "abcdef", "1": "bc", "2": "abdeg", "3": "abcdg", "4": "bcfg",
    "5": "acdfg", "6": "acdefg", "7": "abc", "8": "abcdefg", "9": "abcdfg",
    "-": "g", " ": "",
}

CALM = (235, 235, 235)  # the game clock's time ...
LATE = (240, 50, 40)  # ... and once it is late
DIM = (150, 152, 160)  # the period
LATE_SECONDS = 15.0
PERIOD_SIZE = 20
GAME_SIZE = 34  # font size of the game clock's time ...
LATE_SIZE = 46  # ... and, larger, once it is late
FINAL_SIZE = 30

Polygon = list[tuple[float, float]]


def clock_text(left: float | None) -> str:
    """'--' while off; whole seconds rounded up; tenths (truncated) under URGENT_SECONDS."""
    if left is None:
        return "--"
    if left < URGENT_SECONDS:
        return f"{math.floor(left * 10) / 10:.1f}"
    return str(math.ceil(left))


def cells(text: str) -> list[tuple[str, bool]]:
    """The shot clock's two digit cells for `text` (from `clock_text`): each a character
    and whether the decimal point after it is lit. One digit sits right, the left blank."""
    if "." in text:
        whole, tenth = text.split(".")
        return [(whole, True), (tenth, False)]
    return [(c, False) for c in text.rjust(2)]


def segment_polygons(left: float, top: float, w: float, h: float,
                     t: float) -> dict[str, Polygon]:
    """The seven segments of a digit in the box (left, top, w, h), each a pointed bar of
    thickness `t`, the whole leaning right by SLANT."""
    half = t / 2
    gap = t * 0.15  # between neighbouring segments' points
    xl, xr = left + half, left + w - half
    yt, ym, yb = top + half, top + h / 2, top + h - half

    def across(y: float) -> Polygon:
        x0, x1 = xl + gap, xr - gap
        return [(x0, y), (x0 + half, y - half), (x1 - half, y - half),
                (x1, y), (x1 - half, y + half), (x0 + half, y + half)]

    def down(x: float, y0: float, y1: float) -> Polygon:
        y0, y1 = y0 + gap, y1 - gap
        return [(x, y0), (x + half, y0 + half), (x + half, y1 - half),
                (x, y1), (x - half, y1 - half), (x - half, y0 + half)]

    bars = {"a": across(yt), "g": across(ym), "d": across(yb),
            "f": down(xl, yt, ym), "b": down(xr, yt, ym),
            "e": down(xl, ym, yb), "c": down(xr, ym, yb)}
    bottom = top + h
    return {name: [(x + (bottom - y) * SLANT, y) for x, y in bar] for name, bar in bars.items()}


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


def clock_cluster(window_w: int) -> tuple[pygame.Rect, pygame.Rect]:
    """Where the game clock and the shot clock go: side by side, GAP apart, the pair
    centred at the top of a window `window_w` wide."""
    width = GAME_BOX[0] + GAP + BOX[0]
    game = pygame.Rect(window_w // 2 - width // 2, TOP, *GAME_BOX)
    shot = pygame.Rect(game.right + GAP, TOP, *BOX)
    return game, shot


def _mix(a: tuple[int, ...], b: tuple[int, ...], t: float) -> tuple[int, ...]:
    return tuple(round(x + (y - x) * t) for x, y in zip(a, b, strict=True))


def _font(face: Typeface | None, size: int) -> pygame.font.Font:
    return face.sized(size) if face is not None else pygame.font.Font(None, size)


def _draw_digit(surface: pygame.Surface, left: float, top: float, char: str, point: bool,
                lit: tuple[int, ...], ghost: tuple[int, ...]) -> None:
    """One seven-segment digit at (left, top): every segment as a ghost, the lit ones over
    it, and its decimal point (in the gap to its right) lit or ghosted."""
    on = DIGIT_SEGMENTS[char]
    for name, bar in segment_polygons(left, top, *DIGIT, SEGMENT).items():
        pygame.draw.polygon(surface, lit if name in on else ghost, bar)
    size = SEGMENT - 1
    dot = pygame.Rect(0, 0, size, size)
    dot.center = (round(left + DIGIT[0] + DIGIT_GAP / 2), round(top + DIGIT[1] - SEGMENT / 2))
    pygame.draw.rect(surface, lit if point else ghost, dot)


def draw_shot_clock(surface: pygame.Surface, left: float | None, since_start: float) -> None:
    """Draw the shot clock in its place in the clock cluster. `left` is seconds remaining
    (None: off); `since_start` seconds since it last started."""
    beat = pulse(left)
    grow = round(4 * beat)
    rect = clock_cluster(surface.get_width())[1].inflate(2 * grow, 2 * grow)
    flash = fade(since_start, RESET_FLASH_SECONDS)
    hot = urgency(left)
    housing = _mix(_mix(HOUSING, (90, 20, 15), hot * beat), FLASH, flash * 0.85)
    pygame.draw.rect(surface, housing, rect, border_radius=6)
    lit = OFF if left is None else _mix(LIT, URGENT, hot)
    edge = BEZEL if left is None or hot == 0.0 else _mix(BEZEL, URGENT, hot)
    pygame.draw.rect(surface, edge, rect, 2 + round(2 * beat), border_radius=6)
    ink, ghost = _mix(lit, housing, flash), _mix(GHOST, housing, flash)
    digits_w = 2 * DIGIT[0] + DIGIT_GAP
    x = rect.centerx - digits_w / 2
    for i, (char, point) in enumerate(cells(clock_text(left))):
        _draw_digit(surface, x + i * (DIGIT[0] + DIGIT_GAP), rect.top + grow + DIGIT_TOP,
                    char, point, ink, ghost)
    bar = pygame.Rect(rect.left + 8, rect.bottom - 11, rect.width - 16, 5)
    pygame.draw.rect(surface, BAR_BACK, bar)
    if left is not None:
        share = min(left / SHOT_CLOCK_SECONDS, 1.0)
        pygame.draw.rect(surface, lit, (bar.left, bar.top, round(bar.width * share), bar.height))


def period_text(game: GameClock) -> str:
    """'Q3', 'OT1'."""
    return f"Q{game.period}" if game.period <= PERIODS else f"OT{game.period - PERIODS}"


def time_text(left: float) -> str:
    """'1:05'; tenths, truncated, in the last minute ('7.3')."""
    if left < 60.0:
        return f"{math.floor(left * 10) / 10:.1f}"
    whole = math.ceil(left)
    return f"{whole // 60}:{whole % 60:02d}"


def game_clock_text(game: GameClock, left: float) -> str:
    """'Q3 1:05', 'OT1 0:42'; tenths in the last minute ('Q4 7.3'); 'FINAL'."""
    if game.final:
        return "FINAL"
    return f"{period_text(game)} {time_text(left)}"


def late(game: GameClock, left: float) -> bool:
    """The game clock shows LATE_SECONDS or less (as `time_text` reads it) and is running."""
    return not game.final and left < 60.0 and math.floor(left * 10) / 10 <= LATE_SECONDS


def draw_game_clock(surface: pygame.Surface, game: GameClock | None, left: float,
                    face: Typeface | None = None) -> None:
    """Draw the game clock in its place in the clock cluster, if there is a game: the
    period over the time, the time red and larger once it is `late`."""
    if game is None:
        return
    rect = clock_cluster(surface.get_width())[0]
    pygame.draw.rect(surface, HOUSING, rect, border_radius=6)
    pygame.draw.rect(surface, BEZEL, rect, 2, border_radius=6)
    if game.final:
        words = _font(face, FINAL_SIZE).render("FINAL", True, CALM)
        surface.blit(words, words.get_rect(center=rect.center))
        return
    period = _font(face, PERIOD_SIZE).render(period_text(game), True, DIM)
    surface.blit(period, period.get_rect(midtop=(rect.centerx, rect.top + 5)))
    size, colour = (LATE_SIZE, LATE) if late(game, left) else (GAME_SIZE, CALM)
    time = _font(face, size).render(time_text(left), True, colour)
    surface.blit(time, time.get_rect(center=(rect.centerx, rect.top + rect.height * 0.62)))
