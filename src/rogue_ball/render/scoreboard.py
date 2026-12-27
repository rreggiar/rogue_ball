"""The score bug in the window's top-left corner, as a broadcast shows it: a row per team
(a colour chip, the name, the score, an arrow at the team with the ball) and, beside the
rows, the period and its clock over the possession count. A team's row lights up for a
moment after it scores. Translucent panels for the other HUD blocks live here too.
"""

from collections.abc import Sequence
from dataclasses import dataclass

import pygame

from rogue_ball.render.text import Typeface
from rogue_ball.sim.state import Score, Team

PANEL = (14, 15, 19, 150)  # translucent: the court and anyone under it show through
ROW_LIT = (70, 62, 30)  # a row's background just after that team scored
TEXT = (235, 235, 235)
DIM = (150, 152, 160)
CHIP_W = 6
ROW_H = 26
NAME_W = 64
SCORE_W = 44
ARROW_W = 18
CLOCK_W = 92
PAD = 6
TOP_LEFT = (12, 10)
SCORE_SIZE = 30
SMALL_SIZE = 20

_panels: dict[tuple[int, int, tuple[int, ...]], pygame.Surface] = {}


@dataclass(frozen=True)
class Bug:
    """What the score bug shows."""

    score: Score
    offense: Team  # the arrow points at this team's row
    clock: str  # "Q2 4:31", "FINAL", or "" without a game clock
    possession: int
    lit: Team | None = None  # the team that just scored
    lit_share: float = 0.0  # 1 right after the basket, fading to 0


def panel(surface: pygame.Surface, rect: pygame.Rect, colour: tuple[int, ...] = PANEL) -> None:
    """A translucent rounded-off block behind HUD text (one surface per size, reused)."""
    key = (rect.w, rect.h, colour)
    if key not in _panels:
        if len(_panels) > 64:
            _panels.clear()
        block = pygame.Surface(rect.size, pygame.SRCALPHA)
        pygame.draw.rect(block, colour, block.get_rect(), border_radius=5)
        _panels[key] = block
    surface.blit(_panels[key], rect)


def bug_rect() -> pygame.Rect:
    width = CHIP_W + NAME_W + SCORE_W + ARROW_W + CLOCK_W
    return pygame.Rect(*TOP_LEFT, width, 2 * ROW_H)


def _mix(a: Sequence[int], b: Sequence[int], t: float) -> tuple[int, ...]:
    return tuple(round(x + (y - x) * t) for x, y in zip(a, b, strict=True))


def draw_bug(surface: pygame.Surface, face: Typeface, bug: Bug,
             colours: dict[Team, tuple[int, int, int]]) -> pygame.Rect:
    """Draw the score bug; returns where it went."""
    rect = bug_rect()
    panel(surface, rect)
    for i, team in enumerate((Team.HOME, Team.AWAY)):
        top = rect.top + i * ROW_H
        if team is bug.lit and bug.lit_share > 0.0:
            row = pygame.Rect(rect.left, top, rect.w - CLOCK_W, ROW_H)
            pygame.draw.rect(surface, _mix(PANEL[:3], ROW_LIT, bug.lit_share), row)
        pygame.draw.rect(surface, colours[team], (rect.left, top + 2, CHIP_W, ROW_H - 4))
        name = face.render(str(team).upper(), TEXT)
        surface.blit(name, name.get_rect(midleft=(rect.left + CHIP_W + PAD, top + ROW_H / 2)))
        score = face.render(str(bug.score[team]), TEXT, SCORE_SIZE)
        right = rect.left + CHIP_W + NAME_W + SCORE_W
        surface.blit(score, score.get_rect(midright=(right, top + ROW_H / 2 + 1)))
        if team is bug.offense:
            x, y = right + 6, top + ROW_H / 2
            pygame.draw.polygon(surface, colours[team], [(x, y), (x + 8, y - 5), (x + 8, y + 5)])
    split = rect.right - CLOCK_W
    pygame.draw.line(surface, DIM, (split, rect.top + 4), (split, rect.bottom - 4))
    if bug.clock:
        clock = face.render(bug.clock, TEXT)
        surface.blit(clock, clock.get_rect(center=(split + CLOCK_W / 2, rect.top + ROW_H / 2)))
    poss = face.render(f"poss {bug.possession}", DIM, SMALL_SIZE)
    surface.blit(poss, poss.get_rect(center=(split + CLOCK_W / 2, rect.top + 1.5 * ROW_H)))
    return rect
