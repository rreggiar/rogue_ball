"""Fonts and rendered words, made once and reused: rendering text was the largest cost
of a frame (about fifty labels, and the clock fonts loaded afresh every frame).

A `Typeface` belongs to the HUD font the app made after `pygame.init()`; every other size
is loaded beside it, so all of them live and die with the same font module. `typeface`
keeps the one for the font it was last asked about (a new font, as after a re-init in the
tests, starts a new cache).
"""

from dataclasses import dataclass, field

import pygame

MAX_WORDS = 600  # rendered strings kept before the cache starts over

Colour = tuple[int, ...]


@dataclass
class Typeface:
    base: pygame.font.Font
    _sizes: dict[int, pygame.font.Font] = field(default_factory=dict)
    _words: dict[tuple[int, str, Colour], pygame.Surface] = field(default_factory=dict)

    def sized(self, size: int) -> pygame.font.Font:
        """The default face at `size` points (loaded on first use)."""
        if size not in self._sizes:
            self._sizes[size] = pygame.font.Font(None, size)
        return self._sizes[size]

    def render(self, words: str, colour: Colour, size: int | None = None) -> pygame.Surface:
        """`words` in `colour`, anti-aliased, in the base font or the face at `size`.
        The surface is shared: blit it, never draw on it or change its alpha."""
        key = (size or 0, words, tuple(colour))
        if key not in self._words:
            if len(self._words) >= MAX_WORDS:
                self._words.clear()
            font = self.base if size is None else self.sized(size)
            self._words[key] = font.render(words, True, colour)
        return self._words[key]


_current: list[Typeface] = []


def typeface(base: pygame.font.Font) -> Typeface:
    """The cache for `base`, made the first time it is asked for."""
    if not _current or _current[0].base is not base:
        _current[:] = [Typeface(base)]
    return _current[0]
