"""Your own game, in the app's window: the one place the tournament touches the app."""

from pathlib import Path

import pygame

from rogue_ball import app
from rogue_ball.meta.bridge import names, result_of, session_for
from rogue_ball.meta.model import GameResult, Matchup


def open_window() -> None:
    pygame.init()
    app.open_window()
    pygame.display.set_caption("rogue_ball")


def play_game(matchup: Matchup, log_path: Path) -> GameResult:
    """Play `matchup` as the home club. Quitting before the end forfeits it."""
    session = session_for(matchup, you_play_home=True)
    header = {"commit": app.build_commit(), "game": matchup.seed, "names": names(matchup)}
    box = app.play(session, log_path, header, leave_when_final=True)
    quit_early = not session.state.game.final
    return result_of(matchup, session.state, box, matchup.home.id if quit_early else None)
