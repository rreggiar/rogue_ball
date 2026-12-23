import random
from dataclasses import replace

from rogue_ball import court
from rogue_ball.court import Point
from rogue_ball.sim.commands import Pass, Shoot
from rogue_ball.sim.possession import change_possession, in_frontcourt, settled
from rogue_ball.sim.setup import BASKETS, FIVE_OUT, five_out_vs_man, spot_from_rim
from rogue_ball.sim.state import BallHeld, Score, Team
from rogue_ball.sim.step import DT, step

CONTACT_SLACK = 1.0  # feet: contact may push a player a little beyond his own stride


def test_change_possession_flips_the_ball_where_it_is():
    state = replace(five_out_vs_man(), tick=321, score=Score(home=7, away=4), possession=9)
    before = {p.id: p.position for p in state.players}
    nxt = change_possession(state, Team.AWAY, "away-3")
    assert (nxt.tick, nxt.score, nxt.possession) == (321, Score(7, 4), 10)
    assert nxt.offense is Team.AWAY and nxt.basket == court.RIGHT_RIM
    assert nxt.ball == BallHeld("away-3")
    assert all(p.position == before[p.id] for p in nxt.players)  # nobody teleports


def test_new_offense_heads_for_its_spots_and_new_defense_starts_the_break_without_men():
    """The new holder stands where he took it: his handler moves him (spec, 2026-12-23)."""
    nxt = change_possession(five_out_vs_man(), Team.AWAY, "away-1")
    spots = [spot_from_rim(BASKETS[Team.AWAY], d, a) for d, a in FIVE_OUT]
    for i in range(1, 6):
        attacker, defender = nxt.player(f"away-{i}"), nxt.player(f"home-{i}")
        spot = attacker.position if i == 1 else spots[i - 1]
        assert attacker.target == spot and attacker.assignment is None
        assert defender.assignment is None  # get_back deals the matchups


def test_frontcourt_and_settled():
    state = five_out_vs_man()  # home attacks the left rim, handler at the top
    assert settled(state) and in_frontcourt(state, state.player("home-1"))
    far = replace(state, players=tuple(replace(p, position=Point(80.0, 25.0))
                                       if p.id == "home-1" else p for p in state.players))
    assert not settled(far) and not in_frontcourt(far, far.player("home-1"))


def _max_stride(before, after):
    """Largest one-tick move, as a multiple of what the player's speed allows."""
    return max(a.position.distance_to(b.position) / (b.max_speed * DT + CONTACT_SLACK)
               for b, a in zip(before.players, after.players, strict=True))


def _play_on(state, rng, commands, ticks):
    """Run `ticks` steps; return the final state, every event and the worst stride."""
    events, worst = [], 0.0
    for _ in range(ticks):
        result = step(state, commands, rng)
        commands = []
        worst = max(worst, _max_stride(state, result.state))
        events.extend(result.events)
        state = result.state
    return state, events, worst


def test_nobody_teleports_across_a_make_and_the_new_offense_brings_it_up():
    for seed in range(20):
        state, rng = five_out_vs_man(), random.Random(seed)
        state = replace(state, players=tuple(replace(p, position=Point(7.0, 25.0))
                                             if p.id == "home-1" else p for p in state.players))
        # 12 s: the make, the drop through the net and the throw-in (~3.5 s), then the bring-up
        state, events, worst = _play_on(state, rng, [Shoot("home-1")], 12 * 20)
        if any(e.kind == "ShotMade" for e in events):
            break
    else:
        raise AssertionError("no make in 20 seeds")
    assert worst <= 1.0
    away = [p for p in state.team(Team.AWAY)]
    assert all(in_frontcourt(state, p) for p in away) or state.offense is Team.HOME


def test_nobody_teleports_across_a_steal():
    stolen, worst = False, 0.0
    for seed in range(20):  # skip passes to the far wing get read; some are stolen
        state, rng = five_out_vs_man(), random.Random(seed)
        _, events, w = _play_on(state, rng, [Pass("home-1", "home-4")], 60)
        worst = max(worst, w)
        stolen |= any(e.kind == "PassStolen" for e in events)
    assert stolen and worst <= 1.0
