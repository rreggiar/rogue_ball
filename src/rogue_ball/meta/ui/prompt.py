"""Shows a `Screen` and waits for one of its keys."""

import pygame

from rogue_ball.meta.ui.screens import Screen

BACKGROUND, TEXT, DIM = (24, 26, 32), (232, 232, 232), (150, 154, 164)
MARGIN, LINE, LABEL = 48, 26, 160  # pixels: the edge, a row, the label column
REDRAW_MS = 100  # redraw at least this often, so a resized window fills


class Quit(Exception):
    """The user left the run. What was saved stays saved."""


def draw(surface: pygame.Surface, screen: Screen) -> None:
    surface.fill(BACKGROUND)
    big, font = pygame.font.Font(None, 40), pygame.font.Font(None, 24)
    surface.blit(big.render(screen.title, True, TEXT), (MARGIN, MARGIN // 2))
    columns = max(len(r) for r in screen.rows) - 1
    width = (surface.get_width() - 2 * MARGIN - LABEL) / max(1, columns)
    for i, row in enumerate(screen.rows):
        y = 2 * MARGIN + i * LINE
        for j, cell in enumerate(row):
            x = MARGIN if j == 0 else MARGIN + LABEL + (j - 1) * width
            surface.blit(font.render(cell, True, DIM if j == 0 else TEXT), (x, y))
    surface.blit(font.render(screen.hint, True, DIM), (MARGIN, surface.get_height() - MARGIN))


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
