import random
from dataclasses import replace

import pytest

from rogue_ball import court
from rogue_ball.court import Point
from rogue_ball.sim.commands import SetFoul
from rogue_ball.sim.common_fouls import in_bonus, reach
from rogue_ball.sim.events import CommandRejected, CommonFoul, FoulSet
from rogue_ball.sim.inbound import on_sideline
from rogue_ball.sim.periods import start_game
from rogue_ball.sim.setup import five_out_vs_man
from rogue_ball.sim.shot_clock import OREB_SECONDS
from rogue_ball.sim.state import (
    BallAtLine,
    BallDead,
    BallHeld,
    FoulCall,
    GameClock,
    Team,
    TeamFouls,
)
from rogue_ball.sim.step import TICK_HZ, step


def _move(state, pid, pos):
    return replace(state, players=tuple(replace(p, position=pos, target=pos) if p.id == pid
                                        else p for p in state.players))


def _held(feet_from_rim=24.0, defender_off=6.0, fouls=TeamFouls(), left_seconds=60.0):
    """home-1 holds `feet_from_rim` out in the 4th, away-1 `defender_off` feet goal side of
    him and the rest of the away team far off; away has called to foul."""
    s = start_game(five_out_vs_man(), TICK_HZ)
    rim = s.basket
    toward = 1.0 if rim.x < court.HALF_LENGTH else -1.0
    at = Point(rim.x + toward * feet_from_rim, rim.y)
    s = _move(s, "home-1", at)
    for i in range(2, 6):
        s = _move(s, f"away-{i}", Point(rim.x + toward * 2.0, 3.0 + 9 * i))
    s = _move(s, "away-1", Point(at.x - toward * defender_off, at.y))
    game = GameClock(4, int(left_seconds * TICK_HZ), Team.HOME, running=True)
    return replace(s, ball=BallHeld("home-1"), game=game, team_fouls=fouls,
                   fouls=s.fouls.set(Team.AWAY, FoulCall(True)),
                   shot_clock_ends=s.tick + 10 * TICK_HZ)


def _run(state, ticks):
    rng = random.Random(0)
    events = []
    for _ in range(ticks):
        result = step(state, [], rng)
        state = result.state
        events.extend(result.events)
        if any(isinstance(e, CommonFoul) for e in result.events):
            break
    return state, events


def test_the_call_is_set_and_a_bad_slot_rejected():
    s = five_out_vs_man()
    on = step(s, [SetFoul(Team.AWAY, True, 3)], random.Random(0))
    assert on.state.fouls[Team.AWAY] == FoulCall(True, 3)
    assert any(isinstance(e, FoulSet) and e.slot == 3 for e in on.events)
    bad = step(s, [SetFoul(Team.AWAY, True, 7)], random.Random(0))
    assert any(isinstance(e, CommandRejected) for e in bad.events)


def test_the_nearest_defender_runs_down_the_holder_and_fouls_him_in_reach():
    """Out of reach at first: he has to get there, the clock running meanwhile."""
    s = _held(defender_off=10.0)
    after, events = _run(s, 3 * TICK_HZ)
    fouls = [e for e in events if isinstance(e, CommonFoul)]
    assert fouls and fouls[0].defender == "away-1" and fouls[0].fouled == "home-1"
    assert after.game.left < s.game.left  # it took him time to get there
    assert not after.game.running  # the whistle stopped the clock
    assert after.team_fouls[Team.AWAY] == 1


def test_out_of_the_bonus_the_offense_inbounds_with_its_clock_held_over():
    """From the sideline nearest the foul, no nearer the baseline than the free-throw line
    extended (rule 12B). Spec change: it was under the rim."""
    s = _held()
    after, events = _run(s, 3 * TICK_HZ)
    assert isinstance(after.ball, BallDead) and after.offense is Team.HOME
    assert after.shot_clock_next == max(OREB_SECONDS, 10.0)
    (foul,) = [e for e in events if isinstance(e, CommonFoul)]
    spot = after.ball.spot
    assert on_sideline(spot) and (spot.y < 0.0) == (foul.y < court.WIDTH / 2)
    assert spot.x == pytest.approx(min(max(foul.x, 19.0), court.LENGTH - 19.0), abs=0.1)


def test_a_foul_in_the_backcourt_gives_a_fresh_clock():
    s = _held(feet_from_rim=60.0)
    after, _ = _run(s, 3 * TICK_HZ)
    assert isinstance(after.ball, BallDead) and after.shot_clock_next == 24.0
    assert after.ball.spot.distance_to(after.basket) > court.HALF_LENGTH  # his own end


def test_in_the_bonus_he_goes_to_the_line_for_two():
    s = _held(fouls=TeamFouls(away=4))
    after, events = _run(s, 3 * TICK_HZ)
    assert [e.shots for e in events if isinstance(e, CommonFoul)] == [2]
    assert isinstance(after.ball, BallAtLine) and after.ball.left == 2


def test_the_bonus_follows_rule_12b_v():
    """Spec change (2026-12-28): the last 2:00 scales to the quarter, the last 20 s of a
    two-minute one."""
    late = _held(left_seconds=15.0)
    assert not in_bonus(replace(late, game=replace(late.game, left=int(30 * TICK_HZ)),
                                team_fouls=TeamFouls(away_late=1, away=1)), Team.AWAY, TICK_HZ)
    assert not in_bonus(late, Team.AWAY, TICK_HZ)
    assert in_bonus(replace(late, team_fouls=TeamFouls(away_late=1, away=1)), Team.AWAY, TICK_HZ)
    early = replace(late, game=replace(late.game, left=int(300 * TICK_HZ)))
    assert not in_bonus(replace(early, team_fouls=TeamFouls(away=4 - 1)), Team.AWAY, TICK_HZ)
    assert in_bonus(replace(early, team_fouls=TeamFouls(away=4)), Team.AWAY, TICK_HZ)
    overtime = replace(early, game=replace(early.game, period=5))
    assert in_bonus(replace(overtime, team_fouls=TeamFouls(away=3)), Team.AWAY, TICK_HZ)


def test_a_slot_call_waits_for_that_man_to_have_it():
    s = _held(defender_off=1.0)
    s = replace(s, fouls=s.fouls.set(Team.AWAY, FoulCall(True, 2)))
    _, events = _run(s, TICK_HZ)
    assert not any(isinstance(e, CommonFoul) for e in events)


def test_no_foul_on_a_man_gathering_his_shot():
    s = _held(defender_off=1.0)
    s = replace(s, ball=replace(s.ball, shot_at=s.tick + 100))
    result = step(s, [], random.Random(0))
    assert not any(isinstance(e, CommonFoul) for e in result.events)


def test_reach_is_half_his_wingspan():
    p = five_out_vs_man().players[0]
    assert reach(p) == p.body.wingspan_in / 24.0


def test_team_fouls_clear_at_the_period():
    s = _held(fouls=TeamFouls(away=3, home=2))
    s = replace(s, game=GameClock(1, 1, Team.HOME, running=True),
                fouls=s.fouls.set(Team.AWAY, FoulCall()))
    after = step(s, [], random.Random(0)).state
    assert after.game.period == 2 and after.team_fouls == TeamFouls()
