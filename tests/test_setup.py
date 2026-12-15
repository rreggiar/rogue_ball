from dataclasses import replace

import pytest

from rogue_ball import court
from rogue_ball.sim.setup import five_out_vs_man, new_possession
from rogue_ball.sim.state import BallHeld, BallInFlight, GameState, Score, Team, ball_position


@pytest.mark.parametrize("team, basket", [(Team.HOME, court.LEFT_RIM), (Team.AWAY, court.RIGHT_RIM)])
def test_five_out_vs_man(team, basket):
    state = five_out_vs_man(team)
    assert state.basket == basket and state.offense is team
    offense, defense = state.team(team), state.team(team.opponent)
    assert len(offense) == len(defense) == 5
    assert len({p.id for p in state.players}) == 10
    for o, d in zip(offense, defense):
        assert d.position.distance_to(basket) < o.position.distance_to(basket)
        assert court.is_three_point(o.position, basket)
        assert d.assignment == o.id and o.assignment is None
        assert o.target == o.position and d.target == d.position
        assert 0 <= o.position.x <= court.LENGTH and 0 <= o.position.y <= court.WIDTH


def test_on_ball_defender_is_three_feet_goal_side():
    state = five_out_vs_man()
    holder, defender = state.player("home-1"), state.player("away-1")
    assert holder.position.distance_to(defender.position) == pytest.approx(3.0)


def test_ball_starts_with_offense():
    state = five_out_vs_man()
    assert isinstance(state.ball, BallHeld)
    assert state.player(state.ball.holder).team is state.offense
    assert ball_position(state) == state.player(state.ball.holder).position


def test_ball_in_flight_position_interpolates():
    state = five_out_vs_man()
    a, b = state.players[0].position, state.players[1].position
    flight = BallInFlight("home-1", "home-2", a, b, launch_tick=0, arrival_tick=10)
    mid = ball_position(GameState(5, state.players, flight, state.offense, state.basket))
    assert mid.x == pytest.approx((a.x + b.x) / 2)
    assert mid.y == pytest.approx((a.y + b.y) / 2)


def test_new_possession_keeps_clock_and_score():
    state = replace(five_out_vs_man(), tick=321, score=Score(home=7, away=4), possession=9)
    nxt = new_possession(state, Team.AWAY)
    assert (nxt.tick, nxt.score, nxt.possession) == (321, Score(7, 4), 10)
    assert nxt.offense is Team.AWAY and nxt.basket == court.RIGHT_RIM
    assert nxt.ball == BallHeld("away-1")


def test_score_add():
    assert Score().add(Team.HOME, 3).add(Team.AWAY, 2) == Score(3, 2)
    assert Score(5, 1)[Team.AWAY] == 1
