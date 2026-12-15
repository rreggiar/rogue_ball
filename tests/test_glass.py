import random
from collections import Counter
from concurrent.futures import ProcessPoolExecutor
from dataclasses import replace

import pytest

from rogue_ball import court
from rogue_ball.sim.autopilot import DefensiveCoach, OffensiveCoach, run_offense
from rogue_ball.sim.commands import SetGlass
from rogue_ball.sim.events import GlassSet
from rogue_ball.sim.glass import CRASH_DEPTH, back_spot, send_to_glass
from rogue_ball.sim.setup import five_out_vs_man
from rogue_ball.sim.state import BallShot, Glass, GlassCalls, Team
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
    state = shot_up(Glass.CRASH)
    ranked = by_distance(state)
    sent = send_to_glass(state)
    for p in ranked[:4]:  # the four nearest crash to CRASH_DEPTH from the rim
        assert abs(sent.player(p.id).target.distance_to(RIM) - CRASH_DEPTH) < 1e-9
    assert sent.player(ranked[4].id).target == back_spot(Team.HOME, 0)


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
