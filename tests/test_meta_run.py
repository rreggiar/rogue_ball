"""The meta-game: drafting, the bracket, saving, and its boundary with the sim."""

import ast
import json
import random
import subprocess
import sys
from dataclasses import asdict, replace
from pathlib import Path

import pytest

import rogue_ball.meta
from rogue_ball.box_score import Line
from rogue_ball.meta import bridge, cli
from rogue_ball.meta.generate import new_coach, new_player, prospects
from rogue_ball.meta.manager import ComputerManager, best_five, strength
from rogue_ball.meta.market import RULES, Pickup, offers, settle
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
    take_pickups,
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


def test_a_round_moves_the_winners_who_played_and_nobody_else():
    state, managers = a_run()
    state = take_pickups(play_round(state, managers, away_wins), managers)  # now with a bench
    games = matchups(state, managers)
    idle = dict.fromkeys(asdict(Line()), 0)

    def nobody_did_a_thing(games):
        return tuple(GameResult(g.home.id, g.away.id, 20, 21, 10_000,
                                {i: idle for i in (*g.home_five, *g.away_five)}) for g in games)
    after = play_round(state, managers, nobody_did_a_thing)
    played = {i for g in games for i in g.away_five}
    assert {c.person for c in after.changes[-1]} == played
    for before, now in zip(state.clubs, after.clubs, strict=True):
        for old, new in zip(before.players, now.players, strict=True):
            assert (old != new) == (old.id in played)
    assert len(after.changes) == len(after.rounds)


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


def everyone(state):
    """Ids of every player and every coach, in any club."""
    return (sorted(p.id for c in state.clubs for p in c.players),
            sorted(c.coach.id for c in state.clubs))


class Scripted(ComputerManager):
    """Answers every pickup with `choose(club, beaten, offers)`."""

    def __init__(self, choose):
        super().__init__(random.Random(0))
        self.choose = choose

    def pickup(self, club, beaten, offers):
        return self.choose(club, beaten, offers)


def after_round(rounds, choose):
    """A run whose every club picks by `choose`, just after `rounds` rounds."""
    state, managers = a_run()
    managers = {i: Scripted(choose) for i in managers}
    for _ in range(rounds):
        state = play_round(take_pickups(state, managers), managers, away_wins)
    return state, managers


def last_offer(club, beaten, offers):
    return offers[-1]


def test_a_winner_adds_after_two_rounds_then_swaps_then_nothing():
    """Spec (user, 2027-01-01): add in the first two rounds, swap after the semifinal."""
    sizes = []
    for rounds in (1, 2, 3, 4):
        before, managers = after_round(rounds, last_offer)
        state = take_pickups(before, managers)
        winner = state.rounds[-1][0].winner
        sizes.append(len(state.club(winner).players))
        taken = state.club(winner).players != before.club(winner).players
        assert taken == (rounds < 4)
    assert sizes == [6, 7, 7, 7]


def test_nobody_is_ever_in_two_clubs_or_in_none():
    for choose in (last_offer, lambda club, beaten, offers: offers[1]):  # players, then coaches
        drafted = everyone(a_run()[0])
        for rounds in (1, 2, 3, 4):
            state, managers = after_round(rounds, choose)
            assert everyone(take_pickups(state, managers)) == drafted


def test_a_coach_or_a_player_but_not_both():
    """In every round the coach is on offer instead of a player, and so is passing."""
    a, b = a_run()[0].clubs[:2]
    for rule in RULES:
        offered = offers(rule, a, b)
        assert offered[0] == Pickup(a.id, b.id)
        assert Pickup(a.id, b.id, coach=b.coach.id) in offered
        assert not any(o.coach and o.player for o in offered)
    hired, left = settle(Pickup(a.id, b.id, coach=b.coach.id), a, b)
    assert (hired.coach, left.coach) == (b.coach, a.coach)
    assert (hired.players, hired.name) == (a.players, a.name)


@pytest.mark.parametrize(("rounds", "cheat"), [
    (1, lambda a, b: Pickup(a.id, b.id, player=a.players[0].id)),  # his own
    (1, lambda a, b: Pickup(a.id, b.id, player=b.players[0].id, leaves=a.players[0].id)),
    (1, lambda a, b: Pickup(a.id, b.id, player=b.players[0].id, coach=b.coach.id)),
    (1, lambda a, b: Pickup(b.id, a.id, player=b.players[0].id)),  # for another club
    (3, lambda a, b: Pickup(a.id, b.id, player=b.players[0].id)),  # an add when it is a swap
    (3, lambda a, b: Pickup(a.id, b.id, player=b.players[0].id, leaves=b.players[1].id)),
])
def test_a_pickup_must_be_on_offer(rounds, cheat):
    state, managers = after_round(rounds, last_offer)
    managers = {i: Scripted(lambda a, b, offers: cheat(a, b)) for i in managers}
    with pytest.raises(ValueError, match="not on offer"):
        take_pickups(state, managers)


def test_the_computer_takes_what_helps_its_five_most():
    a, b = a_run()[0].clubs[:2]
    manager = ComputerManager(random.Random(0))
    star = replace(b.players[2], ratings=dict.fromkeys(b.players[2].ratings, 1.0))
    scrubs = tuple(replace(p, ratings=dict.fromkeys(p.ratings, 0.0)) for p in b.players)
    poor = replace(b.coach, communication=0, motor=0, execution=0)
    great = replace(b.coach, communication=1, motor=1, execution=1)

    def taken(beaten, rule):
        return manager.pickup(a, beaten, offers(rule, a, beaten))
    for rule in RULES:
        assert taken(replace(b, players=(*scrubs[:2], star, *scrubs[3:])), rule).player == star.id
        assert taken(replace(b, players=scrubs, coach=great), rule).coach == great.id
        assert taken(replace(b, players=scrubs, coach=poor), rule) == Pickup(a.id, b.id)


def test_the_computer_gets_stronger_and_keeps_every_position():
    for seed in range(5):
        state, managers = a_run(seed)
        while state.champion is None:
            played = play_round(state, managers, away_wins)
            state = take_pickups(played, managers)
            for club_id in state.still_in:
                club = state.club(club_id)
                assert strength(club) >= strength(played.club(club_id))
                assert {p.position for p in best_five(club)} == set(Position)


def test_pickups_are_taken_once_and_a_save_in_between_changes_nothing(tmp_path):
    state, managers = a_run()
    played = play_round(state, managers, away_wins)
    assert not state.pickups_due and played.pickups_due
    save(played, tmp_path / "run.json")
    resumed = load(tmp_path / "run.json")
    assert resumed.pickups_due
    picked = take_pickups(played, managers)
    assert take_pickups(resumed, computer_managers(7)) == picked
    assert not picked.pickups_due and take_pickups(picked, managers) is picked
    save(picked, tmp_path / "run.json")
    assert load(tmp_path / "run.json") == picked


def test_a_save_from_before_pickups_still_loads(tmp_path):
    """Two rounds without a pickup: only the last one is offered."""
    state, managers = a_run()
    for _ in range(2):
        state = play_round(state, managers, away_wins)
    path = tmp_path / "run.json"
    save(state, path)
    record = json.loads(path.read_text())
    del record["pickups"]
    for club in record["clubs"]:
        del club["name"]
    path.write_text(json.dumps(record))
    old = load(path)
    assert old == state and old.pickups_due
    picked = take_pickups(old, managers)
    assert [len(p) for p in picked.pickups] == [0, 4] and not picked.pickups_due


def test_old_results_read_the_same_after_the_coach_has_gone():
    state, managers = after_round(1, lambda club, beaten, offers: offers[1])
    picked = take_pickups(state, managers)
    names = [[cli.label(s, i) for g in s.rounds[0] for i in (g.home, g.away)]
             for s in (state, picked)]
    assert names[0] == names[1]
    assert state.clubs[0].coach.name in cli.pickup_lines(picked, 0)[0]


def test_a_headless_bracket_is_the_same_stopped_and_resumed(monkeypatch, tmp_path, capsys):
    monkeypatch.setattr(cli, "simulate_all", lambda games, workers: away_wins(games))
    straight = cli.run(["--save", str(tmp_path / "a.json")])
    for _ in range(4):
        resume = ["--resume"] if (tmp_path / "b.json").exists() else []
        stopped = cli.run(["--save", str(tmp_path / "b.json"), "--rounds", "1", *resume])
    assert stopped == straight and straight.champion and len(straight.pickups) == 3
    assert "champion" in capsys.readouterr().out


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
