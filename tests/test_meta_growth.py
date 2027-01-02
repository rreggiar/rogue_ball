"""How a win changes the players who won it."""

from dataclasses import replace

import pytest

from rogue_ball.meta import growth
from rogue_ball.meta.generate import prospects
from rogue_ball.meta.model import Position, Showing


def a_player():
    """The first wing with room to move both ways in every rating."""
    return next(p for p in prospects(Position.WING)
                if all(0.1 < r < 0.9 for r in p.ratings.values()))


def moved(person, *showings, **more):
    return {c.trait: c.amount for c in growth.changes(person, showings, **more)}


def test_every_rating_has_a_fallback_that_exists():
    """A rating the sim gains needs a row in `growth.FALLBACKS`."""
    ratings = set(a_player().ratings)
    assert ratings <= set(growth.FALLBACKS)
    assert {to for _, to in growth.FALLBACKS.values()} <= ratings | {growth.SPEED}
    assert max(len(why) for why, _ in growth.FALLBACKS.values()) <= 24  # the screen's column


def test_surprise_sets_the_direction_and_usage_how_far():
    person = a_player()
    hot, cold = (moved(person, Showing("three", 1.0, s))["three"] for s in (1.0, -1.0))
    lift = growth.WIN_LIFT
    assert hot == pytest.approx(growth.STEP + lift) and cold == pytest.approx(-growth.STEP + lift)
    half = moved(person, Showing("three", 0.5, 1.0))["three"]
    assert half == pytest.approx(growth.STEP / 2 + lift)
    wild = moved(person, Showing("three", 1.0, 9.0))["three"]
    assert wild == pytest.approx(growth.STEP * growth.MOST_SURPRISE + lift)


def test_a_fall_lifts_its_fallback_less_than_it_cost():
    """Spec (user, 2027-01-01): every decrease comes with a small increase elsewhere."""
    person = a_player()
    quiet, missed = moved(person), moved(person, Showing("three", 1.0, -1.0))
    gain = missed["rebounding"] - quiet["rebounding"]
    assert 0 < gain < -missed["three"]


def test_top_speed_rises_a_little_and_only_so_far_in_a_run():
    person = a_player()
    beaten = Showing("handle", 1.0, -2.0)
    gain = moved(person, beaten)["max_speed"]
    assert 0 < gain < 0.01 * person.physique.max_speed
    assert "max_speed" not in moved(person, beaten, speed_gained=growth.MOST_SPEED)


def test_a_win_alone_lifts_every_rating_a_little():
    person = a_player()
    assert moved(person) == pytest.approx(dict.fromkeys(person.ratings, growth.WIN_LIFT))


def test_he_is_his_old_self_plus_the_changes_and_never_past_the_scale():
    person = a_player()
    person = replace(person, ratings=person.ratings | {"three": 0.99})
    after = growth.grown(person, growth.changes(
        person, (Showing("three", 1.0, 2.0), Showing("handle", 1.0, -1.0))))
    assert after.ratings["three"] == pytest.approx(1.0)
    assert after.ratings["handle"] < person.ratings["handle"]
    assert after.physique.max_speed > person.physique.max_speed
    assert after.physique.height_in == person.physique.height_in
