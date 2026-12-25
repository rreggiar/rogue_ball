from rogue_ball.court import Point
from rogue_ball.fastcopy import replace
from rogue_ball.sim.exposure import exposure
from rogue_ball.sim.setup import five_out_vs_man
from rogue_ball.sim.state import BallDead, BallHeld


def test_a_man_one_pass_away_is_exposed_and_one_a_skip_away_is_not():
    """Home's 3 has the ball on the right wing: the right corner is one pass, the left
    corner a skip across the floor."""
    state = replace(five_out_vs_man(), ball=BallHeld("home-3"))
    assert exposure(state, state.player("home-5")) == 1.0
    assert exposure(state, state.player("home-1")) > exposure(state, state.player("home-2")) \
        > exposure(state, state.player("home-4"))
    assert exposure(state, state.player("home-4")) < 0.2


def test_nobody_is_exposed_at_a_dead_ball():
    rim = Point(5.25, 25.0)
    state = replace(five_out_vs_man(),
                    ball=BallDead(rim, rim, 0, 10, "away-1", "away-2", Point(5.25, -1.0)))
    assert exposure(state, state.player("home-5")) == 0.0


def _defender_of(state, man_id):
    return next(d for d in state.players if d.assignment == man_id)


def test_a_defender_in_the_lane_makes_the_pass_go_around_him():
    """Ball at the top, a skip-length pass to the corner. With the other defenders under
    the rim, the lane is clear; one of them on the line between cuts the man's exposure,
    his own defender there does not."""
    state = replace(five_out_vs_man(), ball=BallHeld("home-1"))
    ball, man = state.player("home-1").position, state.player("home-4")
    middle = Point((ball.x + man.position.x) / 2, (ball.y + man.position.y) / 2)
    own = _defender_of(state, "home-4").id
    helper = _defender_of(state, "home-2").id

    def at(spots):
        return replace(state, players=tuple(replace(p, position=spots.get(p.id, p.position))
                                            for p in state.players))
    under = {d.id: state.basket for d in state.players
             if d.team is not man.team and d.id != own}
    clear = exposure(at(under), man)
    assert exposure(at(under | {helper: middle}), man) < clear
    assert exposure(at(under | {own: middle}), man) == clear
