import random
from collections import Counter
from concurrent.futures import ProcessPoolExecutor
from dataclasses import replace

import pytest

from rogue_ball import court
from rogue_ball.sim.autopilot import DefensiveCoach, OffensiveCoach, run_offense
from rogue_ball.sim.commands import SetGlass
from rogue_ball.sim.events import GlassSet
from rogue_ball.sim.glass import CRASH_DEPTH, FOLLOW_WITHIN, back_spot, send_to_glass
from rogue_ball.sim.setup import five_out_vs_man
from rogue_ball.sim.shooting import SHORT_WITHIN
from rogue_ball.sim.state import BallLoose, BallShot, Glass, GlassCalls, Team
from rogue_ball.sim.step import step

RIM = court.LEFT_RIM  # home attacks it


def shot_up(glass: Glass):
    """Home five-out with a three in the air and `glass` called."""
    state = five_out_vs_man()
    shooter = state.player("home-1")
    ball = BallShot("home-1", shooter.position, RIM, state.tick, state.tick + 20,
                    made=False, points=3)
    return replace(state, ball=ball, glass=GlassCalls(home=glass))


def by_distance(state):
    return sorted(state.team(Team.HOME), key=lambda p: p.position.distance_to(RIM))


def test_the_glass_call_is_a_team_call_that_lasts():
    result = step(five_out_vs_man(), [SetGlass(Team.AWAY, Glass.BACK)], random.Random(0))
    assert result.state.glass[Team.AWAY] is Glass.BACK
    assert result.state.glass[Team.HOME] is Glass.BALANCE
    assert result.events[0] == GlassSet(1, "away", "get back")


def test_crashers_head_in_and_safeties_get_back_on_the_release():
    state = shot_up(Glass.CRASH)  # the shooter, home-1, is the deepest man
    others = [p for p in by_distance(state) if p.id != "home-1"]
    sent = send_to_glass(state)
    for p in [state.player("home-1"), *others[:3]]:  # the shooter and the 3 nearest crash
        assert abs(sent.player(p.id).target.distance_to(RIM) - CRASH_DEPTH) < 1e-9
    assert sent.player(others[3].id).target == back_spot(Team.HOME, 0)


def _shooter_inside(glass: Glass, feet: float = 6.0):
    """shot_up, but home-1 has driven: he shoots from `feet`, nearest the rim."""
    state = shot_up(glass)
    at = court.Point(RIM.x + feet, RIM.y + 1.0)
    players = tuple(replace(p, position=at, target=at) if p.id == "home-1" else p
                    for p in state.players)
    return replace(state, players=players, ball=replace(state.ball, start=at))


def test_get_back_sends_the_shooter_back_even_from_under_the_rim():
    sent = send_to_glass(_shooter_inside(Glass.BACK))
    assert sent.player("home-1").target in {back_spot(Team.HOME, n) for n in range(4)}


def test_balance_leaves_a_shooter_under_the_rim_to_follow_his_shot():
    state = _shooter_inside(Glass.BALANCE)
    assert send_to_glass(state).player("home-1").target.distance_to(RIM) <= CRASH_DEPTH


@pytest.mark.parametrize("glass, chases", [(Glass.BACK, False), (Glass.CRASH, True)])
def test_the_shooter_chases_the_carom_only_if_the_call_says_so(glass, chases):
    state = _shooter_inside(glass)
    landing = court.Point(RIM.x + 8.0, RIM.y + 3.0)  # right by him
    state = replace(state, ball=BallLoose(RIM, landing, state.tick, state.tick + 10, "home-1"))
    after = step(state, [], random.Random(0)).state
    assert (after.player("home-1").target == landing) is chases


def test_get_back_sends_four_to_their_own_end_and_nobody_in():
    state = shot_up(Glass.BACK)
    sent = send_to_glass(state)
    own = court.RIGHT_RIM
    back = [p for p in sent.team(Team.HOME) if p.target.distance_to(own) < court.HALF_LENGTH]
    assert len(back) == 4
    assert all(p.target.distance_to(RIM) > CRASH_DEPTH for p in sent.team(Team.HOME))


def test_the_glass_waits_for_a_shot():
    state = replace(five_out_vs_man(), glass=GlassCalls(home=Glass.CRASH))
    assert send_to_glass(state) == state


def _boards_and_men_back(job: tuple[Glass, int]) -> tuple[Counter, list[int]]:
    """One 4-minute autopilot game with every team on `glass`: rebounds by offensive or
    not, and on each defensive board the shooting team's men behind the ball."""
    glass, seed = job
    boards, men_back = Counter(), []
    rng, state = random.Random(seed), five_out_vs_man()
    coaches = [*(DefensiveCoach(t) for t in Team),
               *(OffensiveCoach(t, glass_weights={glass: 1.0}) for t in Team)]
    for _ in range(4 * 60 * 20):
        cmds = [c for coach in coaches for c in coach.call(state, rng)]
        cmds += run_offense(state, rng, Team.HOME) + run_offense(state, rng, Team.AWAY)
        prev, result = state, step(state, cmds, rng)
        state = result.state
        for e in result.events:
            if e.kind != "Rebound":
                continue
            boards[e.offensive] += 1
            if not e.offensive:
                own = court.LEFT_RIM if prev.offense is Team.AWAY else court.RIGHT_RIM
                ball = state.player(e.player).position.distance_to(own)
                men_back.append(sum(p.position.distance_to(own) < ball
                                    for p in state.team(prev.offense)))
    return boards, men_back


@pytest.mark.slow
def test_crashing_wins_more_boards_and_leaves_fewer_back():
    """The trade, over autopilot games: offensive rebound share, and how many of the
    shooting team are behind the ball when the other team gets the board."""
    seen = {}
    with ProcessPoolExecutor() as pool:
        for glass in (Glass.CRASH, Glass.BACK):
            games = list(pool.map(_boards_and_men_back,
                                  [(glass, seed) for seed in range(12)]))  # 6 seeds swung men back by ±0.3
            boards = sum((b for b, _ in games), Counter())
            men_back = [m for _, back in games for m in back]
            seen[glass] = (boards[True] / (boards[True] + boards[False]),
                           sum(men_back) / len(men_back))
    # 36 seeds: +0.15 boards, -0.95 men back; the trade is smaller than in the half court
    # alone because break shots (autopilot attacks with numbers) leave the trailers back
    assert seen[Glass.CRASH][0] > seen[Glass.BACK][0] + 0.10
    assert seen[Glass.CRASH][1] < seen[Glass.BACK][1] - 0.5


def test_balance_sends_a_mid_range_shooter_back_even_from_nearest_the_rim():
    state = _shooter_inside(Glass.BALANCE, feet=16.0)  # still nearer than any teammate
    assert by_distance(state)[0].id == "home-1"
    assert send_to_glass(state).player("home-1").target in {back_spot(Team.HOME, n) for n in range(4)}


def test_a_mid_range_shooter_on_balance_leaves_the_carom_to_others():
    state = _shooter_inside(Glass.BALANCE, feet=16.0)
    landing = court.Point(RIM.x + 14.0, RIM.y + 3.0)  # right by him
    state = replace(state, ball=BallLoose(RIM, landing, state.tick, state.tick + 10, "home-1", 16.0))
    assert step(state, [], random.Random(0)).state.player("home-1").target != landing


def test_a_shooter_may_follow_only_a_short_shot_or_closer():
    assert FOLLOW_WITHIN == SHORT_WITHIN
