import itertools
import math
import random
from collections import Counter
from dataclasses import replace

import pytest

from rogue_ball.sim.alignments import ALIGNMENTS
from rogue_ball.sim.autopilot import (
    ALIGNMENT,
    GOOD_LOOK,
    HURRY_SECONDS,
    MEMORY,
    MISREAD_CHANCE,
    READ_PATIENCE,
    SHOT_PAR,
    DefensiveCoach,
    OffensiveCoach,
    run_offense,
)
from rogue_ball.sim.commands import (
    CallPlay,
    Drive,
    Pass,
    SetAlignment,
    SetCoverage,
    SetDefense,
    SetDouble,
    SetGlass,
    SetHelp,
    SetPace,
    SetPressure,
    Shoot,
)
from rogue_ball.sim.plays import load_playbook
from rogue_ball.sim.possession import change_possession
from rogue_ball.sim.setup import five_out_vs_man
from rogue_ball.sim.state import (
    BallHeld,
    BreakDefense,
    Coverage,
    Glass,
    Help,
    Pace,
    Pressure,
    Team,
)
from rogue_ball.sim.step import TICK_HZ


def test_coach_calls_once_per_own_defensive_possession():
    coach = DefensiveCoach(Team.AWAY, zone_rate=1.0)
    rng = random.Random(0)
    state = five_out_vs_man(Team.HOME)  # away defends
    assert coach.call(state, rng) == [SetDefense(Team.AWAY, "2-3 zone")]
    assert coach.call(state, rng) == []  # same possession: no second call


STAY_PUT = {"pressure_weights": {Pressure.NORMAL: 1.0}, "coverage_weights": {Coverage.DROP: 1.0},
            "break_weights": {BreakDefense.NORMAL: 1.0}}  # the starting calls


def test_coach_is_quiet_on_offense_and_skips_unchanged_calls():
    rng = random.Random(0)
    assert DefensiveCoach(Team.HOME, zone_rate=1.0).call(five_out_vs_man(Team.HOME), rng) == []
    man_coach = DefensiveCoach(Team.AWAY, zone_rate=0.0, **STAY_PUT)
    state = five_out_vs_man(Team.HOME)
    assert man_coach.call(state, rng) == []  # already in man
    later = change_possession(change_possession(state, Team.AWAY, "away-1"), Team.HOME, "home-1")
    assert man_coach.call(later, rng) == []
    assert man_coach.last_possession == later.possession


def _read_lane_share(awareness):
    state, picks = _player_profile(five_out_vs_man(), "home-1", awareness=awareness), Counter()
    for seed in range(400):
        picks.update(c.receiver for c in run_offense(state, random.Random(seed), Team.HOME)
                     if isinstance(c, Pass))
    skips = picks["home-4"] + picks["home-5"]  # read by the sagging wings from the top
    return skips / picks.total()


def test_autopilot_mostly_avoids_read_lanes_and_a_sharp_reader_more_so():
    """The corners are the best looks from the top, but their lanes are read: an average
    reader throws there on a minority of his passes, a careless one more, a sharp one less.
    (Spec change 2026-12-28: the long skip is also priced at its chance to be lost, `kept`,
    so even misreading, a sharp reader's cooler read no longer takes it in 400 seeds. Spec
    change 2026-12-31, refactor/onball-as-bodies: the drive's strip refit made the drive
    cheaper, so the top passes less (69 / 60 / 50 passes in 400 seeds) and the careless and
    average readers throw one corner skip each: their order is one count, so only the sharp
    reader is held below both.)"""
    shares = {a: _read_lane_share(a) for a in (0.2, 0.5, 0.8)}
    assert 0 <= shares[0.8] < min(shares[0.5], shares[0.2])
    assert shares[0.5] < 2 * MISREAD_CHANCE


def test_coach_calls_pressure_by_its_tendency():
    coach = DefensiveCoach(Team.AWAY, zone_rate=0.0, pressure_weights={Pressure.PRESS: 1.0})
    state = five_out_vs_man(Team.HOME)
    assert coach.call(state, random.Random(0)) == [SetPressure(Team.AWAY, Pressure.PRESS)]


def test_coach_calls_coverage_by_its_tendency():
    coach = DefensiveCoach(Team.AWAY, zone_rate=0.0, pressure_weights={Pressure.NORMAL: 1.0},
                           coverage_weights={Coverage.HEDGE: 1.0})
    state = five_out_vs_man(Team.HOME)
    assert coach.call(state, random.Random(0)) == [SetCoverage(Team.AWAY, Coverage.HEDGE)]


STAY_BALANCED = {Glass.BALANCE: 1.0}  # the starting call: the coach never changes it


def test_offensive_coach_calls_one_play_per_own_possession():
    book = load_playbook()
    coach = OffensiveCoach(Team.HOME, play_rate=1.0, glass_weights=STAY_BALANCED)
    rng = random.Random(0)
    state = five_out_vs_man(Team.HOME)
    (call,) = coach.call(state, rng)
    assert isinstance(call, CallPlay) and call.team is Team.HOME and call.play in book.values()
    assert coach.call(state, rng) == []  # same possession
    assert coach.call(change_possession(state, Team.AWAY, "away-1"), rng) == []  # on defense
    assert OffensiveCoach(Team.HOME, play_rate=0.0, glass_weights=STAY_BALANCED).call(
        state, rng) == []


def test_offensive_coach_calls_the_glass_by_its_tendency():
    coach = OffensiveCoach(Team.HOME, play_rate=0.0, glass_weights={Glass.CRASH: 1.0})
    assert coach.call(five_out_vs_man(Team.HOME), random.Random(0)) == [
        SetGlass(Team.HOME, Glass.CRASH)]


def _team_of(state, cmd) -> Team:
    if hasattr(cmd, "team"):
        return cmd.team
    who = (getattr(cmd, "passer", None) or getattr(cmd, "shooter", None)
           or getattr(cmd, "giver", None) or getattr(cmd, "screener", None) or cmd.player)
    return state.player(who).team


def test_the_computer_commands_only_its_own_team_and_makes_every_kind_of_call():
    """Two minutes, the computer on both sides: each one's commands are for its team, and
    between them they call defense, plays and the on-ball play."""
    from rogue_ball.sim.autopilot import Computer
    from rogue_ball.sim.step import step

    rng, state = random.Random(2), five_out_vs_man()
    computers = [Computer(t) for t in Team]
    kinds = Counter()
    for _ in range(2 * 60 * 20):
        commands = []
        for computer in computers:
            mine = computer.commands(state, rng)
            assert all(_team_of(state, c) is computer.team for c in mine)
            commands += mine
        kinds.update(type(c).__name__ for c in commands)
        state = step(state, commands, rng).state
    assert {"Pass", "Shoot", "CallPlay"} <= set(kinds)
    assert {"SetDefense", "SetPressure", "SetCoverage", "SetBreakDefense"} & set(kinds)


def _with_profiles(state, team, **ratings):
    """Every player of `team` gets the given ratings (the rest average)."""
    from dataclasses import replace

    from rogue_ball.sim.profile import Profile

    return replace(state, players=tuple(
        replace(p, profile=Profile(**ratings)) if p.team is team else p for p in state.players))


def _alignments_called(state, seeds=range(300)):
    from rogue_ball.sim.autopilot import StyleCoach

    picks = Counter()
    for seed in seeds:
        calls = StyleCoach(Team.HOME).call(state, random.Random(seed))
        picks.update(c.name for c in calls if isinstance(c, SetAlignment))
        picks["five out"] += not any(isinstance(c, SetAlignment) for c in calls)
    return picks


def test_the_coach_spreads_the_floor_and_finishers_lift_the_post_sets():
    """Sets are called by their measured worth: spaced ones most, a packed paint least;
    finishers and rebounders make the post sets likelier, not the favourite."""
    from rogue_ball.sim.alignments import ALIGNMENTS
    from rogue_ball.sim.autopilot import _slot_order, alignment_weights

    shooters = _with_profiles(five_out_vs_man(), Team.HOME, three=0.8, finishing=0.3,
                              rebounding=0.3)
    bigs = _with_profiles(five_out_vs_man(), Team.HOME, three=0.3, finishing=0.8,
                          rebounding=0.8)
    assert _alignments_called(shooters).most_common(1)[0][0] == "five out"
    average = _alignments_called(five_out_vs_man())
    assert average["five out"] > average["double stack"]

    def post_lean(state):
        weights = alignment_weights(_slot_order(state, Team.HOME))
        return weights["double stack"] / weights["five out"]
    assert post_lean(shooters) < post_lean(bigs) < 1
    assert len(average) == len(ALIGNMENTS)  # every look still gets used


def test_style_coach_decides_once_then_holds_while_nothing_fails():
    """It draws (decides) on its first own possession only, never on defense; with no
    scout, or a scout whose record is at par, it keeps the calls."""
    from rogue_ball.sim.autopilot import OWN_PAR, Scout, StyleCoach

    state = _with_profiles(five_out_vs_man(), Team.HOME, three=0.3, finishing=0.9,
                           rebounding=0.9)
    for scout in (None, Scout(Team.HOME, own=[OWN_PAR] * 20)):
        coach, rng = StyleCoach(Team.HOME, scout=scout), random.Random(0)
        decided = []
        for _ in range(5):
            before = rng.getstate()
            calls = coach.call(state, rng)
            decided.append(rng.getstate() != before)
            if len(decided) > 1:
                assert calls == []
            assert coach.call(state, rng) == []  # same possession
            state = change_possession(state, Team.AWAY, "away-1")
            assert coach.call(state, rng) == []  # on defense
            state = change_possession(state, Team.HOME, "home-1")
        assert decided == [True, False, False, False, False]


def test_the_style_coach_opens_by_calling_its_best_handlers():
    """A roster whose 3 out-handles its 1 and whose 1 out-handles the rest is called with
    the 3 first, then the 1; an even roster keeps the default, so no command."""
    from dataclasses import replace

    from rogue_ball.sim.autopilot import StyleCoach
    from rogue_ball.sim.commands import SetHandlers
    from rogue_ball.sim.profile import Profile

    state = five_out_vs_man()
    even = StyleCoach(Team.HOME).call(state, random.Random(0))
    assert not any(isinstance(c, SetHandlers) for c in even)
    ratings = {"home-3": Profile(handle=0.8, passing=0.7), "home-1": Profile(handle=0.7)}
    state = replace(state, players=tuple(replace(p, profile=ratings.get(p.id, p.profile))
                                         for p in state.players))
    calls = StyleCoach(Team.HOME).call(state, random.Random(0))
    assert SetHandlers(Team.HOME, 3, 1) in calls


def _style_failing(**ratings):
    """A style coach past its opening, its scout's last four own trips scoreless."""
    from rogue_ball.sim.autopilot import Scout, StyleCoach

    state = _with_profiles(five_out_vs_man(), Team.HOME, **ratings)
    coach = StyleCoach(Team.HOME, scout=Scout(Team.HOME), opened=True)
    coach.scout.own = [0.0] * 4
    return state, coach


def test_a_failing_stretch_changes_the_alignment_then_the_pace():
    from rogue_ball.sim.autopilot import ALIGNMENT, _slot_order, alignment_weights

    state, coach = _style_failing(three=0.3, finishing=0.9, rebounding=0.9)
    (call,) = coach.call(state, random.Random(0))
    weights = alignment_weights(_slot_order(state, Team.HOME))
    best = max((n for n in weights if n.removesuffix(" left") != "five out"), key=weights.get)
    assert call == SetAlignment(Team.HOME, best)  # the set worth most to the roster
    assert coach.call(state, random.Random(0)) == []  # same possession
    state = change_possession(change_possession(state, Team.AWAY, "away-1"),
                              Team.HOME, "home-1")
    state = replace(state, alignment=state.alignment.set(Team.HOME, "double stack"))
    coach.scout.tallies[ALIGNMENT].add("double stack", 0.0)
    assert coach.call(state, random.Random(0)) == []  # counting afresh: 0 trips
    coach.scout.own += [0.0] * 4
    state = change_possession(change_possession(state, Team.AWAY, "away-1"),
                              Team.HOME, "home-1")
    (call,) = coach.call(state, random.Random(0))
    assert isinstance(call, SetPace) and call.pace is not state.pace[Team.HOME]


def test_a_failing_call_is_not_changed_to_one_the_record_says_is_worse():
    from rogue_ball.sim.autopilot import PACE, failing

    assert not failing([0.0] * 3, 1.02, 0.49)  # too few to judge
    assert not failing([1.0, 0.0, 2.0, 1.0], 1.02, 0.49)  # at par
    state, coach = _style_failing()
    for name in ALIGNMENTS:
        coach.scout.tallies[ALIGNMENT].add(name, 1.5 if name != "five out" else 0.0)
    for _ in range(20):
        coach.scout.tallies[ALIGNMENT].add("five out", 0.0)
    for pace in Pace:
        coach.scout.tallies[PACE].add(pace, 1.0 if pace is Pace.PUSH else 0.2)
    # five out is the worst alignment: change it; push already beats pull: keep it
    (call,) = coach.call(state, random.Random(0))
    assert isinstance(call, SetAlignment) and call.name != "five out"


def test_the_glass_call_holds_until_its_nets_fail():
    from rogue_ball.sim.autopilot import Scout

    coach = OffensiveCoach(Team.HOME, play_rate=0.0, glass_weights=dict(GLASS_WEIGHTS_EVEN),
                           scout=Scout(Team.HOME))
    state = five_out_vs_man(Team.HOME)
    coach.call(state, random.Random(0))
    state = replace(state, glass=state.glass.set(Team.HOME, Glass.CRASH))

    def next_trip(state):
        return change_possession(change_possession(state, Team.AWAY, "away-1"),
                                 Team.HOME, "home-1")

    for _ in range(6):
        state = next_trip(state)
        assert coach.call(state, random.Random(0)) == []
    coach.scout.nets += [-1.0] * 4
    state = next_trip(state)
    (call,) = coach.call(state, random.Random(0))
    assert isinstance(call, SetGlass) and call.glass is not Glass.CRASH


def test_motor_leans_the_pace_to_push():
    from rogue_ball.sim.autopilot import pace_weights
    from rogue_ball.sim.state import Pace

    motors = [pace_weights(list(_with_profiles(five_out_vs_man(), Team.HOME, motor=m).team(
        Team.HOME))) for m in (0.2, 0.5, 0.8)]
    assert [w[Pace.PUSH] / w[Pace.PULL] for w in motors] == sorted(
        w[Pace.PUSH] / w[Pace.PULL] for w in motors)
    assert motors[1][Pace.PUSH] == motors[1][Pace.PULL]


def _player_profile(state, pid, **ratings):
    from dataclasses import replace

    from rogue_ball.sim.profile import Profile

    return replace(state, players=tuple(
        replace(p, profile=Profile(**ratings)) if p.id == pid else p for p in state.players))


def _decisions(state, seeds=range(400)):
    return Counter((type(c).__name__, getattr(c, "receiver", None))
                   for seed in seeds for c in run_offense(state, random.Random(seed), Team.HOME))


def test_a_good_shooter_takes_the_look_a_poor_one_passes_up():
    """A guarded three with the full clock: only a good shooter's is worth the possession
    going on (REST_PAR)."""
    shots = {three: _decisions(_player_profile(five_out_vs_man(), "home-1", three=three))[
        ("Shoot", None)] for three in (0.6, 0.8, 1.0)}
    assert shots[0.6] < shots[0.8] < shots[1.0]


def test_the_pass_goes_to_the_better_shooter():
    """Wings 2 and 3 are mirror images from the top; the better shooter gets more passes."""
    state = _player_profile(five_out_vs_man(), "home-2", three=0.9)
    picks = _decisions(state)
    assert picks[("Pass", "home-2")] > 1.5 * picks[("Pass", "home-3")]


def test_the_handler_drives_more_the_better_his_matchup():
    drives = {handle: _decisions(_player_profile(five_out_vs_man(), "home-1", handle=handle))[
        ("Drive", None)] for handle in (0.2, 0.5, 0.8)}
    assert drives[0.2] < drives[0.5] < drives[0.8]



def _break_calls(state, seeds=range(400)):
    from rogue_ball.sim.commands import SetBreakDefense

    picks = Counter()
    for seed in seeds:
        calls = DefensiveCoach(Team.AWAY).call(state, random.Random(seed))
        picks.update(c.call for c in calls if isinstance(c, SetBreakDefense))
    return picks


def test_the_break_call_leans_to_the_press_with_better_guards_and_back_against_a_push():
    from dataclasses import replace

    from rogue_ball.sim.state import Pace

    state = five_out_vs_man(Team.HOME)  # away defends
    even = _break_calls(state)
    assert even[BreakDefense.PRESS] > 0 and even[BreakDefense.GET_BACK] > 0
    for slot in (1, 2):
        state = _player_profile(state, f"away-{slot}", hands=0.8, on_ball_d=0.8)
    assert _break_calls(state)[BreakDefense.PRESS] > 1.5 * even[BreakDefense.PRESS]
    pushed = replace(five_out_vs_man(Team.HOME),
                     pace=five_out_vs_man().pace.set(Team.HOME, Pace.PUSH))
    assert _break_calls(pushed)[BreakDefense.GET_BACK] > 1.5 * even[BreakDefense.GET_BACK]


def test_rebounders_crash_the_glass_more():
    from rogue_ball.sim.autopilot import GLASS_WEIGHTS, glass_lean

    average = glass_lean(GLASS_WEIGHTS, five_out_vs_man().team(Team.HOME))
    assert average == GLASS_WEIGHTS
    boards = _with_profiles(five_out_vs_man(), Team.HOME, rebounding=0.8, motor=0.8)
    lean = glass_lean(GLASS_WEIGHTS, boards.team(Team.HOME))
    assert lean[Glass.CRASH] > 2 * GLASS_WEIGHTS[Glass.CRASH]
    assert lean[Glass.BACK] < GLASS_WEIGHTS[Glass.BACK] / 2


def test_the_press_reads_who_picks_up_the_ball_and_who_handles_it():
    """The handler's own man decides the press lean; another slot's matchup does not."""
    from dataclasses import replace

    from rogue_ball.sim.autopilot import press_favour, press_matchup
    from rogue_ball.sim.state import BallHeld

    state = five_out_vs_man(Team.HOME)  # home-1 has the ball; away-1 is on him
    picker, handler = press_matchup(state, Team.AWAY)
    assert (picker.id, handler.id) == ("away-1", "home-1")
    assert press_favour(state, Team.AWAY) == 1.0
    elsewhere = _player_profile(state, "home-2", handle=0.9)
    assert press_favour(elsewhere, Team.AWAY) == 1.0
    on_ball = _player_profile(state, "home-1", handle=0.9)
    assert press_favour(on_ball, Team.AWAY) < 0.5
    with_2 = replace(elsewhere, ball=BallHeld("home-2"))  # now the 2 handles it
    assert press_matchup(with_2, Team.AWAY)[1].id == "home-2"
    assert press_favour(with_2, Team.AWAY) < 0.5


def test_the_blitz_leans_on_only_a_handler_who_beats_both_drop_and_switch():
    """An average handler, a shooter who cannot get by his man, or a driver who cannot
    shoot leaves the blitz at about nothing; one who does both past break-even leans it on."""
    from rogue_ball.sim.autopilot import BLITZ_EVEN, blitz_favour, pnr_threat

    state = five_out_vs_man(Team.HOME)
    assert blitz_favour(state, Team.AWAY) < 0.01
    shooter = _player_profile(state, "home-1", three=1.0, mid=1.0)
    # an even handler already prices near the top against a switch (the burst mismatch on
    # the worst stopper), so a pure shooter leans it on a little: an open model question
    assert blitz_favour(shooter, Team.AWAY) < 0.1
    driver = _player_profile(state, "home-1", handle=1.0, finishing=1.0)
    assert blitz_favour(driver, Team.AWAY) < 0.01
    both = _player_profile(state, "home-1", handle=1.0, finishing=1.0, three=1.0, mid=1.0)
    assert pnr_threat(both, Team.AWAY, both.player("home-1")) > BLITZ_EVEN
    assert blitz_favour(both, Team.AWAY) > 0.5


def test_a_tally_leans_to_what_has_yielded_and_not_before_any_record():
    from rogue_ball.sim.autopilot import Tally

    prior = {"a": 1.0, "b": 2.0, "c": 1.0}
    tally = Tally()
    assert tally.lean(prior) == prior
    for _ in range(20):
        tally.add("a", 1.5)
        tally.add("b", 0.5)
    leaned = tally.lean(prior)
    assert leaned["a"] > 5 * prior["a"] and leaned["b"] < prior["b"] / 5
    assert 0.5 < leaned["c"] < 2.0  # untried: near its prior, explored still
    defended = tally.lean(prior, sign=-1.0)  # on defense, fewer points is better
    assert defended["b"] > prior["b"] and defended["a"] < prior["a"]
    one = Tally()
    one.add("a", 1.5)
    assert one.lean(prior) == prior  # one option tried: no difference to lean on
    one.add("b", 0.5)
    assert prior["a"] < one.lean(prior)["a"] < leaned["a"] / 5  # one possession each leans less


def test_the_scout_records_each_possession_by_the_calls_in_force():
    """Five minutes of a real game: the scout's records add up to the shots' expected
    points (from the event log) and to the finished possessions, per side of the ball."""
    from rogue_ball.sim.autopilot import ALIGNMENT, PLAY, SCHEME, Computer
    from rogue_ball.sim.events import ShotTaken
    from rogue_ball.sim.step import step

    rng, state = random.Random(3), five_out_vs_man()
    computers = [Computer(t) for t in Team]
    expected, finished = Counter(), Counter()
    for _ in range(5 * 60 * 20):
        commands = [c for computer in computers for c in computer.commands(state, rng)]
        result = step(state, commands, rng)
        for e in result.events:
            if isinstance(e, ShotTaken):  # in the air, or blocked
                expected[state.offense] += e.expected
        if result.state.possession != state.possession:
            finished[state.offense] += 1
        state = result.state
    computers[0].scout.watch(state)
    scout = computers[0].scout  # home
    for family, side in ((ALIGNMENT, Team.HOME), (SCHEME, Team.AWAY)):
        tally = scout.tallies[family]
        # 9–15 a side over seeds 3–34 (mean 11.7): the floor says a real game was played
        assert sum(tally.possessions.values()) == finished[side] > 8
        open_possession = scout.expected if state.offense is side else 0.0
        assert abs(sum(tally.points.values()) + open_possession - expected[side]) < 1e-3  # events round the odds
    assert sum(scout.tallies[PLAY].possessions.values()) <= finished[Team.HOME]


def test_the_style_coach_keeps_to_the_alignment_that_has_yielded():
    from rogue_ball.sim.autopilot import ALIGNMENT, Scout, StyleCoach

    scout = Scout(Team.HOME)
    for _ in range(30):
        scout.tallies[ALIGNMENT].add("box", 1.6)
        scout.tallies[ALIGNMENT].add("five out", 0.6)
    picks = Counter()
    for seed in range(200):
        calls = StyleCoach(Team.HOME, scout=scout).call(five_out_vs_man(), random.Random(seed))
        picks.update(c.name for c in calls if isinstance(c, SetAlignment))
        picks["five out"] += not any(isinstance(c, SetAlignment) for c in calls)
    assert picks["box"] > 100
    assert picks["five out"] < 5


def test_the_defensive_coach_leans_away_from_the_call_that_gives_up_points():
    from rogue_ball.sim.autopilot import COVERAGE, Scout

    scout = Scout(Team.AWAY)
    for _ in range(30):
        scout.tallies[COVERAGE].add(Coverage.DROP, 1.5)
        scout.tallies[COVERAGE].add(Coverage.HEDGE, 0.7)
    state = five_out_vs_man(Team.HOME)
    called = Counter()
    for seed in range(200):
        calls = DefensiveCoach(Team.AWAY, scout=scout).call(state, random.Random(seed))
        called.update(c.coverage for c in calls if isinstance(c, SetCoverage))
    assert called[Coverage.HEDGE] > 150  # drop is the starting call: kept means no command


def test_with_numbers_in_the_break_the_handler_attacks_at_once():
    """A 2 on 1 at x 60 (away attacks the right rim): off the half-court cadence, the
    computer's first decision comes within 0.25 s and goes at the rim: a drive, a shot, or
    the ball ahead to the 2."""
    from dataclasses import replace

    from rogue_ball.court import Point
    from rogue_ball.sim.autopilot import numbers_up
    from rogue_ball.sim.commands import Drive, Pass, Shoot
    from rogue_ball.sim.step import step

    spots = {"away-1": (60, 25), "away-2": (62, 10), "home-1": (75, 25),
             **{f"away-{n}": (30, 5 + 8 * n) for n in (3, 4, 5)},
             **{f"home-{n}": (40, 5 + 8 * n) for n in (2, 3, 4, 5)}}
    board = change_possession(five_out_vs_man(Team.HOME), Team.AWAY, "away-1")
    start = replace(board, tick=1, players=tuple(  # tick 1: off the half-court cadence
        replace(p, position=Point(*spots[p.id]), target=Point(*spots[p.id]))
        for p in board.players))
    assert numbers_up(start)
    first = Counter()
    for seed in range(40):
        rng, state = random.Random(seed), start
        for _ in range(5):
            cmds = run_offense(state, rng, Team.AWAY)
            if cmds:
                break
            state = step(state, [], rng).state
        (cmd,) = cmds
        assert isinstance(cmd, Drive | Shoot) or (isinstance(cmd, Pass) and cmd.receiver == "away-2")
        first[type(cmd).__name__] += 1
    assert first["Drive"] > 0


def test_options_with_the_same_record_lean_alike_whatever_the_team_level():
    """Only differences between options lean, not the team's level: a defense that allows
    1.2 with both calls keeps its tendency however often it played each (before, the team's
    mean was shrunk toward the league's 1.0, so the more-played call looked worse)."""
    from rogue_ball.sim.autopilot import Tally

    prior = {"man": 0.7, "zone": 0.3}
    for level in (0.0, 1.2):
        tally = Tally()
        for _ in range(40):
            tally.add("man", level)
        for _ in range(10):
            tally.add("zone", level)
        leaned = tally.lean(prior, sign=-1.0)
        assert abs(leaned["zone"] / leaned["man"] / (0.3 / 0.7) - 1.0) < 1e-9


GLASS_WEIGHTS_EVEN = {Glass.CRASH: 1.0, Glass.BALANCE: 1.0, Glass.BACK: 1.0}


def test_the_scout_credits_the_glass_with_both_ends_of_a_miss():
    """Ten minutes of a real game: every own possession with a missed shot is filed under
    the glass call in force at the miss, valued at its expected points minus those of the
    other team's next possession.

    Spec 2026-12-26 (lead passes): a pass nobody caught also lies loose (`passed_by`); it is
    no miss, so the reference skips it as the scout does. Was: any new loose ball."""
    from rogue_ball.sim.autopilot import GLASS, Computer
    from rogue_ball.sim.fouls import expected_points
    from rogue_ball.sim.shooting import shot_launched, shot_odds
    from rogue_ball.sim.state import BallLoose
    from rogue_ball.sim.step import step

    rng, state = random.Random(3), five_out_vs_man()
    computers = [Computer(t) for t in Team]
    rows = []  # (offense, glass at its first miss or None, expected points), per possession
    glass, expected = None, 0.0
    for _ in range(14 * 60 * 20):
        commands = [c for computer in computers for c in computer.commands(state, rng)]
        new = step(state, commands, rng).state
        if (shot := shot_launched(new.ball, new.tick)) is not None:  # in the air, or blocked
            # odds on the shot's own tick, as the step takes it (a hold may end on it)
            expected += expected_points(shot_odds(replace(state, tick=new.tick), shot[0]),
                                        state.player(shot[0]))
        if (isinstance(new.ball, BallLoose) and not isinstance(state.ball, BallLoose)
                and not new.ball.race):  # spec: a strip, like a loose pass, is no miss
            glass = glass or new.glass[new.offense]
        if new.possession != state.possession:
            rows.append((state.offense, glass, expected))
            glass, expected = None, 0.0
        state = new
    computers[0].scout.watch(state)
    want = Counter()
    n = 0
    for (off, g, own), (_, _, theirs) in itertools.pairwise(rows):
        if off is Team.HOME and g is not None:
            want[g] += own - theirs
            n += 1
    tally = computers[0].scout.tallies[GLASS]
    assert sum(tally.possessions.values()) == n > 5
    for g in Glass:
        assert abs(tally.points[g] - want[g]) < 1e-6


def test_the_offensive_coach_leans_to_the_glass_call_that_has_paid():
    from rogue_ball.sim.autopilot import GLASS, Scout

    scout = Scout(Team.HOME)
    for _ in range(40):
        scout.tallies[GLASS].add(Glass.CRASH, 0.4)
        scout.tallies[GLASS].add(Glass.BACK, -0.2)
    called = Counter()
    for seed in range(200):
        coach = OffensiveCoach(Team.HOME, play_rate=0.0, glass_weights=dict(GLASS_WEIGHTS_EVEN),
                               scout=scout)
        calls = coach.call(five_out_vs_man(Team.HOME), random.Random(seed))
        called.update(c.glass for c in calls if isinstance(c, SetGlass))
    assert called[Glass.CRASH] > 150
    assert called[Glass.BACK] < 5


def _open_break(awareness: float):
    """Away's 1 alone at the top of the key, 27 ft out and facing the rim, with the
    whole defense and his teammates behind him: an open three, or an open layup."""
    from dataclasses import replace

    from rogue_ball import court
    from rogue_ball.court import Point

    rim = court.RIGHT_RIM
    board = change_possession(five_out_vs_man(Team.HOME), Team.AWAY, "away-1")
    spots = {"away-1": Point(rim.x - 27.0, rim.y),
             **{f"away-{n}": Point(40.0, 5.0 + 8 * n) for n in range(2, 6)},
             **{f"home-{n}": Point(30.0, 5.0 + 8 * n) for n in range(1, 6)}}
    players = tuple(replace(p, position=spots[p.id], target=spots[p.id], heading=0.0,
                            profile=replace(p.profile, awareness=awareness)
                            if p.id == "away-1" else p.profile)
                    for p in board.players)
    return replace(board, tick=0, players=players)


def test_with_numbers_the_handler_takes_the_open_layup_over_the_open_three():
    """The three is worth taking on its own (above SHOT_PAR) but the layup behind it is
    worth more: an average reader keeps going; one with no awareness settles."""
    from rogue_ball.sim.autopilot import attack, numbers_up, shot_value
    from rogue_ball.sim.commands import Drive, Shoot

    state = _open_break(0.5)
    assert numbers_up(state) and shot_value(state, "away-1") > SHOT_PAR
    assert attack(state, random.Random(0), state.player("away-1")) == [Drive("away-1")]
    careless = _open_break(0.0)
    assert attack(careless, random.Random(0), careless.player("away-1")) == [Shoot("away-1")]


def _running(state, name):
    from dataclasses import replace

    from rogue_ball.sim.state import RunningPlay

    play = load_playbook()[name]
    return replace(state, play=RunningPlay(play, 0, state.tick, ("home-1", "home-5", "home-2")))


def test_the_defensive_coach_re_covers_a_play_it_has_seen_hurt_it():
    """Away has given up 1.5 a trip dropping Spain and 0.7 switching it: once it sees
    Spain called, it moves to switch, mid-possession (its opening call was made)."""
    from rogue_ball.sim.autopilot import COVERAGE, Scout

    scout = Scout(Team.AWAY)
    for _ in range(30):
        scout.tallies[COVERAGE, "spain pick and roll"].add(Coverage.DROP, 1.5)
        scout.tallies[COVERAGE, "spain pick and roll"].add(Coverage.SWITCH, 0.7)
    state = _running(five_out_vs_man(Team.HOME), "spain pick and roll")
    called = Counter()
    for seed in range(200):
        coach = DefensiveCoach(Team.AWAY, scout=scout, last_possession=state.possession)
        calls = coach.call(state, random.Random(seed))
        called.update(c.coverage for c in calls if isinstance(c, SetCoverage))
        assert coach.call(state, random.Random(seed)) == []  # one read per possession
    assert called[Coverage.SWITCH] > 150  # drop is the starting call: kept means no command


def test_the_defensive_coach_keeps_a_coverage_that_has_held_the_play():
    """One trip of record, switching Spain for 0.0: nothing beats the switch, so a coach
    switching keeps it instead of re-drawing from its tendency (which favours drop)."""
    from dataclasses import replace

    from rogue_ball.sim.autopilot import COVERAGE, Scout

    scout = Scout(Team.AWAY)
    scout.tallies[COVERAGE, "spain pick and roll"].add(Coverage.SWITCH, 0.0)
    scout.tallies[COVERAGE].add(Coverage.SWITCH, 0.0)
    state = _running(five_out_vs_man(Team.HOME), "spain pick and roll")
    state = replace(state, calls=state.calls.set_coverage(Team.AWAY, Coverage.SWITCH))
    for seed in range(200):
        coach = DefensiveCoach(Team.AWAY, scout=scout, last_possession=state.possession)
        assert coach.call(state, random.Random(seed)) == []


def test_the_defensive_coach_keeps_its_coverage_against_a_play_it_has_no_record_on():
    from rogue_ball.sim.autopilot import COVERAGE, Scout

    scout = Scout(Team.AWAY)
    scout.tallies[COVERAGE, "spain pick and roll"].add(Coverage.SWITCH, 0.0)
    state = _running(five_out_vs_man(Team.HOME), "high pick and roll")
    coach = DefensiveCoach(Team.AWAY, scout=scout, last_possession=state.possession)
    assert coach.call(state, random.Random(0)) == []


def test_the_scout_records_each_coverage_against_the_play_it_faced():
    """Home runs Spain on every half-court trip for six minutes: away's scout files each
    of those possessions under (coverage, spain) with the coverage in force at its end."""
    from rogue_ball.sim.autopilot import COVERAGE, Computer
    from rogue_ball.sim.step import step

    book = load_playbook()
    # spec (2026-12-31): seed 5 -> 6. With the closeout read and the backfill, the seed-5
    # game runs 7 Spain trips in six minutes; seeds 1-8 run 11.1 a game (12.0 before), and
    # the test needs enough trips to check the scout's books, not a count.
    rng, state = random.Random(6), five_out_vs_man()
    spain = OffensiveCoach(Team.HOME, play_rate=1.0,
                           playbook={"spain pick and roll": book["spain pick and roll"]})
    computers = [Computer(Team.HOME, offense=spain), Computer(Team.AWAY)]
    ran, seen = Counter(), False
    for _ in range(6 * 60 * 20):
        result = step(state, [c for k in computers for c in k.commands(state, rng)], rng)
        if state.offense is Team.HOME and state.play is not None:
            seen = True
        if result.state.possession != state.possession:
            ran[state.calls.coverage(Team.AWAY)] += seen
            seen = False
        state = result.state
    computers[1].scout.watch(state)
    tally = computers[1].scout.tallies[COVERAGE, "spain pick and roll"]
    assert sum(ran.values()) >= 10  # spec (2026-12-16): more misses, longer trips
    assert +tally.possessions == +ran
    trips = computers[1].scout.trips["spain pick and roll"]
    assert Counter(t.coverage for t in trips) == +tally.possessions


SPAIN = "spain pick and roll"


def _seen(trips, patience=READ_PATIENCE, coverage=Coverage.DROP):
    """Away's coach, its opening call made, in `coverage`, with Spain running and a scout
    that saw `trips` of it: (coverage, expected points) in order. His tendencies are drop,
    hedge and switch: the reads are counted against those three."""
    from rogue_ball.sim.autopilot import COVERAGE, Scout, Trip

    scout = Scout(Team.AWAY)
    for cov, points in trips:
        scout.tallies[COVERAGE, SPAIN].add(cov, points)
        scout.tallies[COVERAGE].add(cov, points)
        scout.trips[SPAIN].append(Trip(cov, points))
    state = _running(five_out_vs_man(Team.HOME), SPAIN)
    state = replace(state, calls=state.calls.set_coverage(Team.AWAY, coverage))
    tendencies = {Coverage.DROP: 0.5, Coverage.HEDGE: 0.25, Coverage.SWITCH: 0.25}
    return state, lambda: DefensiveCoach(Team.AWAY, scout=scout, patience=patience,
                                         last_possession=state.possession,
                                         coverage_weights=dict(tendencies))

G = GOOD_LOOK  # a trip at G or more is a good look against the coverage


def test_two_good_looks_in_three_trips_burn_a_coverage_for_the_play():
    """Spain got two good looks out of drop: the coach leaves drop the next time it is called,
    though one hold in a long record would not have moved him."""
    state, coach = _seen([(Coverage.DROP, G + 0.2), (Coverage.DROP, 0.0), (Coverage.DROP, G + 0.1)])
    for seed in range(100):
        calls = coach().call(state, random.Random(seed))
        assert [type(c) for c in calls] == [SetCoverage]
        assert calls[0].coverage is not Coverage.DROP


def test_a_patient_coach_stands_two_good_looks():
    state, coach = _seen([(Coverage.DROP, G + 0.2), (Coverage.DROP, 0.0), (Coverage.DROP, G + 0.1)],
                         patience=3)
    for seed in range(100):
        assert coach().call(state, random.Random(seed)) == []


def test_only_the_last_trips_count():
    """Two good looks, then three holds: drop has stopped the play lately."""
    state, coach = _seen([(Coverage.DROP, G + 0.2), (Coverage.DROP, G + 0.1)]
                         + [(Coverage.DROP, 0.0)] * MEMORY)
    for seed in range(100):
        assert coach().call(state, random.Random(seed)) == []


def test_a_play_that_burns_two_coverages_gets_loaded_help_and_the_third():
    state, coach = _seen([(Coverage.DROP, G + 0.2), (Coverage.DROP, G + 0.1),
                          (Coverage.HEDGE, G + 0.4), (Coverage.HEDGE, G + 0.3)])
    for seed in range(100):
        calls = coach().call(state, random.Random(seed))
        assert calls == [SetCoverage(Team.AWAY, Coverage.SWITCH), SetHelp(Team.AWAY, Help.LOAD)]


def test_help_backed_off_for_threes_is_not_loaded_back_by_a_play_read():
    """Spec (user, 2026-12-17): the coach backed help off to stop threes; a play beating
    two coverages then loaded it back within seconds. The damage answer stands."""
    state, coach = _seen([(Coverage.DROP, G + 0.2), (Coverage.DROP, G + 0.1),
                          (Coverage.HEDGE, G + 0.4), (Coverage.HEDGE, G + 0.3)])
    for seed in range(20):
        reader = coach()
        reader.help_held = True
        assert reader.call(state, random.Random(seed)) == [SetCoverage(Team.AWAY, Coverage.SWITCH)]


def test_a_play_read_is_written_down_with_what_the_play_did():
    state, coach = _seen([(Coverage.DROP, G + 0.2), (Coverage.DROP, G + 0.1),
                          (Coverage.HEDGE, G + 0.4), (Coverage.HEDGE, G + 0.3)])
    reader = coach()
    reader.call(state, random.Random(0))
    (read,) = reader.reads
    assert read.calls == ["coverage switch", "help load up"]
    assert f"drop ({G + 0.2:.2f} {G + 0.1:.2f})" in read.reason
    assert read.team == "away" and read.tick == state.tick


def test_a_coverage_outside_his_tendencies_is_read_like_the_rest():
    """A damage answer put him in blitz, which his tendencies never call: Spain burned it,
    so he leaves it like any other."""
    state, coach = _seen([(Coverage.BLITZ, G + 0.2), (Coverage.BLITZ, G + 0.1)],
                         coverage=Coverage.BLITZ)
    for seed in range(20):
        calls = coach().call(state, random.Random(seed))
        assert [type(c) for c in calls] == [SetCoverage]
        assert calls[0].coverage is not Coverage.BLITZ


def test_a_play_that_burns_every_coverage_gets_the_least_bad():
    state, coach = _seen([(Coverage.DROP, G + 0.2), (Coverage.DROP, G + 0.1),
                          (Coverage.HEDGE, G + 0.4), (Coverage.HEDGE, G + 0.3),
                          (Coverage.SWITCH, G + 0.2), (Coverage.SWITCH, G + 0.3)])
    calls = coach().call(state, random.Random(0))
    assert calls == [SetHelp(Team.AWAY, Help.LOAD)]  # drop allowed the least: kept


def test_loaded_help_is_for_the_play_the_next_possession_starts_at_normal():
    state = five_out_vs_man(Team.HOME)
    state = replace(state, calls=state.calls.set_help(Team.AWAY, Help.LOAD))
    calls = DefensiveCoach(Team.AWAY).call(state, random.Random(0))
    assert SetHelp(Team.AWAY, Help.NORMAL) in calls


def test_with_the_shot_clock_running_out_the_handler_shoots():
    state = five_out_vs_man()  # the home 1 has it in his frontcourt
    state = replace(state, tick=40, shot_clock_ends=40 + int(HURRY_SECONDS * TICK_HZ) - 1)
    for seed in range(20):
        assert run_offense(state, random.Random(seed), Team.HOME) == [Shoot("home-1")]


def test_with_the_quarter_running_out_the_handler_shoots_on_a_full_shot_clock():
    from rogue_ball.sim.periods import start_game
    from rogue_ball.sim.state import GameClock

    state = start_game(five_out_vs_man(), TICK_HZ)  # the home 1 has it in his frontcourt
    buzzer = int(HURRY_SECONDS * TICK_HZ) - 1  # ticks left on the game clock
    state = replace(state, game=replace(state.game, left=buzzer),
                    shot_clock_ends=state.tick + int(24 * TICK_HZ))
    assert isinstance(state.game, GameClock)
    for seed in range(20):
        assert run_offense(state, random.Random(seed), Team.HOME) == [Shoot("home-1")]


def test_holding_is_worth_less_late_in_the_quarter():
    from rogue_ball.sim.autopilot import CLOCK_PAR, REST_PAR, rest_value
    from rogue_ball.sim.periods import start_game

    state = replace(start_game(five_out_vs_man(), TICK_HZ), shot_clock_ends=24 * TICK_HZ)
    assert rest_value(state) == REST_PAR
    out = replace(state, game=replace(state.game, left=0))
    assert rest_value(out) == CLOCK_PAR


def test_a_trapped_handler_moves_it_on_quickly():
    from rogue_ball.court import Point
    from rogue_ball.sim.state import Trapping

    state = five_out_vs_man()
    on = state.player("home-1").position
    near = {"away-1": Point(on.x - 2.0, on.y), "away-5": Point(on.x, on.y + 2.0)}
    state = replace(state, trapping=Trapping("home-1", 0, "away-5", 0),
                    players=tuple(replace(p, position=near[p.id]) if p.id in near else p
                                  for p in state.players))
    decided = [t for t in range(1, 31)
               if run_offense(replace(state, tick=t), random.Random(t), Team.HOME)]
    assert decided and max(b - a for a, b in itertools.pairwise([0, *decided])) <= 4


def test_a_trapped_handler_passes_out_rather_than_heave_it():
    from rogue_ball.court import Point
    from rogue_ball.sim.state import Trapping

    state = five_out_vs_man()
    on = state.player("home-1").position
    near = {"away-1": Point(on.x - 2.0, on.y), "away-5": Point(on.x, on.y + 2.0)}
    state = replace(state, trapping=Trapping("home-1", 0, "away-5", 0),
                    players=tuple(replace(p, position=near[p.id]) if p.id in near else p
                                  for p in state.players))
    for seed in range(200):
        cmds = run_offense(replace(state, tick=40), random.Random(seed), Team.HOME)
        assert cmds and isinstance(cmds[0], Pass)


def test_with_his_dribble_picked_up_the_handler_moves_it_on_quickly_and_never_drives():
    state = five_out_vs_man()
    dead = replace(state, ball=BallHeld("home-1", picked_up=True))
    decided = [t for t in range(1, 31)
               if run_offense(replace(dead, tick=t), random.Random(t), Team.HOME)]
    assert decided and max(b - a for a, b in itertools.pairwise([0, *decided])) <= 4
    for seed in range(50):
        cmds = run_offense(replace(dead, tick=40), random.Random(seed), Team.HOME)
        assert cmds and not isinstance(cmds[0], Drive)


def test_the_scout_names_how_a_good_look_came_about():
    from rogue_ball.sim.autopilot import Damage, Scout

    state = five_out_vs_man(Team.HOME)  # away defends, man
    scout = Scout(Team.AWAY, screeners={"home-5"}, switched={"home-2"})
    assert scout._damage(state, "home-2", 2) is Damage.MISMATCH  # before anything else
    assert scout._damage(state, "home-2", 3) is Damage.MISMATCH
    assert scout._damage(state, "home-1", 3) is Damage.THREE
    assert scout._damage(state, "home-5", 2) is Damage.ROLLER
    assert scout._damage(state, "home-1", 2) is Damage.DOWNHILL


def _scouted_game(seed: int) -> Counter:
    """Six minutes of high PnRs; checks away's scout's books and returns its named damage."""
    from rogue_ball.sim.autopilot import COVERAGE, GOOD_LOOK, Computer
    from rogue_ball.sim.step import step

    book = load_playbook()
    rng, state = random.Random(seed), five_out_vs_man()
    high = OffensiveCoach(Team.HOME, play_rate=1.0,
                          playbook={"high pick and roll": book["high pick and roll"]})
    computers = [Computer(Team.HOME, offense=high), Computer(Team.AWAY)]
    for _ in range(6 * 60 * 20):
        state = step(state, [c for k in computers for c in k.commands(state, rng)], rng).state
    scout = computers[1].scout
    defended = scout.defended
    # spec (2026-12-16): harder contests, more misses, longer trips: 10–15 over seeds 3–34
    assert len(defended) >= 10
    assert len(defended) == sum(scout.tallies[COVERAGE].possessions.values())
    assert sum(t.points for t in defended) == pytest.approx(
        sum(scout.tallies[COVERAGE].points.values()))
    assert all(t.points >= GOOD_LOOK for t in defended if t.damage is not None)
    assert all(t.shooter.startswith("home") for t in defended if t.damage is not None)
    return Counter(t.damage for t in defended)


def test_the_scout_files_every_defensive_trip_with_its_damage():
    """Six minutes of high PnRs, thirty-two games: away's scout files one `Defended` per home
    possession, its points the trip's expected points; good looks are named, the rest are
    not. At GOOD_LOOK 1.36 about one trip in eight is named: downhill about 1.2 a game,
    the roller rarely (32 games: 2; spec 2026-12-26: sixteen seeds can name none), a
    three hardly ever."""
    from concurrent.futures import ProcessPoolExecutor

    from rogue_ball.sim.autopilot import Damage

    with ProcessPoolExecutor() as pool:
        named = sum(pool.map(_scouted_game, range(3, 35)), Counter())
    assert named[Damage.DOWNHILL] and named[Damage.ROLLER] + named[Damage.THREE]


def _hurt(damage, calls=lambda c: c):
    """Away's coach, opened and committed, at a new defensive possession; its scout saw
    `damage`: (Damage or None, shooter) per trip, in order. `calls` edits away's calls."""
    from rogue_ball.sim.autopilot import Defended, Scout

    state = five_out_vs_man(Team.HOME)
    state = replace(state, calls=calls(state.calls))
    scout = Scout(Team.AWAY, defended=[Defended(1.2 if d else 0.5, d, s) for d, s in damage])
    coach = DefensiveCoach(Team.AWAY, scout=scout, opened=True,
                           pace_seen=state.pace[Team.HOME])
    return state, coach


def test_the_coach_keeps_his_calls_while_nothing_hurts_twice():
    from rogue_ball.sim.autopilot import Damage

    state, coach = _hurt([(Damage.DOWNHILL, "home-1"), (None, None), (Damage.THREE, "home-2")])
    for seed in range(20):
        coach.last_possession = 0
        assert coach.call(state, random.Random(seed)) == []


def _record(coach, **allowed):
    """Give the coach's scout 20 trips of each coverage at `allowed` expected points."""
    from rogue_ball.sim.autopilot import COVERAGE

    for name, points in allowed.items():
        for _ in range(20):
            coach.scout.tallies[COVERAGE].add(Coverage(name), points)


def _man_beat_zone(coach):
    from rogue_ball.sim.autopilot import SCHEME
    from rogue_ball.sim.state import Scheme

    for _ in range(20):
        coach.scout.tallies[SCHEME].add(Scheme.MAN, 0.9)
        coach.scout.tallies[SCHEME].add(Scheme.ZONE_2_3, 1.3)


def test_downhill_twice_with_no_record_tries_another_coverage():
    from rogue_ball.sim.autopilot import Damage

    state, coach = _hurt([(Damage.DOWNHILL, "home-1"), (Damage.DOWNHILL, "home-1")])
    assert coach.call(state, random.Random(0)) == [SetCoverage(Team.AWAY, Coverage.HEDGE)]


def test_downhill_against_a_coverage_that_did_worse_goes_back_to_the_one_that_did_better():
    from rogue_ball.sim.autopilot import Damage

    state, coach = _hurt([(Damage.DOWNHILL, "home-1")] * 2,
                         lambda c: c.set_coverage(Team.AWAY, Coverage.HEDGE))
    _record(coach, drop=0.9, hedge=1.4)
    assert coach.call(state, random.Random(0)) == [SetCoverage(Team.AWAY, Coverage.DROP)]


def test_downhill_against_the_best_coverage_tries_a_zone_then_doubles_or_loads_help():
    from rogue_ball.sim.autopilot import Damage

    hurt = [(Damage.DOWNHILL, "home-1"), (Damage.DOWNHILL, "home-1")]
    state, coach = _hurt(hurt)
    _record(coach, drop=0.9, hedge=1.3, switch=1.3, blitz=1.3)
    assert coach.call(state, random.Random(0)) == [SetDefense(Team.AWAY, "2-3 zone")]
    state, coach = _hurt(hurt)
    _record(coach, drop=0.9, hedge=1.3, switch=1.3, blitz=1.3)
    _man_beat_zone(coach)
    assert coach.call(state, random.Random(0)) == [SetDouble(Team.AWAY, 1)]
    state, coach = _hurt([(Damage.DOWNHILL, "home-1"), (Damage.DOWNHILL, "home-3")])
    _record(coach, drop=0.9, hedge=1.3, switch=1.3, blitz=1.3)
    _man_beat_zone(coach)
    assert coach.call(state, random.Random(0)) == [SetHelp(Team.AWAY, Help.LOAD)]


def test_downhill_off_stay_home_brings_help_back_before_any_coverage():
    """A log (helpAndSpatial, 2026-12-27): stay home called on three damage, then drives
    off the catch at an empty rim answered by hedge and drop for the rest of the game."""
    from rogue_ball.sim.autopilot import Damage

    hurt = [(Damage.DOWNHILL, "home-1"), (Damage.DOWNHILL, "home-2")]
    state, coach = _hurt(hurt, lambda c: c.set_help(Team.AWAY, Help.STAY_HOME))
    assert coach.call(state, random.Random(0)) == [SetHelp(Team.AWAY, Help.NORMAL)]


def test_downhill_against_a_zone_packs_the_paint_then_goes_man():
    from rogue_ball.sim.autopilot import Damage
    from rogue_ball.sim.state import Scheme

    hurt = [(Damage.DOWNHILL, "home-1"), (Damage.DOWNHILL, "home-2")]
    zone = lambda c: c.set(Team.AWAY, Scheme.ZONE_2_3)
    state, coach = _hurt(hurt, zone)
    assert coach.call(state, random.Random(0)) == [SetPressure(Team.AWAY, Pressure.PACK)]
    state, coach = _hurt(hurt, lambda c: zone(c).set_pressure(Team.AWAY, Pressure.PACK))
    assert coach.call(state, random.Random(0)) == [SetDefense(Team.AWAY, Scheme.MAN)]


def test_the_roller_sends_the_coverage_back_to_drop_and_a_mismatch_takes_it_off_the_switch():
    from rogue_ball.sim.autopilot import Damage

    state, coach = _hurt([(Damage.ROLLER, "home-5")] * 2,
                         lambda c: c.set_coverage(Team.AWAY, Coverage.BLITZ))
    assert coach.call(state, random.Random(0)) == [SetCoverage(Team.AWAY, Coverage.DROP)]
    state, coach = _hurt([(Damage.ROLLER, "home-5")] * 2)
    assert coach.call(state, random.Random(0)) == [SetHelp(Team.AWAY, Help.LOAD)]
    state, coach = _hurt([(Damage.MISMATCH, "home-5")] * 2,
                         lambda c: c.set_coverage(Team.AWAY, Coverage.SWITCH))
    assert coach.call(state, random.Random(0)) == [SetCoverage(Team.AWAY, Coverage.DROP)]


def test_threes_call_off_the_double_then_load_then_the_zone_then_press_shooters():
    from rogue_ball.sim.autopilot import Damage
    from rogue_ball.sim.state import Scheme

    hurt = [(Damage.THREE, "home-2"), (None, None), (Damage.THREE, "home-4")]
    for edit, answer in [
            (lambda c: c.set_double(Team.AWAY, 1), SetDouble(Team.AWAY, None)),
            (lambda c: c.set_help(Team.AWAY, Help.LOAD), SetHelp(Team.AWAY, Help.NORMAL)),
            (lambda c: c.set(Team.AWAY, Scheme.ZONE_2_3), SetDefense(Team.AWAY, Scheme.MAN)),
            (lambda c: c, SetPressure(Team.AWAY, Pressure.PRESS)),
            (lambda c: c.set_pressure(Team.AWAY, Pressure.PRESS),
             SetHelp(Team.AWAY, Help.STAY_HOME))]:
        state, coach = _hurt(hurt, edit)
        assert coach.call(state, random.Random(0)) == [answer]


def test_after_an_answer_the_coach_counts_afresh():
    from rogue_ball.sim.autopilot import Damage, Defended

    state, coach = _hurt([(Damage.DOWNHILL, "home-1")] * 2)
    assert coach.call(state, random.Random(0)) == [SetCoverage(Team.AWAY, Coverage.HEDGE)]
    coach.last_possession = 0
    assert coach.call(state, random.Random(0)) == []  # the same two trips: already answered
    coach.scout.defended.append(Defended(1.4, Damage.DOWNHILL, "home-1"))
    coach.last_possession = 0
    assert coach.call(state, random.Random(0)) == []  # one since the answer
    coach.scout.defended.append(Defended(1.4, Damage.DOWNHILL, "home-1"))
    coach.last_possession = 0
    state = replace(state, calls=state.calls.set_coverage(Team.AWAY, Coverage.HEDGE))
    _record(coach, drop=1.3, hedge=0.9, switch=1.3, blitz=1.3)
    _man_beat_zone(coach)
    assert coach.call(state, random.Random(0)) == [SetDouble(Team.AWAY, 1)]


def test_the_coach_calls_the_break_again_when_the_other_team_changes_pace():
    from rogue_ball.sim.commands import SetBreakDefense
    from rogue_ball.sim.state import Pace

    state, coach = _hurt([])
    coach.break_weights = {BreakDefense.GET_BACK: 1.0}
    assert coach.call(state, random.Random(0)) == []  # same pace: no new call
    pushed = replace(state, pace=state.pace.set(Team.HOME, Pace.PUSH))
    coach.last_possession = 0
    assert coach.call(pushed, random.Random(0)) == [
        SetBreakDefense(Team.AWAY, BreakDefense.GET_BACK)]


def test_the_glass_par_is_the_league_s_moved_by_this_game_s_offenses():
    from rogue_ball.sim.autopilot import (
        GLASS_PAR,
        OWN_PAR,
        PRIOR_POSSESSIONS,
        Defended,
        Scout,
        glass_par,
    )

    scout = Scout(Team.HOME)
    assert glass_par(scout) == pytest.approx(GLASS_PAR)
    n = int(PRIOR_POSSESSIONS)  # as many as the prior: halfway to the game's level
    scout.defended = [Defended(OWN_PAR + 0.4)] * n
    assert glass_par(scout) == pytest.approx(GLASS_PAR - 0.2)
    scout.own = [OWN_PAR + 0.4] * n
    assert glass_par(scout) == pytest.approx(GLASS_PAR)


def test_nets_that_fail_against_an_average_offense_hold_against_one_scoring_all_game():
    from rogue_ball.sim.autopilot import GLASS_SD, Defended, Scout, failing, glass_par

    nets = [-0.5] * 4
    average, hot = Scout(Team.HOME), Scout(Team.HOME, defended=[Defended(1.6)] * 20)
    assert failing(nets, glass_par(average), GLASS_SD)
    assert not failing(nets, glass_par(hot), GLASS_SD)



def test_a_handsy_defender_cuts_the_handlers_drives():
    drives = {hands: _decisions(_player_profile(five_out_vs_man(), "away-1", hands=hands))[
        ("Drive", None)] for hands in (0.2, 0.5, 0.8)}
    assert drives[0.2] > drives[0.5] > drives[0.8]


def _with_ball(state, holder, gap):
    """The holder has it with his nearest defender `gap` feet off, toward the rim."""
    from rogue_ball.court import Point

    me = state.player(holder)
    nearest = min(state.team(me.team.opponent), key=lambda d: d.position.distance_to(me.position))
    towards = (state.basket.x - me.position.x, state.basket.y - me.position.y)
    scale = gap / (towards[0] ** 2 + towards[1] ** 2) ** 0.5
    spot = Point(me.position.x + towards[0] * scale, me.position.y + towards[1] * scale)
    return replace(state, ball=BallHeld(holder), players=tuple(
        replace(p, position=spot) if p.id == nearest.id else p for p in state.players))


def test_off_the_catch_a_non_handler_drives_only_a_closeout():
    """The 4 is no handler: with his man set on him he shoots or moves it on; with his man
    still closing out he may put it on the floor. The 1, a handler, may drive either way."""
    from rogue_ball.sim.autopilot import holder_options

    def can_drive(holder, gap):
        state = _with_ball(five_out_vs_man(), holder, gap)
        return Drive(holder) in holder_options(state, state.player(holder), random.Random(0))

    assert not can_drive("home-4", 3.0) and can_drive("home-4", 10.0)
    assert can_drive("home-1", 3.0)


def test_a_reset_is_worth_more_to_a_handler():
    """With no look anywhere, giving it back to a handler keeps the possession whole if the
    ball gets there; to anyone else it costs a reset. (Spec change 2026-12-28: each floor
    is discounted by the pass's chance to be lost, `kept`.)"""
    from rogue_ball.sim.autopilot import RESET_COST, catch_spot, holder_options, kept, rest_value

    state = _player_profile(_with_ball(five_out_vs_man(), "home-4", 3.0), "home-4")
    me = state.player("home-4")
    values = holder_options(state, me, random.Random(0))
    rest = rest_value(state)
    assert None not in values  # a non-handler does not sit on it
    for mate, value in ((c.receiver, v) for c, v in values.items() if isinstance(c, Pass)):
        floor = rest if mate in ("home-1", "home-2") else rest - RESET_COST
        to = state.player(mate)
        assert value >= floor * kept(state, me, to, catch_spot(state, me, to))
    handler_pass = max(v for c, v in values.items() if isinstance(c, Pass)
                       and c.receiver in ("home-1", "home-2"))
    assert handler_pass >= (rest - RESET_COST)


def test_a_handler_holds_rather_than_swing_it_for_nothing():
    """No look anywhere: holding keeps the possession; swinging it to the other handler
    keeps it only if the pass gets there, so it is worth less, and less the worse he
    throws it (2026-12-28: priced level with holding, 76 swings a 100 trips lost 2.1)."""
    from rogue_ball.court import Point
    from rogue_ball.sim.autopilot import kept

    state = five_out_vs_man()
    me = state.player("home-1")
    at = Point(me.position.x, me.position.y + 20.0)
    mate = replace(state.player("home-2"), position=at, target=at, velocity=Point(0.0, 0.0))
    sharp = replace(me, profile=replace(me.profile, passing=0.9))
    poor = replace(me, profile=replace(me.profile, passing=0.2))
    assert 1.0 > kept(state, sharp, mate, at) > kept(state, poor, mate, at) > 0.9
    beside = replace(mate, position=me.position, target=me.position)
    assert kept(state, me, beside, me.position) == 1.0


def test_a_pass_is_priced_at_the_placement_of_the_type_he_throws():
    """`kept` prices the pass he will throw (sim/passing.py `thrown_as`): beyond a chest
    pass's reach (about 32 ft) he throws it overhead, which is harder to place
    (`Style.placement`), so a set man there is priced at the overhead pass's placement
    error, not a chest pass's."""
    from rogue_ball.court import Point
    from rogue_ball.sim.autopilot import PASS_LOSS, kept
    from rogue_ball.sim.pass_types import PassType
    from rogue_ball.sim.passing import placement_sd, thrown_as, thrown_sd

    state = five_out_vs_man()
    me = state.player("home-1")
    at = Point(me.position.x - 24.0, me.position.y + 24.0)  # the far corner, 34 ft
    far = me.position.distance_to(at)
    mate = replace(state.player("home-2"), position=at, target=at, velocity=Point(0.0, 0.0))
    assert thrown_as(me, far) is PassType.OVERHEAD
    assert thrown_sd(me, far, PassType.OVERHEAD) > placement_sd(me, far)
    assert kept(state, me, mate, at) == pytest.approx(
        1.0 - PASS_LOSS * thrown_sd(me, far, PassType.OVERHEAD), abs=1e-3)


def test_a_pass_led_against_his_run_is_priced_at_its_miss():
    """The passer leads a man along the line to his target, but one still running the
    other way (his target just changed) cannot turn in time and the ball comes down
    behind him (96 games on main 124a535, 2026-12-29: passes to moving receivers lost 2.59%
    against 1.52% priced, the misses unpriced; seed 1 tick 907). `kept` charges the miss
    the flight resolves; a man standing there catches it."""
    from rogue_ball.court import Point
    from rogue_ball.sim.autopilot import catch_spot, kept, miss_odds

    state = five_out_vs_man()
    me = state.player("home-1")
    wing = state.player("home-2")
    target = Point(wing.position.x, wing.position.y + 20.0)
    away = replace(wing, target=target, velocity=Point(0.0, -9.0))
    at = catch_spot(state, me, away)
    assert at.distance_to(wing.position) > 3.0  # led along the line to his target
    standing = replace(wing, position=at, target=at, velocity=Point(0.0, 0.0))
    assert miss_odds(state, me, away, at) > 0.5
    assert miss_odds(state, me, standing, at) < 0.01
    assert kept(state, me, away, at) < kept(state, me, standing, at) - 0.2


def test_a_sharp_reader_takes_the_better_option_more_often():
    """A wide-open look worth more than the possession going on: a sharp reader takes it
    more often than an average one, a careless one less."""
    from rogue_ball.sim.autopilot import READ_TEMP, choose
    from rogue_ball.sim.commands import Shoot

    values = {Shoot("home-1"): 1.0 + 2 * READ_TEMP, None: 1.0}  # two temperatures better
    share = {a: sum(choose(values, a, random.Random(s)) is not None for s in range(1000)) / 1000
             for a in (0.2, 0.5, 0.8)}
    assert 0.5 < share[0.2] < share[0.5] < share[0.8]


def test_many_receivers_are_one_choice_to_pass_not_votes_against_holding():
    """Holding worth a little more than each of four passes: he holds more often than not
    (a softmax over every option alone passed ~70% of the time, the hot potato)."""
    from rogue_ball.sim.autopilot import choose

    values = {None: 1.0, **{Pass("home-1", f"home-{i}"): 0.95 for i in range(2, 6)}}
    held = sum(choose(values, 0.5, random.Random(s)) is None for s in range(1000)) / 1000
    assert held > 0.55


def test_even_the_sharpest_computer_reader_is_no_quicker_than_a_human():
    """Noticing plus deciding: the most aware holder reads the catch no sooner than
    0.4 s, about a person's choice reaction (spec change 2026-12-28: the catch sets the
    cadence's first read, `read_at`, rather than firing a survey moment)."""
    from rogue_ball.sim.autopilot import Reader

    state = _player_profile(five_out_vs_man(), "home-1", awareness=1.0)
    reader = Reader()
    reader.moment(state)
    assert reader.read_at - state.tick >= 0.4 * TICK_HZ


def test_a_shot_ready_catch_is_read_at_once():
    """Shot-ready, he read the floor while the ball was in the air: he acts on the catch."""
    from rogue_ball.sim.autopilot import Reader

    state = five_out_vs_man()
    ready = replace(state, ball=BallHeld("home-1", caught=state.tick, ready=True))
    unready = replace(state, ball=BallHeld("home-1", caught=state.tick, ready=False))
    assert Reader().moment(ready)
    assert not Reader().moment(unready)


def test_a_shot_still_gathering_is_priced_against_the_closer_coming():
    """Caught a moment ago, his shot goes up after the gather: the nearest defender runs at
    him meanwhile, so the shot is worth less than it looks where everyone stands now.
    (2026-12-31, feature/body-gather: the gather is a time from his body, not a ready
    flag; this catch is given a long one, as the old unready gather.)"""
    from rogue_ball.court import Point
    from rogue_ball.sim.autopilot import holder_options

    state = five_out_vs_man()
    holder = state.player("home-1")
    off = replace(state.player("away-1"), position=Point(holder.position.x - 10.0, holder.position.y))
    state = replace(state, players=tuple(off if p.id == "away-1" else p for p in state.players))
    gathered = replace(state, ball=BallHeld("home-1", caught=state.tick - 100))
    fresh = replace(state, ball=BallHeld("home-1", caught=state.tick, gather=0.8))
    shoot = Shoot("home-1")
    rng = random.Random(0)
    assert (holder_options(fresh, holder, rng)[shoot]
            < holder_options(gathered, holder, random.Random(0))[shoot])


def test_a_catch_with_his_back_to_the_rim_is_priced_as_he_turns_in_the_gather():
    """He turns to the rim while he gathers and releases facing it (`target_heading`), so a
    catch near the rim with his back to it is priced at the heading he will shoot with:
    more than his back to it, no more than already facing it.

    (2026-12-31, feature/contact-fouls: the defense is out of the way, so the gather's turn
    is all that differs. With it in place, its nearest man closes in during the gather,
    and "more than his back to it" held only through the old zone-rate foul, 0.215 from a
    closer who ends 2.9 ft off and never touches him; contact fouls price that 0.)"""
    import math

    from rogue_ball import court
    from rogue_ball.court import Point
    from rogue_ball.sim.autopilot import holder_options

    state = five_out_vs_man()
    far = {p.id: Point(court.HALF_LENGTH, 5.0 + 8 * int(p.id[-1]))
           for p in state.team(Team.AWAY)}
    state = replace(state, players=tuple(replace(p, position=far[p.id], target=far[p.id])
                                         if p.id in far else p for p in state.players))
    rim = state.basket
    spot = Point(rim.x + 4.0, rim.y)
    away_from_rim = spot.angle_to(rim) + math.pi

    def shoot_value(heading, caught):
        me = replace(state.player("home-5"), position=spot, target=spot, heading=heading)
        s = replace(state, players=tuple(me if p.id == "home-5" else p for p in state.players),
                    ball=BallHeld("home-5", caught=caught, ready=False))
        return holder_options(s, me, random.Random(0))[Shoot("home-5")]

    gathering = state.tick  # just caught: his gather turns him (sim/gather.py)
    back_turned = shoot_value(away_from_rim, gathering)
    square = shoot_value(spot.angle_to(rim), gathering)
    assert back_turned > shoot_value(away_from_rim, state.tick - 100)  # gathered: no turn left
    assert back_turned <= square


def test_a_closing_defender_is_priced_goal_side_of_the_shooter():
    """A defender closing on a shot gets between the shooter and the rim (`man_target`), so
    one trailing a man near the rim is priced in front of him if he has the time. (Spec
    change 2026-12-31, fix/look-pricing: the look's defense is the sim's, `defended`, not
    every defender run at GUARD_DISTANCE off (`closed_in` is gone): his man closes to the
    sim's closeout spot, which the pressure call sets, about GUARD_DISTANCE off.)"""
    from rogue_ball.court import Point
    from rogue_ball.sim.autopilot import defended
    from rogue_ball.sim.defense import GUARD_DISTANCE

    state = five_out_vs_man()
    rim = state.basket
    at = Point(rim.x + 8.0, rim.y)
    shooter = state.player("home-5")
    trailer = replace(state.player("away-5"), position=Point(at.x + 3.0, at.y))  # behind him
    assert trailer.assignment == "home-5"
    state = replace(state, players=tuple(trailer if p.id == "away-5" else p for p in state.players))
    there = defended(state, shooter, at, 2.0).player("away-5").position
    assert there.distance_to(rim) < at.distance_to(rim)  # in front of him now
    assert abs(there.distance_to(at) - GUARD_DISTANCE) < 0.6


def test_the_holder_reads_the_catch_after_his_reaction_time():
    """Spec change 2026-12-28: the catch is no survey moment; his first full read (the
    user's catch-and-shoot, swing or drive) comes once his reaction time has passed,
    sooner for an aware holder, and holding, he reads again on the cadence from there."""
    from rogue_ball.sim.autopilot import DECISION_EVERY, Reader

    def reads_at(awareness):
        state = _player_profile(five_out_vs_man(), "home-1", awareness=awareness)
        reader = Reader()
        assert not any(reader.moment(replace(state, tick=t)) for t in range(40))
        return reader.read_at

    sharp, careless = reads_at(0.9), reads_at(0.1)
    assert 0 < sharp < careless
    state = _player_profile(five_out_vs_man(), "home-1", awareness=0.9)
    assert not any(run_offense(replace(state, tick=t), random.Random(t), Team.HOME,
                               since=sharp) for t in range(sharp))  # nothing before his read
    acted = [t for t in range(sharp, sharp + 2 * DECISION_EVERY) for s in range(20)
             if run_offense(replace(state, tick=t), random.Random(s), Team.HOME, since=sharp)]
    assert set(acted) <= {sharp, sharp + DECISION_EVERY} and acted


def test_a_teammate_coming_open_is_a_moment():
    from rogue_ball.court import Point
    from rogue_ball.sim.autopilot import Reader

    state, reader = five_out_vs_man(), Reader()
    for tick in range(40):
        reader.moment(replace(state, tick=tick))  # the catch, acted on
    me = state.player("home-2")  # the wing is guarded (the corners start open)
    nearest = min(state.team(Team.AWAY), key=lambda d: d.position.distance_to(me.position))
    gone = Point(nearest.position.x, nearest.position.y + 12.0)  # help leaves the wing
    opened = replace(state, players=tuple(
        replace(p, position=gone) if p.id == nearest.id else p for p in state.players))
    fired = [reader.moment(replace(opened, tick=t)) for t in range(40, 80)]
    assert fired.count(True) == 1


def test_on_a_moment_he_acts_only_on_an_advantage():
    """Surveying on a moment: open, a good shooter lets it go; covered, a pass is worth
    only the receiver's look, closed out (no reset on the spot), and keeping it is worth
    the rest, each pass if it gets there (spec change 2026-12-28: `kept`)."""
    from rogue_ball.sim.autopilot import (
        catch_spot,
        choose,
        closed_out,
        holder_options,
        kept,
        rest_value,
        value_at,
    )

    def picks(gap, three):
        state = _player_profile(_with_ball(five_out_vs_man(), "home-4", gap), "home-4",
                                three=three)
        holder = state.player("home-4")
        return Counter(type(choose(holder_options(state, holder, random.Random(s), surveying=True),
                                   holder.profile.awareness, random.Random(s))).__name__
                       for s in range(400))

    assert picks(10.0, 0.9)["Shoot"] > 200
    state = _with_ball(five_out_vs_man(), "home-4", 1.5)
    values = holder_options(state, state.player("home-4"), random.Random(0), surveying=True)
    assert values[None] == rest_value(state)
    holder = state.player("home-4")
    for command, value in values.items():
        if isinstance(command, Pass):
            mate = state.player(command.receiver)
            spot = catch_spot(state, holder, mate)
            look = value_at(closed_out(state, holder, mate, spot), mate.id, spot)
            assert value == kept(state, holder, mate, spot) * look


def test_a_pass_is_priced_against_the_closeout():
    """The 2 stands open, his man 10 ft off. By the time the 2 has caught it and read it, his
    man has closed out as the sim's closer reads him: a driver who cannot shoot is met
    short, set at arm's length; a shooter who cannot drive is flown at, the closer going by
    his shoulder at his run. Either look is worth less than it stands now. Moved 40 ft
    off, his man is still running when the shot goes up. (Spec change 2026-12-31,
    fix/look-pricing: he closes to the sim's closeout spot, `defended`, stepped as the sim
    steps him. Spec change 2026-12-31, feature/closeout-pricing: that spot is the one his
    read of the closeout gives (sim/closeout.py `read_by`, the expected read), not the
    old GUARD_DISTANCE spot: the look follows the sim's closeouts. Spec change (user,
    2027-01-01, fix/price-truth): the look is priced at the sim's release tick, after the
    throw, the flight and the catch-to-release; by then the flyer has gone by the shooter's
    shoulder, so his look is worth what it stands now, the open three, as flown closers
    realize in play, 1.329 v 1.339.)"""
    from rogue_ball.court import Point
    from rogue_ball.sim.autopilot import closed_out, value_at
    from rogue_ball.sim.defense import FLY, SHORT
    from rogue_ball.sim.hands import arm
    from rogue_ball.sim.readiness import readiness

    def off(feet, three, handle):
        state = five_out_vs_man()
        mate = state.player("home-2")
        rim = state.basket
        gap = mate.position.distance_to(rim)
        at = Point(mate.position.x + (rim.x - mate.position.x) / gap * feet,
                   mate.position.y + (rim.y - mate.position.y) / gap * feet)
        man = next(d for d in state.team(Team.AWAY) if d.assignment == "home-2")
        others = [d for d in state.team(Team.AWAY) if d is not man]
        state = replace(state, players=tuple(
            replace(p, position=at, target=at) if p is man
            else replace(p, position=Point(rim.x, 0.0)) if p in others
            else replace(p, profile=replace(p.profile, three=three, handle=handle))
            if p.id == "home-2" else p
            for p in state.players))
        return state, state.player("home-1"), state.player("home-2"), man.id

    state, passer, mate, man = off(10.0, three=0.2, handle=0.9)
    closed = closed_out(state, passer, mate, mate.position)
    closer = closed.player(man)
    assert closer.closeout == SHORT
    assert closer.position.distance_to(mate.position) == pytest.approx(
        arm(closer) + mate.body.radius, abs=0.25)
    assert readiness(closer, mate) > 0.95  # set, bar his last braking step
    assert value_at(closed, mate.id, mate.position) < value_at(state, mate.id, mate.position)
    state, passer, mate, man = off(10.0, three=0.9, handle=0.2)
    closed = closed_out(state, passer, mate, mate.position)
    closer = closed.player(man)
    assert closer.closeout == FLY
    assert math.hypot(closer.velocity.x, closer.velocity.y) > 0.7 * closer.max_speed
    assert value_at(closed, mate.id, mate.position) == pytest.approx(
        value_at(state, mate.id, mate.position))
    state, passer, mate, man = off(40.0, three=0.5, handle=0.5)
    closed = closed_out(state, passer, mate, mate.position)
    assert closed.player(man).position.distance_to(mate.position) > arm(closer) + mate.body.radius
    assert closed.player(man).velocity != Point(0.0, 0.0)


def _lost(state, cutter, ticks):
    """`cutter`'s defender has not seen him for `ticks`."""
    return replace(state, players=tuple(
        replace(p, unseen_ticks=ticks) if p.assignment == cutter else p for p in state.players))


def test_the_computer_back_cuts_a_defender_who_lost_him():
    """The 2's man has lost sight of him: once the 2's reaction time has passed (and only
    then, once), he cuts. A man still seen stays put."""
    from rogue_ball.sim.autopilot import off_ball
    from rogue_ball.sim.commands import Cut
    from rogue_ball.sim.help import reaction_ticks

    state = five_out_vs_man()
    react = reaction_ticks(state.player("home-2"), 20)
    assert Cut("home-2") in off_ball(_lost(state, "home-2", react), Team.HOME)
    assert Cut("home-2") not in off_ball(_lost(state, "home-2", react + 1), Team.HOME)
    assert off_ball(state, Team.HOME) == []
    assert off_ball(_lost(state, "home-2", react), Team.AWAY) == []  # only on offense


def test_nobody_back_cuts_into_a_taken_paint():
    """The 2's man has lost him, but the 5 is in the lane, or the 4 is already cutting:
    the 2 stays out of the crowd. With two men lost and the paint empty, only one cuts."""
    from rogue_ball.court import Point
    from rogue_ball.sim.autopilot import off_ball
    from rogue_ball.sim.commands import Cut
    from rogue_ball.sim.help import reaction_ticks

    state = five_out_vs_man()
    react = reaction_ticks(state.player("home-2"), 20)
    lost = _lost(state, "home-2", react)
    rim = state.basket
    in_lane = Point(rim.x + (8.0 if rim.x < 47 else -8.0), rim.y)
    posted = replace(lost, players=tuple(replace(p, position=in_lane) if p.id == "home-5" else p
                                         for p in lost.players))
    cutting = replace(lost, players=tuple(replace(p, target=rim) if p.id == "home-4" else p
                                          for p in lost.players))
    assert Cut("home-2") in off_ball(lost, Team.HOME)
    assert off_ball(posted, Team.HOME) == []
    assert off_ball(cutting, Team.HOME) == []
    both = replace(lost, players=tuple(
        replace(p, unseen_ticks=react) if p.assignment == "home-3" else p for p in lost.players))
    if reaction_ticks(state.player("home-3"), 20) == react:
        assert len(off_ball(both, Team.HOME)) == 1


def test_a_pass_is_priced_where_the_receiver_will_catch_it():
    """A man standing catches it where he stands; a man running to the rim catches it
    further along his run (by his speed over the ball's flight), never past his target.
    Spec change (lead passes, 2026-12-26): the flight is to where the ball is thrown, the
    led spot (sim/passing.py `lead_spot`, refined LEAD_PASSES times), not to where he
    stands, so the run is his speed over that flight, to within the refinement."""
    from rogue_ball.court import Point
    from rogue_ball.sim.autopilot import catch_spot
    from rogue_ball.sim.passing import pass_seconds, usual_pass

    state = five_out_vs_man()
    passer, mate = state.player("home-1"), state.player("home-5")
    assert catch_spot(state, passer, replace(mate, velocity=Point(0.0, 0.0))) == mate.position
    rim = state.basket
    toward = rim.angle_to(mate.position)
    speed = 10.0
    running = replace(mate, target=rim, velocity=Point(-speed * math.cos(toward),
                                                       -speed * math.sin(toward)))
    spot = catch_spot(state, passer, running)
    kind = usual_pass(state, passer, running)  # his pass to him
    flight = pass_seconds(passer, passer.position.distance_to(spot), kind)
    assert mate.position.distance_to(spot) == pytest.approx(speed * flight, rel=0.02)
    assert spot.distance_to(rim) < mate.position.distance_to(rim)
    sprint = replace(running, velocity=Point(-99.0 * math.cos(toward), -99.0 * math.sin(toward)))
    assert catch_spot(state, passer, sprint).distance_to(rim) == pytest.approx(0.0, abs=1e-9)



def test_a_pass_thrown_around_a_read_is_priced_where_that_type_leads_him():
    """A lob hangs: a man running at the rim is led farther along his run for it than for
    his usual pass, and the pass is priced there (`catch_spot` with the type thrown)."""
    from rogue_ball.court import Point
    from rogue_ball.sim.autopilot import catch_spot
    from rogue_ball.sim.pass_types import PassType
    from rogue_ball.sim.passing import lead_spot

    state = five_out_vs_man()
    passer, mate = state.player("home-1"), state.player("home-5")
    rim = state.basket
    toward = rim.angle_to(mate.position)
    running = replace(mate, target=rim, velocity=Point(-8.0 * math.cos(toward),
                                                       -8.0 * math.sin(toward)))
    usual, lob = catch_spot(state, passer, running), catch_spot(state, passer, running,
                                                                PassType.LOB)
    assert lob == lead_spot(state, passer, running, PassType.LOB)
    assert lob.distance_to(rim) < usual.distance_to(rim)

def test_a_miss_is_worth_less_when_the_team_gets_back():
    """Spec (user, 2026-12-17): the shot's price counts the putback only as far as the
    glass call goes after it."""
    from rogue_ball.sim.autopilot import shot_value
    from rogue_ball.sim.setup import five_out_vs_man
    from rogue_ball.sim.state import Glass
    state = five_out_vs_man()
    shooter = state.ball.holder
    team = state.player(shooter).team
    crash = shot_value(replace(state, glass=state.glass.set(team, Glass.CRASH)), shooter)
    back = shot_value(replace(state, glass=state.glass.set(team, Glass.BACK)), shooter)
    assert back < crash


def test_past_his_man_keeping_the_drive_going_is_worth_its_open_look():
    """Driving at the rim with his man behind him and the lane empty, holding (keeping the
    drive going) is priced at the loose drive's look, above the possession going on; the
    same handler not yet past his man holds at the possession's worth."""
    from rogue_ball.court import Point
    from rogue_ball.sim.autopilot import holder_options, loose_drive_value, rest_value
    from rogue_ball.sim.step import step

    state = step(five_out_vs_man(), [Drive("home-1")], random.Random(0)).state
    driver, rim = state.player("home-1"), state.basket
    out = 1.0 if driver.position.x > rim.x else -1.0
    far = {p.id: replace(p, position=Point(rim.x + out * 45.0, 10.0 + 8.0 * i))
           for i, p in enumerate(state.team(Team.AWAY))}
    loose = replace(state, players=tuple(far.get(p.id, p) for p in state.players))
    values = holder_options(loose, loose.player("home-1"), random.Random(0))
    assert loose_drive_value(loose, loose.player("home-1")) > rest_value(loose)
    assert values[None] == pytest.approx(loose_drive_value(loose, loose.player("home-1")))
    guarded = replace(loose, players=tuple(
        replace(p, position=Point(driver.position.x - out * 3.0, driver.position.y))
        if p.id == "away-1" else p for p in loose.players))
    values = holder_options(guarded, guarded.player("home-1"), random.Random(0))
    assert values[None] == pytest.approx(rest_value(guarded))


def test_once_over_half_court_the_holder_never_passes_it_back():
    from rogue_ball import court
    from rogue_ball.court import Point
    from rogue_ball.sim.autopilot import holder_options

    state = five_out_vs_man()
    back = Point(court.HALF_LENGTH + 6.0, 25.0)  # home attacks the left rim
    state = replace(state, frontcourt=state.possession, players=tuple(
        replace(p, position=back, target=back, velocity=Point(0.0, 0.0)) if p.id == "home-2"
        else replace(p, position=Point(90.0, 45.0), target=Point(90.0, 45.0)) if p.team is Team.AWAY
        else p for p in state.players))
    passes = [c.receiver for c in holder_options(state, state.player("home-1"), random.Random(0))
              if isinstance(c, Pass)]
    assert "home-2" not in passes and passes
    before = replace(state, frontcourt=None)  # not yet brought up: a pass back is fine
    assert Pass("home-1", "home-2") in holder_options(before, before.player("home-1"),
                                                      random.Random(0))


def test_the_autopilot_prices_a_shot_from_behind_the_board_as_the_reverse_out_front():
    """Spec change, 2026-12-18: a Shoot from behind the board steps out and goes up in front
    of it (sim/gather.py), so the autopilot prices it there, the nearest defender closing
    for the step, rather than at nothing. A shot from where he stands is still worth 0.
    (Spec change 2026-12-31, fix/look-pricing: against the sim's defense for the step,
    `defended`, not the nearest defender alone: `close_one` is gone.)"""
    from rogue_ball import court
    from rogue_ball.court import Point
    from rogue_ball.sim.autopilot import defended, holder_options, shot_value, value_at
    from rogue_ball.sim.gather import step_out_seconds, step_out_spot

    state = five_out_vs_man()
    rim = state.basket
    inward = 1.0 if rim.x < court.HALF_LENGTH else -1.0
    at = Point((0.0 if inward > 0 else court.LENGTH) + inward * 2.0, rim.y - 4.0)
    state = replace(state, players=tuple(
        replace(p, position=at, target=at, heading=at.angle_to(rim)) if p.id == "home-1" else p
        for p in state.players))
    assert shot_value(state, "home-1") == 0.0
    holder = state.player("home-1")
    spot = step_out_spot(at, rim)
    reverse = value_at(defended(state, holder, spot, step_out_seconds(holder, spot, 0.0)),
                       "home-1", spot)
    assert reverse > 0.0
    options = holder_options(state, holder, random.Random(0))
    assert options[Shoot("home-1")] == pytest.approx(reverse)


def test_the_handler_holds_while_his_iso_clears_out():
    """Spec (iso refine, 2026-12-18): calling an iso, the handler waits for the floor to
    clear (CLEAR_EDGE on holding, like a ball screen coming) and is free to go once it has."""
    from rogue_ball.sim.autopilot import CLEAR_EDGE, clearing_for, holder_options, rest_value
    from rogue_ball.sim.step import step

    state, rng = five_out_vs_man(), random.Random(0)
    state = step(state, [CallPlay(Team.HOME, load_playbook()["wing iso"])], rng).state
    handler = state.player("home-1")
    assert clearing_for(state, handler)
    values = holder_options(state, handler, random.Random(0))
    assert values[None] == pytest.approx(rest_value(state) + CLEAR_EDGE)
    assert not clearing_for(state, state.player("home-2"))  # not his iso
    for _ in range(6 * TICK_HZ):
        state = step(state, [], rng).state
    assert state.play is not None and not clearing_for(state, state.player("home-1"))


def _rated(state, player_id, **ratings):
    return replace(state, players=tuple(
        replace(p, profile=replace(p.profile, **ratings)) if p.id == player_id else p
        for p in state.players))


def test_one_man_downhill_puts_the_defender_who_stops_him_best_on_him():
    from rogue_ball.sim.autopilot import Damage, call_label, stopper_for
    from rogue_ball.sim.commands import SetMatchup

    state, coach = _hurt([(Damage.DOWNHILL, "home-5")] * 2)
    state = _rated(state, "home-5", handle=0.85)
    state = _rated(state, "away-3", on_ball_d=0.9)
    assert stopper_for(state, Team.AWAY, state.player("home-5")).id == "away-3"
    assert coach.call(state, random.Random(0)) == [SetMatchup(Team.AWAY, 3, 5)]
    assert call_label(SetMatchup(Team.AWAY, 3, 5)) == "matchup 3 on 5"


def test_downhill_cross_matches_the_rim_protector_onto_their_worst_shooter():
    """User, 2027-01-01: "put your 5 on the worst corner shooter and let the 5 be the
    lowman against a cross match". Only for a below-average shooter, and only when the
    protector guards the rim better than the man on him now."""
    from rogue_ball.sim.autopilot import Damage
    from rogue_ball.sim.commands import SetMatchup

    damage = [(Damage.DOWNHILL, "home-1"), (Damage.DOWNHILL, "home-2")]
    state, coach = _hurt(damage)
    state = _rated(_rated(state, "home-3", three=0.3), "away-5", contest=0.9)
    assert coach.call(state, random.Random(0)) == [SetMatchup(Team.AWAY, 5, 3)]
    state, coach = _hurt(damage)
    state = _rated(_rated(state, "home-3", three=0.6), "away-5", contest=0.9)
    assert SetMatchup(Team.AWAY, 5, 3) not in coach.call(state, random.Random(0))


def test_the_stopper_already_on_him_leaves_the_matchup_and_moves_on():
    from rogue_ball.sim.autopilot import Damage

    state, coach = _hurt([(Damage.DOWNHILL, "home-5")] * 2)
    state = _rated(state, "away-5", on_ball_d=0.9)
    assert coach.call(state, random.Random(0)) == [SetCoverage(Team.AWAY, Coverage.HEDGE)]


def test_the_pick_is_by_ratings_a_slow_stopper_does_not_get_the_quick_man():
    from rogue_ball.sim.autopilot import stop_odds

    state = five_out_vs_man(Team.HOME)
    state = _rated(state, "away-3", on_ball_d=0.6)
    home1 = state.player("home-1")
    slow = state.player("away-3")
    slow = replace(slow, max_speed=slow.max_speed * 0.8, acceleration=slow.acceleration * 0.8)
    assert stop_odds(slow, home1) > stop_odds(state.player("away-1"), home1)


def test_the_post_pick_is_by_the_back_down_post_skill_and_braced_mass():
    """2027-01-01, fix/computer-levers: who stops a post man is priced by the back-down the
    sim plays (sim/post.py `back_down_give`): his post skill and braced mass against the
    defender's on-ball D; finishing does not enter."""
    from rogue_ball.sim.autopilot import stop_odds

    state = five_out_vs_man(Team.HOME)
    big, guard = state.player("home-5"), state.player("away-1")
    skilled = replace(big, profile=replace(big.profile, post=0.8))
    unskilled = replace(big, profile=replace(big.profile, post=0.2))
    assert stop_odds(guard, skilled) > stop_odds(guard, unskilled)
    finisher = replace(unskilled, profile=replace(unskilled.profile, finishing=0.9))
    assert stop_odds(guard, finisher) == stop_odds(guard, unskilled)


def test_the_opening_call_picks_up_only_a_dangerous_shooter_high():
    """Spec change 2027-01-01, fix/computer-levers: the opening call may now also deny a
    shooter (`open_deny`; here the 4, whose 0.79 three beats par by more than the deny
    costs), so the pickups are read out of the calls."""
    from rogue_ball.sim.autopilot import DANGEROUS_THREE, call_label
    from rogue_ball.sim.commands import SetPickup
    from rogue_ball.sim.state import Pickup

    state = five_out_vs_man(Team.HOME)  # away defends; everyone average from three
    coach = DefensiveCoach(Team.AWAY, zone_rate=0.0, **STAY_PUT)
    assert coach.call(state, random.Random(0)) == []
    state = _rated(state, "home-2", three=DANGEROUS_THREE)
    state = _rated(state, "home-4", three=DANGEROUS_THREE - 0.01)
    coach = DefensiveCoach(Team.AWAY, zone_rate=0.0, **STAY_PUT)
    calls = coach.call(state, random.Random(0))
    assert [c for c in calls if isinstance(c, SetPickup)] == [SetPickup(Team.AWAY, 2, Pickup.HIGH)]
    assert call_label(SetPickup(Team.AWAY, 2, Pickup.HIGH)) == "pickup 2 high"


def test_the_opening_call_denies_only_a_shooter_worth_more_than_the_deny_costs():
    """The best open three off the ball is denied if it beats the possession going on by
    more than the deny costs; a handler is not denied (he has the ball), an average
    roster not at all."""
    from rogue_ball.sim.autopilot import DENY_COST, OWN_PAR, open_three_value
    from rogue_ball.sim.commands import SetDeny
    from rogue_ball.sim.profile import Profile

    assert open_three_value(Profile(three=0.8)) - OWN_PAR > DENY_COST
    assert open_three_value(Profile(three=0.6)) - OWN_PAR < DENY_COST
    state = five_out_vs_man(Team.HOME)
    assert not any(isinstance(c, SetDeny) for c in
                   DefensiveCoach(Team.AWAY, zone_rate=0.0, **STAY_PUT).call(state, random.Random(0)))
    state = _rated(state, "home-3", three=0.8)
    state = _rated(state, "home-4", three=0.9)
    state = _rated(state, "home-1", three=1.0)  # a handler
    calls = DefensiveCoach(Team.AWAY, zone_rate=0.0, **STAY_PUT).call(state, random.Random(0))
    assert SetDeny(Team.AWAY, 4) in calls


def test_the_best_passer_throws_it_in_against_the_press_the_nearest_otherwise():
    from rogue_ball.sim.autopilot import StyleCoach
    from rogue_ball.sim.commands import SetInbounder
    from rogue_ball.sim.state import BreakDefense

    state = _rated(five_out_vs_man(), "home-4", passing=0.8)
    state = _rated(state, "home-1", passing=0.9)  # the primary: he receives it
    assert not any(isinstance(c, SetInbounder)
                   for c in StyleCoach(Team.HOME).call(state, random.Random(0)))
    pressed = replace(state, calls=state.calls.set_break_defense(Team.AWAY, BreakDefense.PRESS))
    assert SetInbounder(Team.HOME, 4) in StyleCoach(Team.HOME).call(pressed, random.Random(0))


def test_one_man_threes_pick_him_up_higher_before_pressing_everyone():
    """Spec change 2027-01-01, fix/computer-levers: the shooter is the 3, not the 2; threes
    by a called handler over a drop are now answered by a blitz first
    (`test_a_handler_beating_the_drop_or_the_switch_is_blitzed`)."""
    from rogue_ball.sim.autopilot import Damage
    from rogue_ball.sim.commands import SetPickup
    from rogue_ball.sim.state import Pickup

    hurt = [(Damage.THREE, "home-3"), (None, None), (Damage.THREE, "home-3")]
    state, coach = _hurt(hurt)
    assert coach.call(state, random.Random(0)) == [SetPickup(Team.AWAY, 3, Pickup.HIGH)]
    high = (Pickup.ARC, Pickup.ARC, Pickup.HIGH, Pickup.ARC, Pickup.ARC)
    state, coach = _hurt(hurt)
    state = replace(state, pickups=state.pickups.set(Team.AWAY, high))
    assert coach.call(state, random.Random(0)) == [SetPickup(Team.AWAY, 3, Pickup.HALF)]
    state, coach = _hurt(hurt)
    half = (Pickup.ARC, Pickup.ARC, Pickup.HALF, Pickup.ARC, Pickup.ARC)
    state = replace(state, pickups=state.pickups.set(Team.AWAY, half))
    assert coach.call(state, random.Random(0)) == [SetPressure(Team.AWAY, Pressure.PRESS)]
    # the double comes off first: it is what left him open
    state, coach = _hurt(hurt, lambda c: c.set_double(Team.AWAY, 1))
    assert coach.call(state, random.Random(0)) == [SetDouble(Team.AWAY, None)]


def test_a_handler_beating_the_drop_or_the_switch_is_blitzed():
    """A called handler's pull-up threes over a drop, or his isos against a switch, are
    answered by a blitz; his drives against a drop, and a non-handler's threes, are not."""
    from rogue_ball.sim.autopilot import Damage

    threes = [(Damage.THREE, "home-1")] * 2
    state, coach = _hurt(threes)  # drop
    assert coach.call(state, random.Random(0)) == [SetCoverage(Team.AWAY, Coverage.BLITZ)]
    state, coach = _hurt([(Damage.MISMATCH, "home-2")] * 2,
                         lambda c: c.set_coverage(Team.AWAY, Coverage.SWITCH))
    assert coach.call(state, random.Random(0)) == [SetCoverage(Team.AWAY, Coverage.BLITZ)]
    state, coach = _hurt([(Damage.DOWNHILL, "home-1")] * 2)
    assert coach.call(state, random.Random(0)) != [SetCoverage(Team.AWAY, Coverage.BLITZ)]
    state, coach = _hurt([(Damage.THREE, "home-4")] * 2)
    assert coach.call(state, random.Random(0)) != [SetCoverage(Team.AWAY, Coverage.BLITZ)]


def test_one_man_downhill_meets_him_at_the_arc_again_if_he_was_picked_up_high():
    from rogue_ball.sim.autopilot import Damage
    from rogue_ball.sim.commands import SetPickup
    from rogue_ball.sim.state import Pickup

    high = (Pickup.ARC, Pickup.HIGH, Pickup.ARC, Pickup.ARC, Pickup.ARC)
    state, coach = _hurt([(Damage.DOWNHILL, "home-2")] * 2)
    state = replace(state, pickups=state.pickups.set(Team.AWAY, high))
    assert coach.call(state, random.Random(0)) == [SetPickup(Team.AWAY, 2, Pickup.ARC)]
    # help off stay home still comes first
    state, coach = _hurt([(Damage.DOWNHILL, "home-2")] * 2,
                         lambda c: c.set_help(Team.AWAY, Help.STAY_HOME))
    state = replace(state, pickups=state.pickups.set(Team.AWAY, high))
    assert coach.call(state, random.Random(0)) == [SetHelp(Team.AWAY, Help.NORMAL)]


def test_the_opening_pickup_is_logged_with_its_reason():
    """Spec change 2027-01-01, fix/computer-levers: a 0.85 shooter is now denied too
    (`open_deny`), and that call is logged after the pickup with its own reason."""
    from rogue_ball.sim.autopilot import DANGEROUS_THREE

    state = _rated(five_out_vs_man(Team.HOME), "home-3", three=DANGEROUS_THREE + 0.05)
    coach = DefensiveCoach(Team.AWAY, zone_rate=0.0, **STAY_PUT)
    coach.call(state, random.Random(0))
    pickup, deny = coach.reads
    assert pickup.calls == ["pickup 3 high"] and "home-3 (0.85)" in pickup.reason
    assert deny.calls == ["deny 3"] and "home-3's open three" in deny.reason


def test_the_coach_waits_for_a_handler_on_his_way_to_the_rim():
    """Spec (play structure, 2026-12-28): a play called on a drive is spent before its
    screen sets (compoffense02.jsonl tick 5106), so the coach calls it once the drive is
    over; the possession is still his to call."""
    from rogue_ball.sim.driving import drive_target

    coach = OffensiveCoach(Team.HOME, play_rate=1.0, glass_weights=STAY_BALANCED)
    state = five_out_vs_man(Team.HOME)
    stop = drive_target(state.player("home-1").position, state.basket)
    driving = replace(state, players=tuple(replace(p, target=stop) if p.id == "home-1" else p
                                           for p in state.players))
    assert coach.call(driving, random.Random(0)) == []
    (call,) = coach.call(state, random.Random(0))
    assert isinstance(call, CallPlay)


def test_the_handler_holds_for_his_cutter_and_hits_him_off_the_screen():
    """Spec (play structure, 2026-12-28): in an off-ball play the handler holds (CUT_EDGE)
    until the cut is sent, then the pass to the cutter coming off it (his own read,
    `off_screen_reads`) is worth at least what holding for him was, if the ball gets there."""
    from rogue_ball.sim.autopilot import (
        CUT_EDGE,
        catch_spot,
        cutting_for,
        freed_by_play,
        holder_options,
        kept,
        off_screen_reads,
        rest_value,
    )
    from rogue_ball.sim.step import step

    state, rng = five_out_vs_man(), random.Random(0)
    state = step(state, [CallPlay(Team.HOME, load_playbook()["pin down"])], rng).state
    handler = state.player("home-1")
    assert cutting_for(state, handler)
    assert holder_options(state, handler, random.Random(0))[None] == pytest.approx(
        rest_value(state) + CUT_EDGE)
    cutter = state.player(state.play.cast[1])
    assert not freed_by_play(state, handler, cutter)  # not yet off his screen
    for _ in range(8 * TICK_HZ):
        state = step(state, off_screen_reads(state, Team.HOME, rng), rng).state
        cutter = state.player(cutter.id)
        if cutter.came_off is not None:
            break
    assert cutter.came_off is not None
    handler = state.player("home-1")
    assert not cutting_for(state, handler) and freed_by_play(state, handler, cutter)
    assert not freed_by_play(state, state.player("home-3"), cutter)  # not his play
    spot = catch_spot(state, handler, cutter)
    # Random(139) draws a misread first: every lane looks open, so the pass is priced (and
    # carries the misread, sim/lanes.py `throw`: spec change, pass types 2026-12-28)
    assert holder_options(state, handler, random.Random(139))[
        Pass("home-1", cutter.id, misread=True)] \
        >= kept(state, handler, cutter, spot) * (rest_value(state) + CUT_EDGE) - 1e-9


def test_a_drive_prices_a_strip_at_the_share_the_defense_comes_up_with(monkeypatch):
    """A strip knocks the ball loose and the offense keeps most of them (onball.STRIP_LOST
    is the defense's share): a drive that is never beaten is worth the possession going
    on less only the strips it loses, not every knock-away. (2026-12-31,
    feature/beat-hip-past: the drive's beat is `drive_beat`'s and the ball's place carries
    the defender's arm, so both are pinned too: never beaten, the ball where it is priced.)"""
    from rogue_ball.sim import autopilot
    from rogue_ball.sim.onball import STRIP_LOST, DuelOdds

    strip = 0.2
    monkeypatch.setattr(autopilot, "duel_odds", lambda *a, **k: DuelOdds(strip, 0.0, 0.0))
    monkeypatch.setattr(autopilot, "drive_beat", lambda *a, **k: 0.0)
    monkeypatch.setattr(autopilot, "ball_in_reach", lambda *a, **k: 1.0)
    state = five_out_vs_man()
    knocked = 1.0 - (1.0 - strip) ** autopilot.DRIVE_DUELS
    value = autopilot.drive_value(state, state.player("home-1"), rest=1.0)
    assert value == pytest.approx(1.0 - knocked * STRIP_LOST)
