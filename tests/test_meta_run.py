"""The meta-game: drafting, the bracket, saving, and its boundary with the sim."""

import ast
import random
import subprocess
import sys
from dataclasses import replace
from pathlib import Path

import pytest

import rogue_ball.meta
from rogue_ball.meta import bridge, cli
from rogue_ball.meta.generate import new_coach, new_player, prospects
from rogue_ball.meta.manager import ComputerManager
from rogue_ball.meta.model import GameResult, Matchup, Position
from rogue_ball.meta.outline import GROUPS, outline
from rogue_ball.meta.run import (
    computer_managers,
    draft_club,
    load,
    matchups,
    new_run,
    play_round,
    save,
)
from rogue_ball.meta.tournament import FIELD
from rogue_ball.sim.profile import Profile

MAY_IMPORT_GAME = {"bridge.py", "generate.py", "court.py"}


def a_run(seed=7):
    managers = computer_managers(seed)
    return new_run(seed, managers), managers


def away_wins(games):
    """Settles a round without playing it, for the bracket's own rules."""
    return tuple(GameResult(g.home.id, g.away.id, 20, 21, 1, {}) for g in games)


def test_only_three_modules_import_the_game():
    """Spec: the sim changes concurrently; the meta-game touches it in three places."""
    for path in Path(rogue_ball.meta.__file__).parent.rglob("*.py"):
        imported = set()
        for node in ast.walk(ast.parse(path.read_text())):
            if isinstance(node, ast.ImportFrom):
                imported |= {f"{node.module}.{a.name}" for a in node.names}
            elif isinstance(node, ast.Import):
                imported |= {a.name for a in node.names}
        game = {m for m in imported if m.startswith("rogue_ball.")
                and not m.startswith("rogue_ball.meta")}
        assert not game or path.name in MAY_IMPORT_GAME, (path.name, game)


def test_a_headless_run_needs_no_pygame():
    code = "import sys, rogue_ball.meta.cli; assert 'pygame' not in sys.modules"
    subprocess.run([sys.executable, "-c", code], check=True)


def test_the_same_seed_drafts_the_same_field():
    assert a_run(3)[0] == a_run(3)[0]
    assert a_run(3)[0] != a_run(4)[0]


def test_everyone_in_the_field_is_someone_else():
    state, _ = a_run()
    ids = [p.id for c in state.clubs for p in c.players]
    assert len(state.clubs) == FIELD and len(ids) == len(set(ids)) == 5 * FIELD


def test_a_manager_may_only_take_who_is_offered():
    class Cheat(ComputerManager):
        def draft_player(self, candidates, drafted):
            return replace(candidates[0], name="Ringer")
    with pytest.raises(ValueError, match="not on offer"):
        draft_club("x", Cheat(random.Random(0)), random.Random(0))


def test_sixteen_clubs_take_four_rounds_and_you_are_always_home():
    state, managers = a_run()
    state = replace(state, yours=state.clubs[-1].id)  # the away side of every pairing
    sizes = []
    while state.champion is None:
        games = matchups(state, managers)
        sizes.append(len(games))
        assert all(g.away.id != state.yours for g in games)
        state = play_round(state, managers, away_wins)
    assert sizes == [8, 4, 2, 1]
    assert not state.alive  # the home team lost every game
    with pytest.raises(ValueError, match="over"):
        play_round(state, managers, away_wins)


def test_a_saved_run_comes_back_the_same(tmp_path):
    state, managers = a_run()
    state = play_round(state, managers, away_wins)
    save(state, tmp_path / "run.json")
    assert load(tmp_path / "run.json") == state


def test_a_new_run_does_not_write_over_a_save(tmp_path):
    path = tmp_path / "run.json"
    path.write_text("{}")
    with pytest.raises(SystemExit):
        cli.run(["--save", str(path)])
    assert path.read_text() == "{}"


def test_every_rating_shows_in_one_axis_of_the_outline():
    """A rating the sim gains needs a place in `outline.GROUPS`."""
    person = new_player(random.Random(1), "p", Position.WING)
    grouped = [n for names in GROUPS.values() for n in names]
    assert len(grouped) == len(set(grouped))
    assert set(person.ratings) <= set(grouped)


def test_an_outline_ranks_him_among_his_position():
    """Half the prospects fall short of the middle on every axis, guards and bigs alike, and
    a better rating never shrinks his shape."""
    for position in Position:
        shapes = [outline(p) for p in prospects(position)]
        for axis in GROUPS:
            assert sum(s[axis] < 0.5 for s in shapes) == pytest.approx(len(shapes) / 2, abs=5)
    person = new_player(random.Random(1), "p", Position.BIG)
    better = replace(person, ratings=person.ratings | {"three": 1.0})
    assert outline(better)["talent"] > outline(person)["talent"]
    assert outline(better)["skill"] == outline(person)["skill"]


def test_a_coach_moves_his_traits_ratings_and_an_average_one_moves_nothing():
    rng = random.Random(1)
    person = new_player(rng, "p", Position.WING)
    average = replace(new_coach(rng, "c"), communication=0.5, motor=0.5, execution=0.5)
    assert bridge.effective_ratings(person, average) == person.ratings
    talker = replace(average, communication=0.9)
    moved = {k for k, v in bridge.effective_ratings(person, talker).items()
             if v > person.ratings[k]}
    assert moved == {"awareness", "composure"}


def test_the_people_drafted_are_the_ones_on_the_floor():
    state, managers = a_run()
    game = matchups(state, managers)[0]
    opening = bridge.opening_state(game)
    for slot, person_id in enumerate(game.away_five, start=1):
        person, seat = game.away.player(person_id), opening.player(f"away-{slot}")
        assert seat.body.height_in == person.physique.height_in
        assert seat.profile == Profile(**bridge.effective_ratings(person, game.away.coach))


def test_a_lineup_is_five_of_the_clubs_own():
    state, _ = a_run()
    a, b = state.clubs[:2]
    five = tuple(p.id for p in a.players)
    with pytest.raises(ValueError, match="five different"):
        Matchup(a, b, five[:4] + five[:1], tuple(p.id for p in b.players), "0")
    with pytest.raises(KeyError):
        Matchup(a, b, five, five, "0")


@pytest.mark.slow
def test_a_real_game_ends_the_same_way_twice_and_its_box_adds_up():
    state, managers = a_run()
    game = matchups(state, managers)[0]
    first = bridge.simulate(game)
    assert first == bridge.simulate(game)
    assert first.home_points != first.away_points
    for club, five, points in ((game.home, game.home_five, first.home_points),
                               (game.away, game.away_five, first.away_points)):
        assert sum(first.lines[i]["pts"] for i in five) == points, club.id
