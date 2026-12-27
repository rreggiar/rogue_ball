import random
from dataclasses import replace

from rogue_ball.intent import coach_lines, intent
from rogue_ball.sim.commands import CallPlay, Drive, SetAlignment, SetCoverage, SetDefense
from rogue_ball.sim.plays import load_playbook
from rogue_ball.sim.setup import five_out_vs_man, with_sampled_bodies, with_sampled_profiles
from rogue_ball.sim.state import BallHeld, Coverage, Scheme, Team, Trapping
from rogue_ball.sim.step import step


def app_roster():
    rng = random.Random(0)  # the app's default roster seed
    return with_sampled_bodies(with_sampled_profiles(five_out_vs_man(), rng), rng)


def spain_until_the_screen_is_set(coverage=Coverage.DROP, seed=0, roster=None):
    rng = random.Random(seed)
    state = step(roster or app_roster(), [SetAlignment(Team.HOME, "one four high"),
                                SetCoverage(Team.AWAY, coverage)], rng).state
    for _ in range(80):
        state = step(state, [], rng).state
    play = load_playbook()["spain pick and roll"]
    state = step(state, [CallPlay(Team.HOME, play, ("home-5", "home-2"))], rng).state
    for _ in range(200):
        if state.player("home-5").screen_set:
            return state
        state = step(state, [], rng).state
    raise AssertionError("the 5's screen never set")


def test_the_screener_and_his_defender_show_the_screen_and_the_coverage():
    state = spain_until_the_screen_is_set(Coverage.DROP)
    assert intent(state, state.player("home-5")) == "set"
    big = next(d for d in state.team(Team.AWAY) if d.assignment == "home-5")
    assert intent(state, big) == "drop"
    # spec (2026-12-27, triple threat): the 1 holds the opening ball at the top without
    # moving (the play never moves the handler), so he has not dribbled yet
    assert intent(state, state.player("home-1")) in {"ball", "drive", "contained",
                                                     "triple threat"}


def test_hedge_reads_as_hedge():
    state = spain_until_the_screen_is_set(Coverage.HEDGE)
    big = next(d for d in state.team(Team.AWAY) if d.assignment == "home-5")
    assert intent(state, big) == "hedge"


def test_the_helper_says_help_when_the_1_drives_off_spain():
    """The user's pattern: drive off the 5's screen; under drop the help comes.
    Spec (2026-12-16): the app roster's away-1 is an elite on-ball defender (0.95) who
    contains the drive himself, and which seed beats an average one moves with every
    roster or spacing change, so he is made a poor one (0.1, beaten on seeds 0-9): this
    is about the label, not the duel."""
    roster = app_roster()
    roster = replace(roster, players=tuple(
        replace(p, profile=replace(p.profile, on_ball_d=0.1)) if p.id == "away-1" else p
        for p in roster.players))
    state = spain_until_the_screen_is_set(Coverage.DROP, seed=1, roster=roster)
    rng = random.Random(1)
    for t in range(60):
        state = step(state, [Drive("home-1")] if t == 17 else [], rng).state
        if state.helping is not None and state.helping.helper is not None:
            assert intent(state, state.player(state.helping.helper)) == "help"
            assert intent(state, state.player("home-1")) in {"drive", "contained"}
            return
    raise AssertionError("no help came")


def test_a_zone_defender_reads_zone():
    rng = random.Random(0)
    state = step(five_out_vs_man(), [SetDefense(Team.AWAY, Scheme.ZONE_2_3)], rng).state
    for _ in range(40):
        state = step(state, [], rng).state
    words = {intent(state, d) for d in state.team(Team.AWAY)}
    assert "zone" in words and words <= {"zone", "on ball", "contain", "beaten", "caught"}


def test_the_coach_panel_lists_the_calls_on():
    state = five_out_vs_man()
    state = step(state, [SetCoverage(Team.AWAY, Coverage.SWITCH)], random.Random(0)).state
    lines = coach_lines(state, Team.AWAY)
    assert lines[0] == "AWAY coach"
    assert any("man" in line and "switch" in line for line in lines)
    assert "double   -" in lines and "deny     -" in lines
    assert "handlers 1, 2" in lines
    doubling = replace(state, calls=state.calls.set_double(Team.AWAY, 4))
    assert "double   4" in coach_lines(doubling, Team.AWAY)


def test_a_handler_who_has_picked_up_says_so():
    state = replace(app_roster(), ball=BallHeld("home-1", picked_up=True))
    assert intent(state, state.player("home-1")) == "picked up"


def test_a_trap_says_trapped_trap_and_tag():
    from rogue_ball.court import Point
    state = app_roster()
    on = state.player("home-1").position
    near = {"away-1": Point(on.x - 2.0, on.y), "away-5": Point(on.x, on.y + 2.0)}
    state = replace(state, trapping=Trapping("home-1", 0, "away-5", 0, rotator="away-4"),
                    players=tuple(replace(p, position=near[p.id]) if p.id in near else p
                                  for p in state.players))
    assert intent(state, state.player("home-1")) == "trapped"
    assert intent(state, state.player("away-5")) == "trap"
    assert intent(state, state.player("away-4")) == "tag 5"
    doubled = replace(state, trapping=replace(state.trapping, double=True))
    assert intent(doubled, state.player("away-5")) == "double"
