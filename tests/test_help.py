from dataclasses import replace

from rogue_ball.court import Point
from rogue_ball.sim.driving import drive_target
from rogue_ball.sim.help import help_the_ball, helper, in_lane
from rogue_ball.sim.setup import five_out_vs_man

DRIVER = Point(30.0, 25.0)
DRIVING = Point(-15.0, 0.0)  # home attacks the rim at x = 5.25


def drive(ratings=None, **moves):
    """Home's 1 drives down the middle from (30, 25); his man, away-1, is beaten behind him
    and frozen. `moves`: other players' positions; `ratings`: id -> profile changes."""
    state = five_out_vs_man()
    spots = {"home-1": DRIVER, "away-1": Point(34.0, 25.0), **moves}
    ratings = ratings or {}

    def place(p):
        p = replace(p, position=spots.get(p.id, p.position),
                    profile=replace(p.profile, **ratings.get(p.id, {})))
        if p.id == "home-1":
            p = replace(p, velocity=DRIVING, target=drive_target(p.position, state.basket))
        if p.id == "away-1":
            p = replace(p, held_until=10_000)
        return p

    return replace(state, players=tuple(place(p) for p in state.players))


def test_a_loose_drive_draws_one_helper_into_his_path_who_keeps_his_man():
    state = drive()
    d, spot = helper(state)
    after = help_the_ball(state)
    assert d.id != "away-1" and after.player(d.id).assignment == d.assignment
    assert after.player(d.id).target == spot
    assert in_lane(spot, DRIVER, state.basket)


def test_the_helper_meets_the_driver_where_he_gets_there_first():
    """A helper beside the lane steps up into it; one farther off meets him deeper."""
    near = drive(**{"away-5": Point(12.0, 20.0)})
    deep = drive(**{"away-5": Point(8.0, 14.0)})
    assert helper(near)[0].id == helper(deep)[0].id == "away-5"
    rim = near.basket
    assert helper(near)[1].distance_to(rim) > helper(deep)[1].distance_to(rim)


GAPS = {"away-2": Point(18.0, 33.0), "away-3": Point(18.0, 17.0),  # wings sagged to the gaps
        "away-4": Point(5.25, 47.0), "away-5": Point(5.25, 3.0)}  # bigs out of reach, in the corners


def test_the_defense_helps_off_the_non_shooter():
    off_3 = helper(drive({"home-2": {"three": 0.1}, "home-3": {"three": 0.9}}, **GAPS))[0]
    off_2 = helper(drive({"home-2": {"three": 0.9}, "home-3": {"three": 0.1}}, **GAPS))[0]
    assert off_3.assignment == "home-2" and off_2.assignment == "home-3"


def test_a_defender_behind_the_play_cannot_help():
    state = drive(**{p: Point(40.0, y) for p, y in
                     (("away-2", 40.0), ("away-3", 10.0), ("away-4", 45.0), ("away-5", 5.0))})
    assert helper(state) is None


def test_no_help_while_his_own_man_is_still_in_front():
    assert helper(drive(**{"away-1": Point(14.0, 25.0)})) is None


def test_no_help_when_the_handler_is_not_driving():
    state = drive()
    walking = replace(state, players=tuple(replace(p, target=Point(12.0, 20.0)) if p.id == "home-1"
                                           else p for p in state.players))
    assert helper(walking) is None


def test_no_help_when_a_defender_already_stands_in_the_drivers_path():
    """A drop big waiting in the paint is help already there."""
    assert helper(drive(**{"away-5": Point(9.0, 25.5)})) is None


def test_no_help_for_a_ball_nobody_has_picked_up_yet():
    """Early in a break nobody guards the ball: the stopper and protector are the help."""
    state = drive()
    loose = replace(state, players=tuple(replace(p, assignment=None) if p.id == "away-1" else p
                                         for p in state.players))
    assert helper(loose) is None


def test_the_helper_in_front_stays_the_helper():
    """Once away-4 is in front, he keeps the ball even if another would now be cheaper."""
    assert helper(drive(**{"away-4": Point(27.0, 25.0)}))[0].id == "away-4"
