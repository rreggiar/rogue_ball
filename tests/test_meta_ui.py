"""The tournament you play: its screens, its keys, and a real game finished in the window."""

import json
import random
from dataclasses import replace

import pygame
import pytest

from rogue_ball import app
from rogue_ball.meta import bridge
from rogue_ball.meta.manager import COMPOSITIONS
from rogue_ball.meta.run import computer_managers, load, matchups, new_run
from rogue_ball.meta.ui import court, screens, tour
from rogue_ball.meta.ui.prompt import draw
from rogue_ball.session import Session
from rogue_ball.sim.autopilot import Computer
from rogue_ball.sim.events import TimeoutCalled
from rogue_ball.sim.state import Team


@pytest.fixture
def window():
    court.open_window()
    yield pygame.display.get_surface()
    pygame.quit()


def press(*keys):
    for key in keys:
        pygame.event.post(pygame.event.Event(pygame.KEYDOWN, key=key, unicode=""))


def test_every_screen_fits_the_window(window):
    """No row runs into the hint line, and no cell into the next column."""
    state = new_run(7, computer_managers(7))
    club, game = state.clubs[0], matchups(state, computer_managers(7))[0]
    font = pygame.font.Font(None, 24)
    for screen in (screens.composition_screen(), screens.player_screen(club.players[:3], ()),
                   screens.coach_screen([c.coach for c in state.clubs[:3]]),
                   screens.tip_off_screen(0, game)):
        draw(window, screen)
        assert 96 + len(screen.rows) * 26 < app.WINDOW[1] - 48, screen.title
        columns = max(len(r) for r in screen.rows) - 1
        width = (app.WINDOW[0] - 2 * 48 - 160) / columns
        for row in screen.rows:
            assert all(font.size(cell)[0] < width for cell in row[1:]), row


def test_a_height_rounds_up_to_the_next_foot():
    person = new_run(7, computer_managers(7)).clubs[0].players[0]
    tall = replace(person, physique=replace(person.physique, height_in=83.7))
    assert screens.player_screen((tall,), ()).rows[1] == ("height", "7'0\"")


def test_the_keys_draft_your_club_and_quitting_at_tip_off_keeps_it(monkeypatch, tmp_path):
    """Spec (user): number keys choose. Keys go in through pygame's own event queue."""
    opened = court.open_window

    def open_and_press():
        opened()
        press(pygame.K_4, *[pygame.K_2] * 5, pygame.K_3, pygame.K_q)
    monkeypatch.setattr(court, "open_window", open_and_press)
    path = tmp_path / "run.json"
    state = tour.play_tournament(7, None, path, workers=2)
    mine = state.club(state.yours)
    assert [sum(p.position == k for p in mine.players) for k in ("guard", "wing", "big")] == list(
        COMPOSITIONS[3])
    assert all(p.id.endswith("b") for p in mine.players) and mine.coach.id.endswith("cc")
    assert load(path) == state and state.rounds == ()


@pytest.mark.slow
def test_your_game_is_played_to_the_end_in_the_window(window, tmp_path, monkeypatch):
    """A real game: the computers play to its last seconds, then the app's own loop takes it
    to the final buzzer with your side unattended, and enter leaves."""
    state = new_run(7, computer_managers(7))
    game = matchups(state, computer_managers(7))[0]
    early = bridge.session_for(game)
    while not (early.state.game.period >= 4 and early.state.game.left <= 40
               and early.state.score.home != early.state.score.away):
        early.advance()
        assert not early.state.game.final
    late = Session(early.state, random.Random(0), [Computer(Team.AWAY)], Team.HOME)
    monkeypatch.setattr(court, "session_for", lambda matchup, you_play_home: late)
    step = late.advance

    def advance():
        stepped = step()
        if any(isinstance(e, TimeoutCalled) for e in stepped.events):
            press(pygame.K_SPACE)  # a timeout pauses the app until you go on
        if late.state.game.final:
            press(pygame.K_RETURN)
        return stepped
    monkeypatch.setattr(late, "advance", advance)
    result = court.play_game(game, tmp_path / "game.jsonl")
    assert result is not None
    assert (result.home_points, result.away_points) == (late.state.score.home, late.state.score.away)
    first = json.loads((tmp_path / "game.jsonl").open().readline())
    assert first["names"]["home-1"] == game.home.player(game.home_five[0]).name


def test_quitting_a_game_gives_no_result(window, tmp_path):
    state = new_run(7, computer_managers(7))
    game = matchups(state, computer_managers(7))[0]
    pygame.event.post(pygame.event.Event(pygame.QUIT))
    assert court.play_game(game, tmp_path / "game.jsonl") is None
