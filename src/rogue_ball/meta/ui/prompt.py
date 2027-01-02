"""Shows a `Screen` and waits for one of its keys."""

import math

import pygame

from rogue_ball.meta.ui.screens import Chart, Screen

BACKGROUND, TEXT, DIM = (24, 26, 32), (232, 232, 232), (150, 154, 164)
GRID, SHAPE, MARK = (62, 66, 78), (82, 150, 232), (250, 200, 90)  # MARK: the one looked at
MARGIN, LINE, LABEL = 48, 26, 160  # pixels: the edge, a row, the label column
REDRAW_MS = 100  # redraw at least this often, so a resized window fills


class Quit(Exception):
    """The user left the run. What was saved stays saved."""


def draw(surface: pygame.Surface, screen: Screen) -> None:
    surface.fill(BACKGROUND)
    big, font = pygame.font.Font(None, 40), pygame.font.Font(None, 24)
    surface.blit(big.render(screen.title, True, TEXT), (MARGIN, MARGIN // 2))
    for i, chart in enumerate(screen.charts):
        cell = surface.get_width() / len(screen.charts)
        _spider(surface, font, chart, pygame.Vector2((i + 0.5) * cell, surface.get_height() / 2),
                min(cell, surface.get_height()) * 0.3)
    columns = max((len(r) for r in screen.rows), default=2) - 1
    width = (surface.get_width() - 2 * MARGIN - LABEL) / max(1, columns)
    for i, row in enumerate(screen.rows):
        y = 2 * MARGIN + i * LINE
        note = screen.notes and not row[0]
        for j, cell in enumerate(row):
            x = MARGIN if j == 0 else MARGIN + LABEL + (j - 1) * width
            surface.blit(font.render(cell, True, DIM if j == 0 or note else TEXT), (x, y))
    surface.blit(font.render(screen.hint, True, DIM), (MARGIN, surface.get_height() - MARGIN))


def _spider(surface: pygame.Surface, font: pygame.font.Font, chart: Chart,
            centre: pygame.Vector2, radius: float) -> None:
    """`chart` around `centre`, its first axis straight up."""
    count = len(chart.axes)
    out = [pygame.Vector2(0, -radius).rotate(360 * i / count) for i in range(count)]
    for ring in (1 / 3, 2 / 3, 1):
        pygame.draw.aalines(surface, GRID, True, [centre + ring * v for v in out])
    for v in out:
        pygame.draw.aaline(surface, GRID, centre, centre + v)
    shape = [centre + reach * v for reach, v in zip(chart.axes.values(), out, strict=True)]
    fill = pygame.Surface(surface.get_size(), pygame.SRCALPHA)
    pygame.draw.polygon(fill, (*SHAPE, 90), shape)
    surface.blit(fill, (0, 0))
    pygame.draw.polygon(surface, SHAPE, shape, 2)
    for axis, v in zip(chart.axes, out, strict=True):
        text = font.render(axis, True, DIM)
        # clear of the corner whichever side it is on
        gap = 10 + math.hypot(*text.get_size()) / 2 * abs(v.normalize().x) + 6
        surface.blit(text, text.get_rect(center=centre + v + gap * v.normalize()))
    name = font.render(chart.name, True, MARK if chart.marked else TEXT)
    box = name.get_rect(center=(centre.x, centre.y - radius - 2 * LINE - 10))
    surface.blit(name, box)
    if chart.marked:
        pygame.draw.line(surface, MARK, box.bottomleft, box.bottomright, 2)


def ask(screen: Screen) -> str:
    """The key the user answered with. Raises `Quit` on q or a closed window. Takes one event
    at a time: keys typed ahead are left for the next screen."""
    while True:
        draw(pygame.display.get_surface(), screen)
        pygame.display.flip()
        ev = pygame.event.wait(REDRAW_MS)
        if ev.type == pygame.QUIT:
            raise Quit
        if ev.type == pygame.KEYDOWN:
            name = pygame.key.name(ev.key)
            if name == "q":
                raise Quit
            if name in screen.keys:
                return name
