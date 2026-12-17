"""Draw the box score in the window's bottom-right corner (rogue_ball/box_score.py builds
the table): one column header, then each team's heading and its five lines, on a
translucent panel so the court shows through."""

import pygame

from rogue_ball.box_score import COLUMNS, TeamBox
from rogue_ball.render.ratings import TEAM_TEXT

PANEL = (18, 20, 25, 170)  # translucent: the court shows through
TEXT = (235, 235, 235)
DIM = (150, 152, 160)  # headers and empty cells
FONT_SIZE = 18  # smaller than the HUD's 22 (made each frame, as render/clock_hud.py does)
LINE_HEIGHT = 15
PADDING = 6
LABEL_WIDTH = 22  # the player's number
COLUMN_WIDTH = 34  # fits "10-22"
TEAM_GAP = 4  # pixels between the two teams
MARGIN = (12, 10)  # from the window's right and bottom edges, as the hint sits bottom-left
EMPTY = ("0", "0-0")


def box_rect(window: tuple[int, int], teams: tuple[TeamBox, ...]) -> pygame.Rect:
    """Where the panel goes: its size from the table, its corner at the window's."""
    lines = 1 + sum(1 + len(t.rows) for t in teams)
    width = 2 * PADDING + LABEL_WIDTH + COLUMN_WIDTH * len(COLUMNS)
    height = 2 * PADDING + lines * LINE_HEIGHT + TEAM_GAP * (len(teams) - 1)
    rect = pygame.Rect(0, 0, width, height)
    rect.bottomright = (window[0] - MARGIN[0], window[1] - MARGIN[1])
    return rect


def draw_box_score(surface: pygame.Surface, teams: tuple[TeamBox, ...]) -> pygame.Rect:
    """Draw the panel; returns where it went."""
    font = pygame.font.Font(None, FONT_SIZE)
    rect = box_rect(surface.get_size(), teams)
    panel = pygame.Surface(rect.size, pygame.SRCALPHA)
    panel.fill(PANEL)
    surface.blit(panel, rect)
    x, y = rect.left + PADDING, rect.top + PADDING
    columns_x = [x + LABEL_WIDTH + i * COLUMN_WIDTH for i in range(len(COLUMNS))]

    def cell(text: str, colour: tuple[int, int, int], column: int, at_y: int) -> None:
        words = font.render(text, True, colour)
        surface.blit(words, words.get_rect(midtop=(columns_x[column] + COLUMN_WIDTH / 2, at_y)))

    for i, header in enumerate(COLUMNS):
        cell(header, DIM, i, y)
    y += LINE_HEIGHT
    for team in teams:
        surface.blit(font.render(team.heading, True, TEAM_TEXT[team.team]), (x, y))
        y += LINE_HEIGHT
        for row in team.rows:
            surface.blit(font.render(row.label, True, TEAM_TEXT[team.team]), (x + 4, y))
            for i, text in enumerate(row.cells):
                cell(text, DIM if text in EMPTY else TEXT, i, y)
            y += LINE_HEIGHT
        y += TEAM_GAP
    return rect
