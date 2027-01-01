import math
import random
from dataclasses import replace
from statistics import mean

import pytest

from rogue_ball import court
from rogue_ball.court import Point
from rogue_ball.sim.ball_path import (
    BALL_RADIUS,
    BOARD_TOP,
    RIM_HEIGHT,
    Arc,
    BallPath,
    board_x,
    falling,
)
from rogue_ball.sim.breaks import corner_lane, outlet_spot_at
from rogue_ball.sim.events import (
    BallStripped,
    KnockedOut,
    LooseBallRecovered,
    PossessionStarted,
    Rebound,
    TeamRebound,
)
from rogue_ball.sim.possession import spot_for
from rogue_ball.sim.rebounding import (
    carom,
    crash_boards,
    crashers,
    depth,
    resolve_rebound,
    secure_chance,
    take_chance,
)
from rogue_ball.sim.setup import five_out_vs_man
from rogue_ball.sim.state import (
    BallDead,
    BallHeld,
    BallLoose,
    BallShot,
    Glass,
    GlassCalls,
    Pace,
    PaceCalls,
    Team,
)

RIM = court.LEFT_RIM  # home attacks it
FAR = Point(80.0, 25.0)  # out of everyone's way


def place(state, **where):
    """Put players (home_1=Point(...)) where given and everyone else far away."""
    spots = {k.replace("_", "-"): v for k, v in where.items()}
    players = tuple(replace(p, position=spots.get(p.id, FAR), target=spots.get(p.id, FAR))
                    for p in state.players)
    return replace(state, players=players)


def miss_from(spot, tick=0):
    return BallShot("home-1", spot, RIM, tick, tick + 20, made=False, points=2)


def loose_at(state, spot, down_at=0):
    return replace(state, ball=BallLoose(RIM, spot, down_at - 10, down_at))


def test_a_missed_dunk_comes_off_the_rim_marked_as_one():
    state, rng = five_out_vs_man(), random.Random(0)
    shot = replace(miss_from(Point(RIM.x + 2.0, RIM.y)), dunk=True)
    assert carom(state, shot, rng, 20).dunk
    assert not carom(state, miss_from(Point(15.0, 45.0)), rng, 20).dunk


def test_caroms_go_long_and_longer_from_further_out():
    """Spec change (sim/ball_path.py): where a miss comes down is now its path off the rim,
    so the bounds are the physics' (a three off the wing comes down about 5 ft out, 6 in 10
    on the far side; a 3-footer about 1.6 ft out), not the old drawn carom's."""
    state, rng = five_out_vs_man(), random.Random(0)
    wing = Point(15.0, 45.0)  # above the rim: the long side is below it
    long = [carom(state, miss_from(wing), rng, 20).end for _ in range(500)]
    assert sum(p.y < RIM.y for p in long) / len(long) > 0.55
    near = Point(RIM.x + 3.0, RIM.y)
    short = [carom(state, miss_from(near), rng, 20).end for _ in range(500)]
    assert (mean(p.distance_to(RIM) for p in long)
            > mean(p.distance_to(RIM) for p in short) + 2.5)


def test_a_carom_goes_out_where_it_touches_the_floor_over_a_line():
    """Spec change: a carom is no longer kept a foot inside the lines; it goes out where it
    first touches the floor on or over one, or passes over the backboard (NBA rule 8); over a
    line in the air it is in play."""
    state, rng = five_out_vs_man(), random.Random(1)
    corner = Point(RIM.x, 3.0)
    went_out = 0
    for _ in range(300):
        ball = carom(state, miss_from(corner), rng, 20)
        path = ball.path
        if path.out is None:
            continue
        went_out += 1
        if path.height(path.out) > BOARD_TOP:  # over the backboard: out up there
            assert path.point(path.out).x < board_x(RIM)
            continue
        assert path.height(path.out) == pytest.approx(BALL_RADIUS)
        assert not court.inside_lines(path.point(path.out))
        bounces = [a for a in path.arcs if a.z == BALL_RADIUS and a.t < path.out]
        assert all(court.inside_lines(Point(a.x, a.y)) for a in bounces)  # in bounds till then
    assert went_out


def test_a_ball_nobody_reaches_stays_loose():
    """(2026-12-31, feature/loose-hands: GRAB_RANGE is gone; a ball on the floor 4.5 ft off
    him is beyond his hand, sim/hands.py.)"""
    spot = Point(12.0, 25.0)
    state = loose_at(place(five_out_vs_man(), home_2=Point(spot.x + 4.5, 25.0)), spot)
    after, events = resolve_rebound(state, random.Random(0))
    assert events == [] and after.ball == state.ball


def test_the_ball_is_not_taken_before_it_comes_down():
    spot = Point(12.0, 25.0)
    state = loose_at(place(five_out_vs_man(), away_2=spot), spot, down_at=5)
    assert resolve_rebound(state, random.Random(0)) == (state, [])


def first_taker(state, rng, ticks=40):
    """Who takes the ball, tick by tick, holding everyone where he is."""
    for k in range(ticks):
        events = resolve_rebound(replace(state, tick=state.tick + k), rng)[1]
        if events:
            return events[0].player
    return None


def board_share(state, spot, player, rolls=2000):
    """How often `player` gets a ball lying at `spot`. (2026-12-31, feature/loose-hands: a
    hand on it secures it at a chance each tick, not in one roll, so the board is run tick by
    tick until someone has it.)"""
    rng, state = random.Random(0), loose_at(state, spot)
    return sum(first_taker(state, rng) == player for _ in range(rolls)) / rolls


def test_reach_and_being_closer_win_more_boards():
    """(2026-12-31, feature/loose-hands: a ball on the floor is no longer rolled with a
    "long reach counts as closer" weight; reaching down to it, the big's longer arm is a
    smaller edge, so the tie is > .5, not > .6.)"""
    spot = Point(12.0, 25.0)
    # teammates, so only reach and distance differ
    tie = place(five_out_vs_man(), home_5=Point(spot.x + 1.5, 25.0),
                home_1=Point(spot.x - 1.5, 25.0))  # same distance; the big reaches further
    assert board_share(tie, spot, "home-5") > 0.5
    nearer = place(five_out_vs_man(), home_1=Point(spot.x + 1.0, 25.0),
                   home_5=Point(spot.x - 4.0, 25.0))
    assert board_share(nearer, spot, "home-1") > 0.6


def test_the_defense_wins_an_even_board_more_often():
    """(2026-12-31, feature/loose-hands: the even board is now the hands sweep with
    BOARD_EDGE 1.35, not the roll with DEFENSIVE_EDGE 4.5: > .55, not > .6.)"""
    spot = Point(12.0, 25.0)
    even = place(five_out_vs_man(), home_5=Point(spot.x + 1.5, 25.0),
                 away_5=Point(spot.x - 1.5, 25.0))
    assert board_share(even, spot, "away-5") > 0.55


def test_a_player_out_of_reach_has_no_chance():
    """(2026-12-31, feature/loose-hands: CONTEST_RANGE is gone; a man 7 ft off the ball has
    no hand on it.)"""
    spot = Point(12.0, 25.0)
    state = place(five_out_vs_man(), home_5=Point(spot.x + 1.0, 25.0),
                  away_5=Point(spot.x - 7.0, 25.0))
    assert board_share(state, spot, "home-5", rolls=200) == 1.0


def test_men_near_the_carom_go_for_it_and_the_rest_do_not():
    spot = Point(18.0, 25.0)  # a long board, outside the paint
    state = loose_at(place(five_out_vs_man(), away_2=Point(12.0, 27.0), away_3=Point(14.0, 40.0),
                           home_2=Point(13.0, 22.0), home_3=Point(30.0, 25.0)), spot)
    going = crashers(state)
    assert {"away-2"} <= going and "away-3" not in going  # by the path / well off it
    assert "home-2" not in going  # a balance call: not a crasher, however near
    sent = crash_boards(state)
    assert sent.player("away-2").target == spot and sent.player("away-3").target != spot


def test_the_defense_always_sends_its_nearest_man():
    spot = Point(18.0, 25.0)
    state = loose_at(place(five_out_vs_man(), away_2=Point(40.0, 25.0)), spot)
    assert "away-2" in crashers(state)


def test_the_bigs_go_for_a_paint_board_from_anywhere_but_not_a_long_one():
    near_rim = Point(RIM.x + 8.0, 27.0)
    deep = Point(RIM.x + 4.0, 47.0)  # a big out in the corner
    state = place(five_out_vs_man(), away_5=deep, home_4=deep, away_1=Point(RIM.x + 9.0, 27.0))
    assert {"away-5", "home-4"} <= crashers(loose_at(state, near_rim))
    long = Point(RIM.x + 17.0, 10.0)
    assert not {"away-5", "home-4"} & crashers(loose_at(state, long))


def test_a_crasher_the_carom_is_not_coming_to_gets_back():
    spot = Point(RIM.x + 15.0, 10.0)
    state = place(five_out_vs_man(), home_2=Point(RIM.x + 10.0, 15.0), home_3=Point(RIM.x + 8.0, 42.0),
                  away_1=Point(RIM.x + 14.0, 12.0))
    state = replace(loose_at(state, spot), glass=GlassCalls(home=Glass.CRASH))
    assert "home-2" in crashers(state) and "home-3" not in crashers(state)
    sent = crash_boards(state)
    own = court.RIGHT_RIM
    assert sent.player("home-3").target.distance_to(own) < court.HALF_LENGTH


def test_the_defense_releases_its_outlet_man_and_leaks_its_wings_on_a_push():
    spot = Point(RIM.x + 8.0, 20.0)
    state = loose_at(place(five_out_vs_man(), away_5=Point(RIM.x + 6.0, 22.0),
                           away_1=Point(30.0, 25.0), away_2=Point(28.0, 40.0)), spot)
    sent = crash_boards(state)
    assert sent.player("away-1").target == outlet_spot_at(RIM, spot.y)
    assert sent.player("away-2").target == state.player("away-2").target  # pull: scheme
    pushed = crash_boards(replace(state, pace=PaceCalls(away=Pace.PUSH)))
    assert pushed.player("away-2").target == corner_lane(court.RIGHT_RIM, 40.0)


def test_an_offensive_rebound_keeps_the_ball_and_the_rest_spread_out():
    spot = Point(12.0, 25.0)
    state = loose_at(place(five_out_vs_man(), home_5=spot), spot)
    after, events = resolve_rebound(state, random.Random(0))
    assert events == [Rebound(0, "home-5", True)]
    assert after.ball == BallHeld("home-5") and after.possession == state.possession
    assert after.player("home-2").target == spot_for(after, after.player("home-2"))


def test_a_defensive_rebound_changes_possession_where_he_stands():
    spot = Point(12.0, 25.0)
    state = loose_at(place(five_out_vs_man(), away_5=spot), spot)
    after, events = resolve_rebound(state, random.Random(0))
    assert [type(e) for e in events] == [Rebound, PossessionStarted]
    assert after.offense is Team.AWAY and after.ball == BallHeld("away-5")
    assert after.player("away-5").position == spot


def test_rebounding_and_hands_raise_a_contenders_take_on_a_board_hands_alone_on_a_race():
    """(2026-12-31, feature/loose-hands: no loose ball is rolled by weight and motor any more;
    a contender's take is his hand on it, by his hands, and on a board his rebounding. Motor
    gets him there (sim/gait.py), weight holds position (sim/boxout.py).)"""
    state = loose_at(five_out_vs_man(), Point(RIM.x + 5.0, RIM.y))
    wing = state.player("home-2")

    def w(s, p):
        return take_chance(s, p, 0.5)

    def rated(**r):
        return replace(wing, profile=replace(wing.profile, **r))

    assert w(state, rated(rebounding=0.9)) > w(state, wing) > w(state, rated(rebounding=0.1))
    assert w(state, rated(hands=0.9)) > w(state, wing) > w(state, rated(hands=0.1))
    race = replace(state, ball=replace(state.ball, stripped_by="away-2", stripped_from="home-1"))
    assert w(race, rated(rebounding=0.9)) == w(race, wing)
    assert w(race, rated(hands=0.9)) > w(race, wing)


def path_ball(state, path):
    return replace(state, ball=BallLoose(RIM, path.point(0.0), 0, 1, "home-1", 20.0, path=path))


def test_a_ball_on_its_path_is_taken_at_a_jump_only_once_he_has_read_it():
    """(2026-12-31, feature/loose-hands: `can_reach` is gone, `depth` is the reach.) Right
    off the rim the ball is over his standing reach; a jump gets him there only after his
    reaction time."""
    falling_from_rim = BallPath(RIM, (Arc(0.0, RIM.x + 2.0, RIM.y, 10.0, 0.0, 0.0, 0.0),))
    state = place(five_out_vs_man(), away_5=Point(RIM.x + 2.0, RIM.y))
    ball = path_ball(state, falling_from_rim).ball
    big = state.player("away-5")
    assert depth(big, ball, 0.0) == 0.0
    assert depth(big, ball, 1.0) > 0.0


def _dropping(state, at, tick):
    """A miss dropping straight down at `at` from rim height, `tick` ticks off the rim."""
    path = BallPath(RIM, (Arc(0.0, at.x, at.y, RIM_HEIGHT, 0.0, 0.0, 0.0),))
    return replace(path_ball(state, path), tick=tick)


def test_a_miss_is_whoevers_hands_it_comes_to():
    """(2026-12-31, feature/geometric-boards: a miss is no longer rolled among everyone
    within CONTEST_RANGE with a DEFENSIVE_EDGE: it goes to a man with a hand on it, the
    deeper inside his reach the surer.)"""
    at = Point(RIM.x + 3.0, RIM.y)
    under = place(five_out_vs_man(), home_2=at, home_3=Point(at.x + 2.5, at.y))  # teammates
    rng = random.Random(0)
    got = [resolve_rebound(_dropping(under, at, 12), rng)[1] for _ in range(400)]
    takers = [e[0].player for e in got if e]
    assert takers.count("home-2") > 2 * takers.count("home-3")  # the man under it, mostly
    away = place(five_out_vs_man(), home_2=Point(at.x + 6.0, at.y))
    assert resolve_rebound(_dropping(away, at, 12), rng) == (_dropping(away, at, 12), [])


def test_a_long_arm_and_a_jump_reach_a_miss_deeper():
    """`depth`: wingspan reaches farther out and higher; a jump only after his read."""
    state = place(five_out_vs_man(), home_2=Point(RIM.x + 3.0, RIM.y))
    ball = _dropping(state, Point(RIM.x + 5.0, RIM.y), 8).ball
    wing = state.player("home-2")
    long = replace(wing, body=replace(wing.body, wingspan_in=wing.body.wingspan_in + 6.0))
    assert depth(long, ball, 0.4) > depth(wing, ball, 0.4) > 0.0
    high = _dropping(state, Point(RIM.x + 3.0, RIM.y), 0).ball
    assert depth(wing, high, 0.0) == 0.0  # at the rim, over his standing reach
    assert depth(wing, high, 0.4) > 0.0  # read and jumping


def test_rebounding_and_hands_secure_a_ball_he_has_a_hand_on():
    wing = five_out_vs_man().player("home-2")

    def rated(**r):
        return replace(wing, profile=replace(wing.profile, **r))

    assert secure_chance(rated(rebounding=0.9), 0.5) > secure_chance(wing, 0.5) \
        > secure_chance(rated(rebounding=0.1), 0.5)
    assert secure_chance(rated(hands=0.9), 0.5) > secure_chance(wing, 0.5) \
        > secure_chance(rated(hands=0.1), 0.5)
    assert secure_chance(wing, 0.8) > secure_chance(wing, 0.3)


def test_a_miss_out_of_bounds_is_the_other_teams_ball_and_a_team_rebound():
    rng = random.Random(0)
    arcs, out = falling(0.0, RIM.x, RIM.y, RIM_HEIGHT, -8.0, 0.0, 2.0)  # off over the baseline
    state = path_ball(place(five_out_vs_man(), home_2=FAR), BallPath(RIM, tuple(arcs), 0.0, out))
    state = replace(state, tick=math.ceil(out * 20))
    after, events = resolve_rebound(state, rng)
    assert isinstance(events[0], TeamRebound) and events[0].team == "away"
    assert events[0].x < 0
    assert after.offense is Team.AWAY and isinstance(events[1], PossessionStarted)


def test_a_miss_out_past_the_corner_is_thrown_in_from_where_a_man_can_stand():
    """The ball came down past the corner (x -8, y -5): the throw-in spot is the line
    nearest where it left the floor, on the apron, not out past both lines (a seed-18
    scout game sat in BallOut for five minutes when it was)."""
    past = BallPath(RIM, (Arc(0.0, -8.0, -5.0, 0.0, 0.0, 0.0, 0.0),), 0.0, 0.0)
    state = path_ball(place(five_out_vs_man(), home_2=FAR), past)
    after, _ = resolve_rebound(replace(state, tick=1), random.Random(0))
    spot = after.ball.spot
    assert -court.BASELINE_APRON <= spot.x and -court.SIDELINE_APRON <= spot.y
    assert spot.x >= 0.0 or spot.y >= 0.0  # behind one line, not both


def test_a_block_out_of_bounds_is_the_shooting_teams_ball_and_its_team_rebound():
    """Out off the blocker, who touched it last (NBA rule 8)."""
    rng = random.Random(0)
    arcs, out = falling(0.0, RIM.x + 3.0, RIM.y, 9.0, -12.0, 0.0, 0.0)  # swatted over the baseline
    state = path_ball(place(five_out_vs_man(), home_2=FAR), BallPath(RIM, tuple(arcs), 0.0, out))
    state = replace(state, tick=math.ceil(out * 20), ball=replace(state.ball, blocked_by="away-5"))
    after, events = resolve_rebound(state, rng)
    assert len(events) == 1 and isinstance(events[0], TeamRebound) and events[0].team == "home"
    assert after.offense is Team.HOME and after.possession == state.possession
    assert isinstance(after.ball, BallDead)
    assert after.player(after.ball.inbounder).team is Team.HOME


def test_a_block_out_of_bounds_keeps_what_was_left_on_the_shot_clock():
    """The block never touched the rim, so the clock ran on while it was loose, and a ball
    out of bounds off the defense does not reset it: the throw-in keeps what was left."""
    arcs, out = falling(0.0, RIM.x + 3.0, RIM.y, 9.0, -12.0, 0.0, 0.0)
    state = path_ball(place(five_out_vs_man(), home_2=FAR), BallPath(RIM, tuple(arcs), 0.0, out))
    tick = math.ceil(out * 20)
    state = replace(state, tick=tick, shot_clock_ends=tick + 9 * 20,
                    ball=replace(state.ball, blocked_by="away-5"))
    after, _ = resolve_rebound(state, random.Random(0))
    assert after.shot_clock_ends is None and after.shot_clock_next == 9.0


def stripped_ball(state, at, out=None, **ball):
    """home-1 stripped by away-1 at `at`: the ball lying there (or gone out at `out`).
    (2026-12-31, feature/loose-hands: a man takes a strip only once he has read it, so it
    came loose a second before, at tick -15.)"""
    path = BallPath(RIM, (Arc(0.0, at.x, at.y, 0.0, 0.0, 0.0, 0.0),), 0.0, out)
    loose = BallLoose(at, at, -15, 1, path=path, stripped_by="away-1", stripped_from="home-1")
    return replace(state, tick=5, ball=replace(loose, **ball), shot_clock_ends=200)


def test_a_strip_the_defense_gets_is_the_strippers_steal():
    """Whoever on the defense picks it up, the steal is the stripper's (box_score STL)."""
    spot = Point(30.0, 25.0)
    state = stripped_ball(place(five_out_vs_man(), away_2=spot), spot)
    after, events = resolve_rebound(state, random.Random(0))
    assert events[0] == BallStripped(5, "away-1", "home-1")
    assert isinstance(events[1], PossessionStarted) and after.offense is Team.AWAY


def test_a_strip_the_offense_gets_back_is_still_its_ball():
    """No turnover; the shot clock is not reset (sim/shot_clock.py)."""
    spot = Point(30.0, 25.0)
    state = stripped_ball(place(five_out_vs_man(), home_3=spot), spot)
    after, events = resolve_rebound(state, random.Random(0))
    assert events == [LooseBallRecovered(5, "home-3", True, "home-1")]
    assert after.offense is Team.HOME and after.possession == state.possession
    assert after.ball == BallHeld("home-3") and after.shot_clock_ends == 200


def test_a_strip_out_of_bounds_is_off_the_stripper():
    """Out off the stripper, who touched it last (NBA rule 8): the offense keeps it, with
    what was left on the shot clock."""
    spot = Point(30.0, -0.5)
    state = stripped_ball(place(five_out_vs_man()), spot, out=0.0)
    after, events = resolve_rebound(state, random.Random(0))
    assert events == [KnockedOut(5, "home", "away-1")]
    assert after.offense is Team.HOME and isinstance(after.ball, BallDead)
    assert after.shot_clock_next == (200 - 5) / 20


def test_a_chaser_runs_to_meet_a_rolling_ball_ahead_of_it():
    """(2026-12-31, feature/loose-hands: a chaser runs to where his run first gets him to the
    ball on its path, `meet_spot`, not to where it is.) A ball rolling away from him at 10
    ft/s is met ahead of where it is now, and a ball rolling to him is met short of him."""
    from rogue_ball.sim.rebounding import meet_spot

    at = Point(30.0, 25.0)
    state = place(five_out_vs_man(), away_2=Point(24.0, 25.0))
    away_from = BallPath(RIM, (Arc(0.0, at.x, at.y, BALL_RADIUS, 10.0, 0.0, 0.0),), 0.0, None)
    ball = BallLoose(at, at, 0, 1, path=away_from, stripped_by="away-1", stripped_from="home-1")
    spot = meet_spot(state, state.player("away-2"), ball)
    assert spot.x > at.x + 1.0
    toward = BallPath(RIM, (Arc(0.0, at.x, at.y, BALL_RADIUS, -10.0, 0.0, 0.0),), 0.0, None)
    spot = meet_spot(state, state.player("away-2"), replace(ball, path=toward))
    assert 24.0 < spot.x < at.x


def test_a_missed_pass_flies_on_past_the_receiver_on_a_path():
    """(2026-12-31, feature/loose-hands: a pass nobody caught carries on, at its speed and
    height there, falling and rolling, sim/passing.py `missed_path`, not a fixed 8 ft roll.)"""
    from rogue_ball.sim.pass_types import PassType
    from rogue_ball.sim.passing import rolled
    from rogue_ball.sim.state import BallInFlight

    pass_ = BallInFlight("home-1", "home-2", Point(40.0, 25.0), Point(30.0, 25.0), 0, 10,
                         pass_type=PassType.CHEST)
    ball = rolled(pass_, RIM, 10, 20)
    assert ball.passed_by == "home-1" and ball.path is not None
    assert ball.end.x < 30.0  # on past him, the way it was going
    assert ball.arrival_tick > 10


def test_the_man_who_knocked_it_loose_reads_it_sooner_the_better_his_hands():
    """(2026-12-31, feature/loose-hands: the stripper knows where he hit it, so he reads a
    strip in TOUCH_SHARE of his reaction time, tilted by his hands: sim/miss_read.py
    `touch_ticks`.)"""
    from rogue_ball.sim.miss_read import read_ticks, touch_ticks

    d = five_out_vs_man().player("away-1")

    def rated(**r):
        return replace(d, profile=replace(d.profile, **r))

    assert touch_ticks(d) < read_ticks(d)
    assert touch_ticks(rated(hands=0.9)) < touch_ticks(d) < touch_ticks(rated(hands=0.1))
    assert touch_ticks(rated(awareness=0.9)) < touch_ticks(rated(awareness=0.1))


def test_a_missed_pass_is_read_from_the_throw_by_awareness_steeply():
    """(2026-12-31, feature/loose-hands: a pass nobody caught is read from its release,
    `thrown_tick`, in `pass_read_ticks`: awareness at PASS_READ_K on top of REACT_K, and
    hands. The least aware man is still reading it long after it has missed.)"""
    from rogue_ball.sim.miss_read import has_read, pass_read_ticks

    state = place(five_out_vs_man(), away_2=Point(30.0, 20.0))
    d = replace(state.player("away-2"), heading=math.pi / 2)  # facing the ball

    def rated(**r):
        return replace(d, profile=replace(d.profile, **r))

    sharp, slow = rated(awareness=0.9), rated(awareness=0.1)
    assert pass_read_ticks(sharp) <= 2 and pass_read_ticks(slow) >= 25
    assert pass_read_ticks(rated(hands=0.9)) < pass_read_ticks(d)
    at = Point(30.0, 25.0)
    ball = BallLoose(at, at, 10, 12, passed_by="home-1", thrown_tick=0)
    loose = replace(state, tick=10, ball=ball)
    assert has_read(loose, sharp) and not has_read(loose, slow)
