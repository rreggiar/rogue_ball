"""Draw the pause screen's ratings overview (rogue_ball/ratings.py builds the table)."""

import pygame

from rogue_ball.ratings import COLUMN_WIDTH, PADDING, Grade, Layout, Table, layout
from rogue_ball.sim.state import Team

PANEL = (18, 20, 25, 246)  # nearly opaque: the court only just shows through
HEADING = (235, 235, 235)
DIM = (150, 152, 160)
RULE = (70, 72, 82)
BAR_TRACK = (48, 50, 58)
BAR_HEIGHT = 3
TEAM_TEXT = {Team.HOME: (235, 105, 105), Team.AWAY: (115, 150, 235)}  # team colours, lifted to read on the panel
GRADE_COLOURS = {
    Grade.ELITE: (110, 230, 130),
    Grade.ABOVE: (170, 215, 150),
    Grade.AVERAGE: (205, 205, 210),
    Grade.BELOW: (230, 160, 110),
    Grade.POOR: (235, 95, 85),
}


def draw_ratings(surface: pygame.Surface, font: pygame.font.Font, table: Table, legend: str,
                 line_height: int) -> Layout:
    """Draw the overview centred on `surface`; returns where it went."""
    box = layout(table, surface.get_size(), line_height)
    panel = pygame.Surface((box.width, box.height), pygame.SRCALPHA)
    panel.fill(PANEL)
    surface.blit(panel, (box.left, box.top))
    x, y = box.left + PADDING, box.top + PADDING
    surface.blit(font.render("PLAYER RATINGS", True, HEADING), (x, y))
    y += line_height
    for (name, _), (left, right) in zip(table.groups, box.group_x, strict=True):
        label = font.render(name, True, DIM)
        surface.blit(label, label.get_rect(midtop=((left + right) / 2, y)))
        pygame.draw.line(surface, RULE, (left + 4, y + line_height - 3), (right - 4, y + line_height - 3))
    y += line_height
    for header, cx in zip(table.columns, box.column_x, strict=True):
        _blit_centred(surface, font.render(header, True, DIM), cx, y)
    y += line_height
    for heading, team, rows in table.teams:
        surface.blit(font.render(heading, True, TEAM_TEXT[team]), (x, y))
        y += line_height
        for row in rows:
            surface.blit(font.render(row.label, True, TEAM_TEXT[team]), (x, y))
            for c, cx in zip(row.cells, box.column_x, strict=True):
                colour = GRADE_COLOURS[c.grade]
                _blit_centred(surface, font.render(c.text, True, colour), cx, y)
                _draw_bar(surface, cx, y + line_height - BAR_HEIGHT - 2, c.level, colour)
            y += line_height
    y += line_height
    surface.blit(font.render(legend, True, DIM), (x, y))
    return box


def _blit_centred(surface: pygame.Surface, text: pygame.Surface, column_left: int, y: int) -> None:
    surface.blit(text, text.get_rect(midtop=(column_left + COLUMN_WIDTH / 2, y)))


def _draw_bar(surface: pygame.Surface, column_left: int, y: int, level: float,
              colour: tuple[int, int, int]) -> None:
    """A track the column's width less a margin, filled to `level`, with a tick at average."""
    left, width = column_left + 6, COLUMN_WIDTH - 12
    pygame.draw.rect(surface, BAR_TRACK, (left, y, width, BAR_HEIGHT))
    pygame.draw.rect(surface, colour, (left, y, round(width * level), BAR_HEIGHT))
    mid = left + width // 2
    pygame.draw.line(surface, DIM, (mid, y - 1), (mid, y + BAR_HEIGHT))
