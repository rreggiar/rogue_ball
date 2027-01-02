"""What a box score says of a player's ratings, against what was to be expected of him.

tests/meta_lines.json holds 64 games the sim played, recorded 2027-01-01: the first round
of four drafted fields with two-minute quarters (run seeds 2000-2003) and of four with
three-minute ones (3000-3003). None of them was used to fit expect.py.
"""

import json
import statistics
from dataclasses import replace
from pathlib import Path

import pytest

from rogue_ball.meta.expect import showings
from rogue_ball.meta.model import AVERAGE, Person, Physique, Position

RATINGS = ("three", "finishing", "mid", "rebounding", "motor", "passing", "handle", "awareness",
           "hands")
SHOWN = ("three", "finishing", "mid", "rebounding", "passing", "hands")
NOTHING = dict.fromkeys(
    ("pts", "fgm", "fga", "tpm", "tpa", "ftm", "fta", "reb", "ast", "stl", "to"), 0)
TICKS = 11_000
AVERAGE_MAN = Person("p", "P", Position.WING, dict.fromkeys(RATINGS, AVERAGE),
                     Physique(78.0, 215.0, 82.0, 20.0, 20.0, 6.0))


def recorded():
    """(person, line, ticks) for every starter in the recorded games."""
    data = json.loads((Path(__file__).parent / "meta_lines.json").read_text())
    return [(replace(AVERAGE_MAN, position=Position(position),
                     ratings=dict(zip(data["ratings"], ratings, strict=True)),
                     physique=replace(AVERAGE_MAN.physique, height_in=height)),
             dict(zip(data["stats"], stats, strict=True)), game["ticks"])
            for game in data["games"] for position, height, ratings, stats in game["players"]]


def shown(rating, ticks=TICKS, person=AVERAGE_MAN, **line):
    """His Showing in `rating` for a line, or None."""
    return {s.rating: s for s in showings(person, NOTHING | line, ticks)}.get(rating)


def rated(**ratings):
    return replace(AVERAGE_MAN, ratings=AVERAGE_MAN.ratings | ratings)


@pytest.mark.parametrize("rating", SHOWN)
def test_players_low_and_high_in_a_rating_meet_expectations_alike(rating):
    seen = sorted((person.ratings[rating], s.surprise) for person, line, ticks in recorded()
                  for s in showings(person, line, ticks) if s.rating == rating)
    surprises = [surprise for _, surprise in seen]
    half = len(seen) // 2
    for group in (surprises[:half], surprises[half:]):
        assert statistics.mean(group) == pytest.approx(0.0, abs=0.3)
        assert statistics.stdev(group) == pytest.approx(1.0, abs=0.2)


@pytest.mark.parametrize("rating", ("rebounding", "passing", "hands"))
def test_judged_as_average_men_the_stars_would_surprise(rating):
    """Why the expectation is his own: without it the best would grow for being the best."""
    lines = sorted(recorded(), key=lambda row: row[0].ratings[rating])
    best = lines[-len(lines) // 4:]
    as_average = [shown(rating, ticks, **line).surprise for _, line, ticks in best]
    as_himself = [shown(rating, ticks, person, **line).surprise for person, line, ticks in best]
    assert statistics.mean(as_average) > statistics.mean(as_himself) + 0.2


def test_a_hot_night_from_three_is_good_and_a_cold_one_bad():
    hot = shown("three", fgm=5, fga=8, tpm=5, tpa=8)
    cold = shown("three", fgm=1, fga=8, tpm=1, tpa=8)
    assert hot.surprise > 1 and cold.surprise < -1
    assert hot.usage == cold.usage == 1.0


@pytest.mark.parametrize("rating, line", [
    ("three", {"fgm": 3, "fga": 8, "tpm": 3, "tpa": 8}), ("finishing", {"fgm": 3, "fga": 6}),
    ("mid", {"ftm": 3, "fta": 4}), ("rebounding", {"reb": 3}), ("passing", {"ast": 3}),
    ("hands", {"stl": 1})])
def test_the_same_line_surprises_less_from_a_better_player(rating, line):
    assert shown(rating, person=rated(**{rating: 0.8}), **line).surprise \
        < shown(rating, person=rated(**{rating: 0.3}), **line).surprise


def test_a_shot_not_taken_says_nothing():
    assert {s.rating for s in showings(AVERAGE_MAN, NOTHING, TICKS)} \
        == {"rebounding", "passing", "hands"}


def test_threes_do_not_count_as_finishing():
    assert shown("finishing", fgm=4, fga=8, tpm=4, tpa=8) is None


def test_more_shots_are_more_use_up_to_a_typical_starters():
    one, two, nine = (shown("three", fga=n, tpa=n).usage for n in (1, 2, 9))
    assert 0 < one < two < nine == 1.0


def test_use_and_expectation_follow_the_length_of_the_game():
    assert shown("three", TICKS, tpa=1, fga=1).usage \
        == pytest.approx(shown("three", 2 * TICKS, tpa=2, fga=2).usage)
    assert shown("rebounding", TICKS, reb=3).surprise \
        > shown("rebounding", 2 * TICKS, reb=3).surprise


def test_his_use_on_the_glass_does_not_depend_on_how_it_went():
    """Or a good game would count for more than a bad one, and everybody would drift up."""
    assert shown("rebounding", reb=0).usage == shown("rebounding", reb=9).usage > 0


def test_a_game_never_played_says_nothing():
    assert showings(AVERAGE_MAN, NOTHING, 0) == ()
