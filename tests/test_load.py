from dataclasses import replace

import pytest

from rogue_ball.court import Point
from rogue_ball.sim.defense import READ_HZ, low_man, tag_spot
from rogue_ball.sim.help import trade
from rogue_ball.sim.load import load_the_roll, scramble, split_spot
from rogue_ball.sim.reaction import reaction_ticks
from rogue_ball.sim.setup import five_out_vs_man
from rogue_ball.sim.state import BallHeld, BallInFlight, Coverage, Help, Team

BALL = Point(30.0, 25.0)  # home attacks the rim at x = 5.25


def _place(state, **spots):
    return replace(state, players=tuple(replace(p, position=spots[p.id.replace("-", "_")])
                                        if p.id.replace("-", "_") in spots else p
                                        for p in state.players))


def screen_for_the_ball(coverage=Coverage.HEDGE):
    """Home's 5 sets a screen beside the 1 at the top; away-5 guards the 5."""
    state = five_out_vs_man()
    state = replace(state, calls=state.calls.set_coverage(Team.AWAY, coverage))
    state = _place(state, home_1=BALL, away_1=Point(27.0, 25.0), home_5=Point(30.0, 29.0),
                   away_5=Point(27.0, 31.0))
    return replace(state, players=tuple(
        replace(p, screen_for="home-1", screen_set=True) if p.id == "home-5" else p
        for p in state.players))


def test_help_comes_from_two_passes_away_even_if_the_wing_sags_deeper():
    state = _place(two_weak(), away_3=Point(8.0, 20.0))  # the wing's man sags into the lane
    state, _ = load_the_roll(state)
    assert state.loading.low == "away-4" and state.loading.splitter == "away-3"


def test_a_lone_weak_side_defender_loads_with_no_splitter():
    state, _ = load_the_roll(screen_for_the_ball())
    assert state.loading.low == "away-3" and state.loading.splitter is None


def test_the_low_man_comes_from_the_weak_side():
    """The ball on one side of the floor: the low man guards the man two passes away, on
    the other side, not the strong side's, one pass from the ball."""
    state = screen_for_the_ball()
    assert low_man(state, state.player("home-5")).id == "away-3"  # the screen goes y > 25
    state = _place(state, home_1=Point(30.0, 19.0))  # the ball on the y < 25 side
    assert low_man(state, state.player("home-5")).id == "away-4"


def two_weak(coverage=Coverage.HEDGE):
    """The 4 in the weak corner too: two men on the weak side, the 3 on the wing."""
    return _place(screen_for_the_ball(coverage), home_4=Point(5.25, 2.0),
                  away_4=Point(9.0, 10.0))


@pytest.mark.parametrize("coverage", [Coverage.HEDGE, Coverage.BLITZ])
def test_the_low_man_loads_into_the_roll_lane_and_the_splitter_sinks(coverage):
    state, events = load_the_roll(two_weak(coverage))
    assert [e.kind for e in events] == ["Loaded"]
    loading = state.loading
    # the corner's defender, two passes away, loads; the wing's splits
    assert loading.low == "away-4" and loading.splitter == "away-3"
    assert loading.screener == "home-5"
    low, split = state.player("away-4"), state.player("away-3")
    assert low.target == tag_spot(state, low, state.player("home-5"))
    assert split.target == split_spot(state, split, low.assignment)


def test_he_does_not_load_before_he_reads_the_screen():
    state = screen_for_the_ball()
    state = replace(state, players=tuple(
        replace(p, position=Point(30.0, 45.0), screen_set=False) if p.id == "home-5" else p
        for p in state.players))
    state, events = load_the_roll(state)
    assert state.loading is None and not events


@pytest.mark.parametrize("coverage", [Coverage.DROP, Coverage.SWITCH])
def test_other_coverages_do_not_load(coverage):
    state, events = load_the_roll(screen_for_the_ball(coverage))
    assert state.loading is None and not events


def test_no_load_in_transition():
    state, _ = load_the_roll(replace(screen_for_the_ball(), transition=True))
    assert state.loading is None


def test_the_hedge_load_ends_once_the_big_has_the_roll_back():
    state, _ = load_the_roll(screen_for_the_ball())
    rolling = replace(state, players=tuple(
        replace(p, rolling=True, position=Point(20.0, 27.0)) if p.id == "home-5" else p
        for p in state.players))
    held, _ = load_the_roll(rolling)
    assert held.loading is not None  # the big is still out on the ball
    big, roller = rolling.player("away-5"), rolling.player("home-5")
    back = _place(rolling, away_5=tag_spot(rolling, big, roller))
    ended, _ = load_the_roll(back)
    assert ended.loading is None


def test_the_pass_out_scrambles_the_big_the_low_man_and_the_splitter():
    """On the pass each takes whichever of the three men costs them least between them;
    nobody else changes man."""
    state, _ = load_the_roll(two_weak())
    before = {p.id: p.assignment for p in state.team(Team.AWAY)}
    passed = replace(state, ball=BallInFlight("home-1", "home-3", BALL, Point(5.0, 48.0),
                                              state.tick, state.tick + 10))
    after, events = load_the_roll(passed)
    assert after.loading is None
    three = {"away-5", state.loading.low, state.loading.splitter}
    now = {p.id: p.assignment for p in after.team(Team.AWAY)}
    assert {now[i] for i in three} == {before[i] for i in three}
    assert all(now[i] == before[i] for i in before if i not in three)
    assert {e.defender for e in events} <= three


def test_scramble_keeps_the_cheapest_matchups():
    state = screen_for_the_ball()
    # away-2 stands on home-3 and away-3 on home-2: they swap men
    a2, a3 = state.player("away-2"), state.player("away-3")
    m2, m3 = state.player(a2.assignment), state.player(a3.assignment)
    state = _place(state, away_2=m3.position, away_3=m2.position)
    state, events = scramble(state, ["away-2", "away-3"])
    assert state.player("away-2").assignment == m3.id
    assert state.player("away-3").assignment == m2.id
    assert len(events) == 2


def test_the_nearest_man_takes_the_catch_whatever_his_size():
    """The X-out is a race: a small splitter beside the skip's catch takes it from a big
    low man far away."""
    state = screen_for_the_ball()
    a2, a3 = state.player("away-2"), state.player("away-3")
    m2, m3 = state.player(a2.assignment), state.player(a3.assignment)
    state = _place(state, away_2=Point(m3.position.x + 3, m3.position.y),
                   away_3=Point(m3.position.x + 20, m3.position.y))
    tall = replace(a3.body, height_in=a2.body.height_in + 10)
    state = replace(state, players=tuple(replace(p, body=tall) if p.id == "away-3" else p
                                         for p in state.players))
    state, _ = scramble(state, ["away-2", "away-3"])
    assert state.player("away-2").assignment == m3.id
    assert state.player("away-3").assignment == m2.id


def test_the_catch_goes_to_the_man_nearest_it_first():
    """Least total run would send the near man to the far man and leave the catch to a
    man twice as far; the catch comes first."""
    state = screen_for_the_ball()
    m2, m3 = state.player("away-2").assignment, state.player("away-3").assignment
    state = replace(state, players=tuple(
        replace(p, max_speed=18.0) if p.id in ("away-2", "away-3") else p
        for p in state.players))
    spots = {m3: Point(20, 40), m2: Point(20, 26),
             "away-2": Point(20, 36),  # 4 ft from m3, 10 from m2
             "away-3": Point(20, 48)}  # 8 ft from m3, 22 from m2
    state = replace(state, players=tuple(replace(p, position=spots.get(p.id, p.position))
                                         for p in state.players))
    by_sum, _ = scramble(state, ["away-2", "away-3"])
    assert by_sum.player("away-3").assignment == m3  # 18 ft of run against 26
    by_catch, _ = scramble(state, ["away-2", "away-3"], catch=m3)
    assert by_catch.player("away-2").assignment == m3
    assert by_catch.player("away-3").assignment == m2


def test_the_load_ends_when_another_man_has_the_ball():
    state, _ = load_the_roll(screen_for_the_ball())
    state, _ = load_the_roll(replace(state, ball=BallHeld("home-2")))
    assert state.loading is None


def loose_roll(coverage=Coverage.DROP, beaten=True):
    """Drop: the 5 rolls at the rim from the top. Beaten, his big trails him; else the big
    is goal side, in his path."""
    state = two_weak(coverage)
    big = Point(17.0, 28.0) if beaten else Point(9.0, 26.5)
    state = _place(state, home_5=Point(13.0, 27.0), away_5=big)
    return replace(state, players=tuple(
        replace(p, screen_for=None, screen_set=False, rolling=True,
                velocity=Point(-15.0, -1.0)) if p.id == "home-5" else p
        for p in state.players))


def _tick(state, n=1):
    events = []
    for _ in range(n):
        state, more = load_the_roll(replace(state, tick=state.tick + 1))
        events += more
    return state, events


def test_a_roller_past_his_big_is_tagged_from_the_weak_side_in_any_coverage():
    state, events = load_the_roll(loose_roll())
    assert [e.kind for e in events] == ["Tagged"]
    assert state.loading.tag and state.loading.screener == "home-5"
    assert state.loading.low == "away-4" and state.loading.splitter == "away-3"


def test_no_tag_while_his_big_is_goal_side():
    state, events = load_the_roll(loose_roll(beaten=False))
    assert state.loading is None and events == []


def test_the_tag_waits_for_the_low_mans_reaction():
    state, _ = load_the_roll(loose_roll())
    low = state.player(state.loading.low)
    spot = tag_spot(state, low, state.player("home-5"))
    assert low.target != spot  # not yet seen
    wait = reaction_ticks(low, READ_HZ)
    later, _ = _tick(state, wait)
    assert later.player(low.id).target == tag_spot(later, later.player(low.id),
                                                   later.player("home-5"))


def test_staying_home_calls_off_the_tag():
    state = loose_roll()
    state = replace(state, calls=state.calls.set_help(Team.AWAY, Help.STAY_HOME))
    assert load_the_roll(state)[0].loading is None


def test_the_tag_ends_once_the_low_man_reads_his_big_back_goal_side():
    """Spec 2026-12-26: not on the step the big gets back, but the low man's reaction
    time after (it ended and began again within 7 ticks in jumpy.jsonl)."""
    state, _ = load_the_roll(loose_roll())
    back = _place(state, away_5=Point(9.0, 26.5))
    wait = reaction_ticks(state.player(state.loading.low), READ_HZ)
    assert _tick(back, wait)[0].loading is not None  # read back on the first step
    assert _tick(back, wait + 1)[0].loading is None


def test_a_big_level_with_the_runner_for_a_step_does_not_call_off_the_tag():
    state, _ = load_the_roll(loose_roll())
    level = _place(state, away_5=Point(9.0, 26.5))
    loose_again = _place(_tick(level, 3)[0], away_5=Point(17.0, 28.0))
    held, events = _tick(loose_again, 10)
    assert held.loading is not None and held.loading.settled_since is None
    assert "Tagged" not in [e.kind for e in events]


def test_a_back_cutter_with_a_trailing_defender_is_tagged():
    state = _place(five_out_vs_man(), home_2=Point(10.0, 33.0), away_2=Point(16.0, 38.0))
    state = replace(state, players=tuple(replace(p, velocity=Point(-12.0, -6.0))
                                         if p.id == "home-2" else p for p in state.players))
    state, events = load_the_roll(state)
    assert [e.kind for e in events] == ["Tagged"] and state.loading.screener == "home-2"


def test_the_traps_trade_on_the_pass_is_the_race_too():
    """The trapping big and his rotator, a guard by the roller, on the pocket pass to the
    roller: the guard keeps him, though the big would rather (the mismatch)."""
    state = _place(screen_for_the_ball(Coverage.BLITZ), home_5=Point(10.0, 27.0),
                   away_2=Point(11.0, 27.0), away_5=Point(28.0, 27.0))
    state = replace(state, players=tuple(
        replace(p, assignment="home-5") if p.id == "away-2"
        else replace(p, assignment="home-2") if p.id == "away-5" else p for p in state.players))
    assert trade(state, "away-5", "away-2")[0].player("away-2").assignment == "home-2"
    flight = replace(state, ball=BallInFlight("home-1", "home-5", BALL, Point(10.0, 27.0), 0, 10))
    assert trade(flight, "away-5", "away-2")[0].player("away-2").assignment == "home-5"


def test_a_load_that_ends_races_the_two_back_to_the_men_they_left():
    """The tag ends with the low man and the splitter crossed: each takes the nearer."""
    state, _ = load_the_roll(loose_roll())
    low, split = state.loading.low, state.loading.splitter
    his, theirs = state.player(low).assignment, state.player(split).assignment
    crossed = _place(state, away_5=Point(9.0, 26.5),
                     **{low.replace("-", "_"): state.player(theirs).position,
                        split.replace("-", "_"): state.player(his).position})
    after, events = _tick(crossed, reaction_ticks(state.player(low), READ_HZ) + 1)
    assert after.loading is None and [e.kind for e in events] == ["Rotated", "Rotated"]
    assert after.player(low).assignment == theirs and after.player(split).assignment == his


def test_an_aware_defender_wins_a_close_race_to_the_catch():
    """Two defenders a step apart from the catch: the nearer takes him, unless he is slow
    to read the pass and the other quick."""
    state = _place(five_out_vs_man(), home_3=Point(20.0, 40.0), home_2=Point(20.0, 10.0),
                   away_3=Point(20.0, 34.0), away_2=Point(20.0, 32.0))

    def aware(level):
        return replace(state, players=tuple(
            replace(p, profile=replace(p.profile, awareness=level[p.id]))
            if p.id in level else p for p in state.players))

    even = scramble(aware({}), ["away-2", "away-3"], "home-3")[0]
    assert even.player("away-3").assignment == "home-3"
    flipped = scramble(aware({"away-3": 0.1, "away-2": 0.9}), ["away-2", "away-3"], "home-3")[0]
    assert flipped.player("away-2").assignment == "home-3"


def test_the_race_for_the_receiver_is_run_to_where_he_will_catch_it():
    """A cutter running to the rim: the defender at the rim takes him, not the one who
    stood nearest him at the throw (computer game, 2026-12-26: the switch at the rim peeled
    off to the top and the cutter laid it in)."""
    state = _place(five_out_vs_man(), home_3=Point(14.0, 32.0), away_3=Point(13.0, 33.0),
                   home_2=Point(20.0, 10.0), away_2=Point(7.5, 26.0))
    state = replace(state, players=tuple(
        replace(p, target=Point(7.0, 26.0), velocity=Point(-14.0, -12.0)) if p.id == "home-3"
        else p for p in state.players))
    state = replace(state, ball=BallInFlight("home-1", "home-3", BALL, Point(14.0, 32.0),
                                             state.tick, state.tick + 10))
    after, _ = scramble(state, ["away-2", "away-3"], "home-3")
    assert after.player("away-2").assignment == "home-3"
    assert after.player("away-3").assignment == "home-2"


def test_the_race_for_a_receiver_standing_still_is_run_to_where_he_stands():
    state = _place(five_out_vs_man(), home_3=Point(14.0, 32.0), away_3=Point(13.0, 33.0),
                   home_2=Point(20.0, 10.0), away_2=Point(7.5, 26.0))
    state = replace(state, players=tuple(
        replace(p, target=Point(7.0, 26.0), velocity=Point(0.0, 0.0)) if p.id == "home-3"
        else p for p in state.players))
    state = replace(state, ball=BallInFlight("home-1", "home-3", BALL, Point(14.0, 32.0),
                                             state.tick, state.tick + 10))
    after, _ = scramble(state, ["away-2", "away-3"], "home-3")
    assert after.player("away-3").assignment == "home-3"


def test_the_role_holder_tags_the_roll():
    """User, 2027-01-01: the tagger is the low man, the defender holding that role
    (`low_since`, sim/lowman.py), not the one two passes away by the old pick."""
    state = loose_roll()
    held = replace(state, players=tuple(replace(p, low_since=0) if p.id == "away-3" else p
                                        for p in state.players))
    assert load_the_roll(state)[0].loading.low == "away-4"  # nobody holds it: two passes away
    assert load_the_roll(held)[0].loading.low == "away-3"


def _low_held(state, low="away-4", **ratings):
    """`low` holds the low man's role; home-4 with `ratings`."""
    return replace(state, players=tuple(
        replace(p, low_since=0) if p.id == low
        else replace(p, profile=replace(p.profile, **ratings)) if p.id == "home-4"
        else p for p in state.players))


def test_no_tag_on_a_roller_the_ball_cannot_reach():
    """User, 2027-01-01: loose is also a passing lane from the handler; a defender in it
    contains the roll, so the low man stays home."""
    state = _place(loose_roll(), away_2=Point(21.0, 26.0))  # in the lane from the ball
    assert load_the_roll(state)[0].loading is None


def test_a_great_shooter_lifting_toward_the_ball_pulls_the_low_man_off_the_tag():
    """User, 2027-01-01: the tag weighs his own man's open shot (his threat read, and how
    fast the ball gets there) against the roll: off a great shooter in the far corner he
    still tags; with him lifted to the wing, one pass from the ball, he stays home."""
    corner = _low_held(loose_roll(), three=0.95)
    assert load_the_roll(corner)[0].loading.low == "away-4"
    wing = _place(corner, home_4=Point(28.0, 15.0))
    assert load_the_roll(wing)[0].loading is None


def test_the_low_man_holds_the_tag_until_the_throw():
    """User, 2027-01-01: he leaves the tag of a roll still loose only on the flight of the
    ball; then the race (`scramble`) takes him back out or keeps him on the roller."""
    state, _ = load_the_roll(_low_held(loose_roll()))
    held, _ = _tick(state, 20)
    assert held.loading is not None and held.loading.low == "away-4"
    thrown = replace(held, ball=BallInFlight("home-1", "home-4", BALL, Point(5.0, 48.0),
                                             held.tick, held.tick + 12))
    after, _ = load_the_roll(thrown)
    assert after.loading is None
    assert "home-4" in {after.player(i).assignment for i in ("away-4", "away-3")}


def _discipline(state, d, rating):
    return replace(state, players=tuple(replace(p, profile=replace(p.profile, discipline=rating))
                                        if p.id == d else p for p in state.players))


def test_an_undisciplined_low_man_leaves_a_loose_roll_before_the_throw():
    """User, 2027-01-01: discipline sets how often he leaves the tag early (the gambler
    presses his own man, `defense.defender_pressure`); it gives up the roll by the
    existing passing, no lob rule. His shooter lifts to the wing with the roll still loose:
    the gambler's tag ends (the race back may hand the shooter to the splitter and the
    roll to him again, a new tag)."""
    for rating, stays in ((0.8, True), (0.2, False)):
        state, _ = load_the_roll(_discipline(_low_held(loose_roll(), three=0.9), "away-4", rating))
        assert state.loading.low == "away-4"
        lifted = _place(state, home_4=Point(28.0, 15.0))
        wait = reaction_ticks(state.player("away-4"), READ_HZ)
        later = _tick(lifted, wait + 1)[0].loading
        assert (later is not None and later.since == state.loading.since) is stays


def test_the_x_out_is_won_by_whoever_gets_to_the_skip_first():
    """User, 2027-01-01: on a skip to the low man's man, whoever of him and the nail
    defender arrives first closes out (the race, `scramble`), the other takes the man left;
    no momentum rule. A pass to anyone else leaves the nail man on his own."""
    state, _ = load_the_roll(_low_held(loose_roll()))
    state = replace(state, loading=replace(state.loading, nail="away-2"))
    four = ("away-5", "away-4", "away-3", "away-2")
    before = {state.player(i).assignment for i in four}

    def thrown(to, spot, nail_at):
        placed = _place(state, away_2=nail_at)
        flight = BallInFlight("home-1", to, BALL, spot, state.tick, state.tick + 15)
        return load_the_roll(replace(placed, ball=flight))[0]

    near = thrown("home-4", Point(5.25, 2.0), Point(7.0, 5.0))
    assert near.player("away-2").assignment == "home-4"
    assert {near.player(i).assignment for i in four} == before
    far = thrown("home-4", Point(5.25, 2.0), Point(19.0, 40.0))
    assert far.player("away-2").assignment == "home-2"
    other = thrown("home-3", state.player("home-3").position, Point(7.0, 5.0))
    assert other.player("away-2").assignment == "home-2"
