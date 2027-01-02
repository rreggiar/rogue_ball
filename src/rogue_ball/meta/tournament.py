"""The bracket: clubs in draw order, neighbours meet, winners move up. Pure."""

from collections.abc import Sequence

from rogue_ball.meta.model import GameResult

FIELD = 16  # four rounds; the first half of the draw is one side of the bracket
ROUNDS = ("round of 16", "quarterfinal", "semifinal", "final")


def entrants(draw: Sequence[str], rounds: Sequence[Sequence[GameResult]]) -> tuple[str, ...]:
    """Club ids still in after `rounds`, in draw order: one means a champion."""
    return tuple(r.winner for r in rounds[-1]) if rounds else tuple(draw)


def pairings(still_in: Sequence[str]) -> tuple[tuple[str, str], ...]:
    return tuple(zip(still_in[::2], still_in[1::2], strict=True))
