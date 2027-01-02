"""The tournament you play: its screens, its keys, and a real game finished in the window."""

import json
import random
from dataclasses import replace

import pygame
import pytest

from rogue_ball import app
from rogue_ball.meta import bridge
from rogue_ball.meta.manager import COMPOSITIONS
from rogue_ball.meta.model import Change, GameResult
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
    for screen in (screens.composition_screen(), screens.drafted_screen(club.players[0]),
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
    assert any("height 7'0\"" in row for row in screens.drafted_screen(tall).rows)


def test_the_keys_draft_your_club_and_quitting_at_tip_off_keeps_it(monkeypatch, tmp_path):
    """Spec (user): number keys choose. Keys go in through pygame's own event queue."""
    opened = court.open_window

    def open_and_press():
        opened()
        press(pygame.K_4, *[pygame.K_2, *[pygame.K_RETURN] * 2] * 5, pygame.K_3,
              pygame.K_q)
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
    assert result.forfeited_by is None
    assert (result.home_points, result.away_points) == (late.state.score.home, late.state.score.away)
    first = json.loads((tmp_path / "game.jsonl").open().readline())
    assert first["names"]["home-1"] == game.home.player(game.home_five[0]).name


def test_no_number_is_shown_until_a_player_is_drafted(window):
    """Spec (user, 2027-01-01): the draft suggests by shape; the numbers come after."""
    players = new_run(7, computer_managers(7)).clubs[0].players[:3]
    shown = screens.player_screen(players, (), looking=1)
    assert shown.rows == ()
    assert [c.name for c in shown.charts] == [f"{i}  {p.name}" for i, p in enumerate(players, 1)]
    assert [list(c.axes) for c in shown.charts] == [["skill", "talent", "physical", "motor"]] * 3
    assert screens.GO_ON not in screens.player_screen(players, ()).keys  # look before drafting
    bare, marked = (pygame.Surface(app.WINDOW) for _ in range(2))
    draw(bare, screens.player_screen(players, ()))
    draw(marked, shown)
    assert bare.get_buffer().raw != marked.get_buffer().raw


def test_quitting_a_game_forfeits_it(window, tmp_path):
    """Spec (user, 2027-01-01): quitting mid-game counts as a loss, whatever the score."""
    state = new_run(7, computer_managers(7))
    game = matchups(state, computer_managers(7))[0]
    pygame.event.post(pygame.event.Event(pygame.QUIT))
    result = court.play_game(game, tmp_path / "game.jsonl")
    assert result.forfeited_by == game.home.id
    assert (result.winner, result.loser) == (game.away.id, game.home.id)


def through(state, changes):
    """`state` after a first round that every home club won, `changes` recorded for it."""
    games = matchups(state, computer_managers(state.seed))
    results = tuple(GameResult(g.home.id, g.away.id, 50, 40, 1, {}) for g in games)
    return replace(state, rounds=(results,), changes=(tuple(changes),))


def seven_who_all_moved():
    """The most there is to show: seven players, five changes each, the longest names and words."""
    state = new_run(7, computer_managers(7))
    mine = state.clubs[0]
    everyone = sorted((p for c in state.clubs for p in c.players), key=lambda p: -len(p.name))
    club = replace(mine, players=tuple(
        replace(p, id=f"mine-{i}", ratings=p.ratings | {"rebounding": 1.0})
        for i, p in enumerate(everyone[:7])))
    moves = [("max_speed", -.35, "he can't beat his man"),
             ("rebounding", .12, "they get the board"),
             ("composure", -.1, "the pressure gets to him"),
             ("awareness", .04, "he can't outrun it"),
             ("confidence", -.03, "he turns the shot down")]
    return through(replace(state, clubs=(club, *state.clubs[1:])),
                   [Change(p.id, *m) for p in club.players for m in moves])


def test_seven_players_growth_fits_the_window(window):
    screen = screens.growth_screen(seven_who_all_moved())
    draw(window, screen)
    font = pygame.font.Font(None, 24)
    width = (app.WINDOW[0] - 2 * 48 - 160) / 5
    assert len([r for r in screen.rows if r[0]]) == 7
    assert max(len(r) for r in screen.rows) == 1 + 5
    assert 96 + len(screen.rows) * 26 < app.WINDOW[1] - 48
    for row in screen.rows:
        assert font.size(row[0])[0] < 160, row
        assert all(font.size(cell)[0] < width for cell in row[1:]), row


def test_growth_shows_the_new_rating_and_its_move_for_your_players_only():
    """The clubs in the record already hold the new values. Largest move first."""
    state = new_run(7, computer_managers(7))
    mine, theirs = state.clubs[0], state.clubs[2]
    first = mine.players[0]
    first = replace(first, ratings=first.ratings | {"three": .52, "on_ball_d": .604, "mid": .5},
                    physique=replace(first.physique, max_speed=24.1))
    club = replace(mine, players=(first, *mine.players[1:]))
    state = through(replace(state, clubs=(club, *state.clubs[1:])), [
        Change(first.id, "on_ball_d", .01, "a stop"),  # .594 to .604: 59 to 60
        Change(first.id, "max_speed", .3, "he can't beat his man"),
        Change(first.id, "mid", .003, "too small to see"),
        Change(first.id, "three", -.05, "the shot misses"),
        Change(theirs.players[0].id, "three", .05, "not yours")])
    assert screens.growth_screen(state).rows == (
        (first.name, "three 52 (-5)", "top speed 24.1 ft/s (+0.3)", "on ball d 60 (+1)"),
        ("", "the shot misses", "he can't beat his man", "a stop"))


def test_growth_says_so_when_nothing_moved():
    state = through(new_run(7, computer_managers(7)), [])
    assert screens.growth_screen(state).rows == (("", "No ratings changed"),)


@pytest.mark.parametrize("won, recorded", [(True, True), (True, False), (False, True)])
def test_growth_follows_the_results_of_a_round_you_won(monkeypatch, tmp_path, won, recorded):
    grown = seven_who_all_moved()
    if not recorded:
        grown = replace(grown, changes=())
    if not won:
        mine, *rest = grown.rounds[0]
        grown = replace(grown, rounds=((replace(mine, forfeited_by=mine.home), *rest),))
    before = replace(grown, rounds=(), changes=())
    asked = []

    def ask(screen):
        asked.append(screen.title)
        if len(asked) == 2:
            raise tour.Quit
        return screens.GO_ON

    def play_round(state, managers, play):
        if state.rounds:
            raise tour.Quit  # the next round's tip-off
        return grown
    monkeypatch.setattr(tour, "ask", ask)
    monkeypatch.setattr(tour, "play_round", play_round)
    path = tmp_path / "run.json"
    assert tour.play_tournament(7, before, path, workers=1) == grown == load(path)
    expected = [screens.results_screen(grown).title]
    if won and recorded:
        expected.append(screens.growth_screen(grown).title)
    assert asked == expected
