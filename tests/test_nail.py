from dataclasses import replace

from rogue_ball.court import Point
from rogue_ball.sim.nail import NAIL_OUT, nail, nail_defender, nail_help
from rogue_ball.sim.setup import five_out_vs_man
from rogue_ball.sim.state import BallHeld, Help, Scheme, Team


def _ball_on_wing(help_=Help.NORMAL):
    """Ball to home-2, out on the wing; home-1 stands at the top, nearer the middle."""
    state = five_out_vs_man()
    state = replace(state, ball=BallHeld("home-2"),
                    calls=state.calls.set_help(Team.AWAY, help_))
    return state


def test_the_nail_is_the_free_throw_lines_middle():
    state = five_out_vs_man()
    assert nail(state).distance_to(state.basket) == NAIL_OUT
    assert nail(state).y == state.basket.y


def test_with_the_ball_on_the_wing_the_top_mans_defender_takes_the_nail():
    state = _ball_on_wing()
    assert nail_defender(state).assignment == "home-1"
    before = state.player(nail_defender(state).id)
    after = nail_help(state).player(before.id)
    assert after.target.distance_to(nail(state)) < before.target.distance_to(nail(state))


def test_the_help_call_sets_how_far_he_sits():
    gap = {h: nail_help(_ball_on_wing(h)).player("away-1").target.distance_to(
        nail(_ball_on_wing(h))) for h in Help}
    assert gap[Help.LOAD] < gap[Help.NORMAL] < gap[Help.STAY_HOME]
    assert nail_defender(_ball_on_wing(Help.STAY_HOME)) is None


def test_no_nail_with_the_ball_in_the_middle():
    assert nail_defender(five_out_vs_man()) is None  # ball at the top: wings sit in gaps


def test_no_nail_in_zone_or_with_the_ball_inside():
    state = _ball_on_wing()
    assert nail_defender(replace(state, calls=state.calls.set(Team.AWAY, Scheme.ZONE_2_3))) is None
    inside = replace(state, players=tuple(
        replace(p, position=Point(12.0, 30.0)) if p.id == "home-2" else p for p in state.players))
    assert nail_defender(inside) is None


def _roll_by(at):
    """Ball on the wing; home-4 rolls at the rim from `at`, toward the rim."""
    state = _ball_on_wing()
    return replace(state, players=tuple(
        replace(p, position=at, rolling=True, velocity=Point(-15.0, -2.0)) if p.id == "home-4"
        else p for p in state.players))


def _off_line(p, a, b):
    dx, dy = b.x - a.x, b.y - a.y
    t = ((p.x - a.x) * dx + (p.y - a.y) * dy) / (dx * dx + dy * dy)
    return p.distance_to(Point(a.x + t * dx, a.y + t * dy))


def test_the_nail_man_bumps_a_roll_going_by_then_goes_back():
    """User, 2027-01-01 (the Low Man entry): the nail defender bumps the roller early, as
    he passes within his reach, without leaving his man for long."""
    from rogue_ball.sim.nail import BUMP_REACH

    state = _roll_by(Point(34.0, 30.0))
    d = nail_defender(state)
    assert d.id == "away-1"
    target = nail_help(state).player(d.id).target
    roller = state.player("home-4")
    assert _off_line(target, roller.position, state.basket) < 1.0  # in the roll's path
    assert target.distance_to(d.position) <= BUMP_REACH
    past = _roll_by(Point(20.0, 27.0))  # by him: back to the nail
    assert nail_help(past).player(d.id).target == nail_help(_ball_on_wing()).player(d.id).target
