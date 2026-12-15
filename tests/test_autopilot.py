import random
from collections import Counter

from rogue_ball.sim.autopilot import MISREAD_CHANCE, DefensiveCoach, OffensiveCoach, run_offense
from rogue_ball.sim.commands import CallPlay, SetCoverage, SetDefense, SetGlass, SetPressure
from rogue_ball.sim.plays import load_playbook
from rogue_ball.sim.possession import change_possession
from rogue_ball.sim.setup import five_out_vs_man
from rogue_ball.sim.state import Coverage, Glass, Pressure, Team


def test_coach_calls_once_per_own_defensive_possession():
    coach = DefensiveCoach(Team.AWAY, zone_rate=1.0)
    rng = random.Random(0)
    state = five_out_vs_man(Team.HOME)  # away defends
    assert coach.call(state, rng) == [SetDefense(Team.AWAY, "2-3 zone")]
    assert coach.call(state, rng) == []  # same possession: no second call


def test_coach_is_quiet_on_offense_and_skips_unchanged_calls():
    rng = random.Random(0)
    assert DefensiveCoach(Team.HOME, zone_rate=1.0).call(five_out_vs_man(Team.HOME), rng) == []
    man_coach = DefensiveCoach(Team.AWAY, zone_rate=0.0)
    state = five_out_vs_man(Team.HOME)
    assert man_coach.call(state, rng) == []  # already in man
    later = change_possession(change_possession(state, Team.AWAY, "away-1"), Team.HOME, "home-1")
    assert man_coach.call(later, rng) == []
    assert man_coach.last_possession == later.possession


def test_autopilot_mostly_avoids_read_lanes():
    state, picks = five_out_vs_man(), Counter()
    for seed in range(400):
        (cmd,) = run_offense(state, random.Random(seed), Team.HOME, shoot_chance=0.0)
        picks[cmd.receiver] += 1
    skips = picks["home-4"] + picks["home-5"]  # read by the sagging wings from the top
    assert 0 < skips / 400 <= MISREAD_CHANCE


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
    who = getattr(cmd, "passer", None) or getattr(cmd, "shooter", None) or cmd.player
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
    assert {"Pass", "Shoot", "CallPlay", "SetDefense"} <= set(kinds)
