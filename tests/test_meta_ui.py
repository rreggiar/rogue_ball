"""The tournament you play: its screens, its keys, and a real game finished in the window."""

import json
import random
from dataclasses import replace

import pygame
import pytest

from rogue_ball import app
from rogue_ball.meta import bridge
from rogue_ball.meta.generate import FIRST, LAST
from rogue_ball.meta.manager import COMPOSITIONS, best_five, small_to_big
from rogue_ball.meta.market import Pickup
from rogue_ball.meta.model import Change, GameResult
from rogue_ball.meta.run import computer_managers, load, matchups, new_run, play_round, save
from rogue_ball.meta.ui import court, screens, tour
from rogue_ball.meta.ui.prompt import MARGIN, draw, table_layout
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


def full_bench(club, name):
    """`club` with seven players, everyone called `name`."""
    extra = [replace(p, id=f"{p.id}-extra") for p in club.players[:2]]
    return replace(club, name=name, coach=replace(club.coach, name=name),
                   players=tuple(replace(p, name=name) for p in (*club.players, *extra)))


def you_win(games):
    """Every home side wins, and you are always home."""
    return tuple(GameResult(g.home.id, g.away.id, 21, 20, 1, {}) for g in games)


def tour_from(state, path, monkeypatch, keys):
    """The app's own loop from a saved `state`, `keys` typed ahead, every game settled your way.
    Returns the run and the five you started in each game."""
    opened, fives = court.open_window, []

    def play(games, yours, *_):
        mine = next(g for g in games if g.home.id == yours)
        fives.append(mine.home_five)
        return you_win(games)
    save(state, path)
    with monkeypatch.context() as patch:
        patch.setattr(court, "open_window", lambda: (opened(), press(*keys)))
        patch.setattr(tour, "_play", play)
        return tour.play_tournament(7, load(path), path, workers=2), fives


def after_your_first_win():
    managers = computer_managers(7)
    return play_round(new_run(7, managers), managers, you_win)


def test_every_screen_fits_the_window(window):
    """No row runs into the hint line, and no cell into the next column."""
    state = new_run(7, computer_managers(7))
    club, game = state.clubs[0], matchups(state, computer_managers(7))[0]
    longest = " ".join(max(names.split(), key=pygame.font.Font(None, 24).size)
                       for names in (FIRST, LAST))
    us, them = (full_bench(club, longest) for club in (state.clubs[0], state.clubs[1]))
    passing = Pickup(us.id, them.id)
    him = replace(passing, player=them.players[0].id)
    marked = replace(him, leaves=us.players[0].id)
    for screen in (screens.composition_screen(), screens.drafted_screen(club.players[0]),
                   screens.coach_screen([c.coach for c in state.clubs[:3]]),
                   screens.tip_off_screen(0, replace(game, away=replace(game.away, name=longest))),
                   screens.pickup_screen(us, them, None, False),
                   screens.pickup_screen(us, them, him, True),
                   screens.pickup_screen(us, them, replace(passing, coach=them.coach.id), True),
                   screens.leaving_screen(us, them, marked),
                   screens.lineup_screen(us.players, {p.id for p in us.players[:5]})):
        draw(window, screen)
        font, width, line = table_layout(window, screen)
        assert line >= font.get_height(), screen.title
        assert 2 * MARGIN + len(screen.rows) * line < app.WINDOW[1] - MARGIN, screen.title
        assert pygame.font.Font(None, 40).size(screen.title)[0] < app.WINDOW[0] - 2 * MARGIN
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

    def leave(state, managers):
        raise tour.Quit  # at the next thing asked of you
    monkeypatch.setattr(tour, "ask", ask)
    monkeypatch.setattr(tour, "play_round", lambda state, managers, play: grown)
    monkeypatch.setattr(tour, "take_pickups", leave)
    path = tmp_path / "run.json"
    assert tour.play_tournament(7, before, path, workers=1) == grown == load(path)
    expected = [screens.results_screen(grown).title]
    if won and recorded:
        expected.append(screens.growth_screen(grown).title)
    assert asked == expected


def test_keys_take_a_player_then_a_coach_then_swap_and_choose_who_starts(monkeypatch, tmp_path):
    """Spec (user, 2027-01-01): a whole run's pickups and lineups through the app's own loop."""
    won = after_your_first_win()
    me, first = won.club(won.yours), won.club(won.rounds[0][0].loser)
    second_pick = small_to_big(first.players)[1]
    one, two, three, six = pygame.K_1, pygame.K_2, pygame.K_3, pygame.K_6
    enter, coach, back, out = pygame.K_RETURN, pygame.K_c, pygame.K_b, pygame.K_q
    squad = small_to_big([*me.players, second_pick])
    starting = {p.id for p in best_five(replace(me, players=tuple(squad)))}
    benched = next(i for i, p in enumerate(squad) if p.id not in starting)
    other = 0 if benched else 1  # a starter who sits down for him
    number = [one, two, three, pygame.K_4, pygame.K_5, six]
    state, fives = tour_from(won, tmp_path / "run.json", monkeypatch, [
        enter, one, two, enter,  # enter alone takes no one; look at 1, take 2
        number[other], enter, number[benched], enter,  # four cannot start; five can
        enter, enter,  # quarterfinal results, and growth
        one, coach, enter,  # looked at a player, hired the coach
        enter,  # start the computer's five
        enter, enter,  # semifinal results, and growth
        three, enter, one, back, two, enter, six, enter,  # went back for another, 6 leaves
        enter, enter, enter,  # start the five; final results, and growth
        out])
    assert state.champion == state.yours and len(state.pickups) == 3
    mine = [next(p for p in picks if p.club == me.id) for picks in state.pickups]
    assert mine[0].player == second_pick.id and mine[0].leaves is None
    assert mine[1].coach and mine[1].player is None
    assert mine[2].player and mine[2].leaves
    club = state.club(me.id)
    assert club.coach.id == mine[1].coach and len(club.players) == 6
    ids = {p.id for p in club.players}
    assert mine[2].player in ids and mine[2].leaves not in ids
    assert set(fives[0]) == (starting - {squad[other].id}) | {squad[benched].id}
    assert list(fives[0]) == [p.id for p in squad if p.id in set(fives[0])]  # small to big


def test_quitting_at_the_pickup_offers_it_again_once(monkeypatch, tmp_path):
    won, path = after_your_first_win(), tmp_path / "run.json"
    state, _ = tour_from(won, path, monkeypatch, [pygame.K_1, pygame.K_q])
    assert state == won == load(path)
    # asked again; this time a player, then quit at the lineup
    state, fives = tour_from(load(path), path, monkeypatch,
                             [pygame.K_1, pygame.K_RETURN, pygame.K_q])
    assert len(state.club(state.yours).players) == 6 and fives == []
    assert load(path) == state and len(state.rounds) == len(state.pickups) == 1
    # not asked a second time: the first screen is the lineup, whose enter starts the game
    state, fives = tour_from(load(path), path, monkeypatch, [pygame.K_RETURN, pygame.K_q])
    assert len(fives) == 1 and len(state.rounds) == 2 and len(state.pickups) == 1


def test_passing_keeps_your_five_and_asks_for_no_lineup(monkeypatch, tmp_path):
    won = after_your_first_win()
    state, fives = tour_from(won, tmp_path / "run.json", monkeypatch,
                             [pygame.K_p, pygame.K_RETURN, pygame.K_q])
    assert state.club(state.yours) == won.club(won.yours)
    assert len(fives) == 1 and len(state.rounds) == 2


@pytest.mark.slow
def test_the_win_key_wins_your_game_with_a_real_box_score(window):
    """Spec (user, 2027-01-01): a command that guarantees wins, to test the whole flow."""
    managers = computer_managers(7)
    games = matchups(new_run(7, managers), managers)[:1]
    press(pygame.K_w)
    result, = tour._play(games, games[0].home.id, 0, None, workers=4)
    assert result.winner == games[0].home.id and result.forfeited_by is None
    assert result.home_points > result.away_points
    assert sum(result.lines[i]["fga"] for i in games[0].home_five) > 0
