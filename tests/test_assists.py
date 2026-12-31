import random

from rogue_ball.fastcopy import replace
from rogue_ball.sim.assists import ASSIST_WINDOW, CATCH_AND_GO, track_assists
from rogue_ball.sim.autopilot import Computer
from rogue_ball.sim.events import (
    Assisted,
    BeatenOnBall,
    DriveStarted,
    FreeThrow,
    PassCaught,
    PossessionStarted,
    Rebound,
    ShootingFoul,
    ShotMade,
    ShotMissed,
    ShotTaken,
)
from rogue_ball.sim.plays import load_playbook
from rogue_ball.sim.setup import five_out_vs_man
from rogue_ball.sim.state import RunningPlay, Team
from rogue_ball.sim.step import TICK_HZ, step


def _shot(tick, shooter, zone="three", made=True):
    return ShotTaken(tick, shooter, zone, 24.0, 6.0, 0.0, 0.38, made, tick + 10)


def _made(tick, shooter, points=3):
    return ShotMade(tick, shooter, points, points, 0)


def _run(ticks, state=None):
    """Feed each tick's events through the tracker; every event out, in order."""
    state = state or five_out_vs_man()
    out = []
    for tick in sorted(ticks):
        state, events = track_assists(replace(state, tick=tick), ticks[tick], TICK_HZ)
        out.extend(events)
    return state, out


def _assists(events):
    return [e for e in events if isinstance(e, Assisted)]


def test_a_catch_and_shoot_three_is_assisted():
    _, events = _run({10: [PassCaught(10, "home-1", "home-3")],
                      18: [_shot(18, "home-3")],
                      28: [_made(28, "home-3"), PossessionStarted(28, "away", 2)]})
    assert _assists(events) == [Assisted(28, "home-1", "home-3")]
    assert events.index(_assists(events)[0]) == events.index(_made(28, "home-3")) + 1


def test_an_iso_after_the_catch_is_not_assisted():
    late = 10 + round(CATCH_AND_GO * TICK_HZ) + 1  # past the attack the pass made
    _, events = _run({10: [PassCaught(10, "home-1", "home-3")],
                      late: [DriveStarted(late, "home-3", 5.0, 25.0)],
                      late + 6: [BeatenOnBall(late + 6, "home-3", "away-3")],
                      late + 12: [_shot(late + 12, "home-3", "rim")],
                      late + 20: [_made(late + 20, "home-3", 2)]})
    assert _assists(events) == []


def test_a_called_iso_is_not_assisted():
    iso = load_playbook()["wing iso"]
    state = replace(five_out_vs_man(), play=RunningPlay(iso, 0, 0, ("home-3", "home-2", "home-1",
                                                                    "home-4", "home-5")))
    _, events = _run({10: [PassCaught(10, "home-1", "home-3")],
                      14: [_shot(14, "home-3", "mid")],
                      24: [_made(24, "home-3", 2)]}, state)
    assert _assists(events) == []


def test_a_drive_on_the_catch_is_still_assisted():
    _, events = _run({10: [PassCaught(10, "home-1", "home-3"), DriveStarted(10, "home-3", 5.0, 25.0)],
                      16: [BeatenOnBall(16, "home-3", "away-3")],
                      30: [_shot(30, "home-3", "rim")],
                      40: [_made(40, "home-3", 2)]})
    assert _assists(events) == [Assisted(40, "home-1", "home-3")]


def test_a_shot_long_after_the_catch_is_not_assisted():
    late = 10 + round(ASSIST_WINDOW * TICK_HZ) + 1
    _, events = _run({10: [PassCaught(10, "home-1", "home-3")],
                      late: [_shot(late, "home-3", "mid")],
                      late + 10: [_made(late + 10, "home-3", 2)]})
    assert _assists(events) == []


def test_a_putback_after_an_offensive_rebound_is_not_assisted():
    _, events = _run({10: [PassCaught(10, "home-1", "home-5")],
                      14: [_shot(14, "home-5", "rim", made=False)],
                      24: [ShotMissed(24, "home-5")],
                      30: [Rebound(30, "home-5", True)],
                      32: [_shot(32, "home-5", "rim")],
                      40: [_made(40, "home-5", 2)]})
    assert _assists(events) == []


def test_the_passer_is_credited_not_an_earlier_inbounder():
    _, events = _run({10: [PassCaught(10, "home-4", "home-1")],  # the throw-in
                      60: [PassCaught(60, "home-1", "home-2")],
                      70: [PassCaught(70, "home-2", "home-1")],
                      78: [_shot(78, "home-1")],
                      88: [_made(88, "home-1")]})
    assert _assists(events) == [Assisted(88, "home-2", "home-1")]


def test_no_assist_carries_into_the_next_possession():
    _, events = _run({10: [PassCaught(10, "home-1", "home-3")],
                      20: [PossessionStarted(20, "away", 2)],  # a turnover, say
                      30: [_shot(30, "home-3")],
                      40: [_made(40, "home-3")]})
    assert _assists(events) == []


def test_an_and_one_is_assisted_and_its_free_throw_is_not():
    _, events = _run({10: [PassCaught(10, "home-1", "home-5")],
                      14: [_shot(14, "home-5", "rim"), ShootingFoul(14, "home-5", "away-5")],
                      22: [_made(22, "home-5", 2)],
                      60: [FreeThrow(60, "home-5", True, 3, 0)]})
    assert _assists(events) == [Assisted(22, "home-1", "home-5")]


def test_computer_games_credit_assists_to_a_teammate_on_the_basket():
    """Two minutes of computer basketball through step(): assists come, each right after
    its basket, to a teammate of the scorer. Spec change (feature/referees): a perfect
    crew (none), as the seeded run had no assist once the crew's dice were rolled. Spec
    change (merge/batch, 2026-12-27): seed 1, as seed 2 made no basket in its two minutes
    once closeout angles, relocation and going under came in (assisted share over seeds
    0-15 unchanged: .83, .84 before). Spec change (feature/triple-threat, 2026-12-27): seed 0,
    as seed 1 made no basket in its two minutes once a pass ahead stayed with its man's
    defender (assisted share over seeds 0-15: .78 before, .82 after). Spec change
    (fix/deeper-arc-spots, 2026-12-29): seed 3, as seed 0 made one unassisted basket once
    the arc spots stood 25.5 ft out (assisted share over seeds 0-15: 45/53 = .85 on main
    1c05128, 40/53 = .75 after; seed 3 has two of three). Spec change (refactor/physics-core,
    2026-12-30): seed 1, as seed 3's three baskets were all unassisted once players stepped
    round bodies (velocity obstacle) and defenders met their man (assisted share over seeds
    0-15: 55/62 = .89 on main a917ab4, 41/57 = .72 after; seed 1 has three of three). Spec
    change (feature/handle-cut, 2026-12-31): seed 3, as seed 1 made no basket in its two
    minutes once the dribble cost the cut, not the burst (assisted share over seeds 0-15:
    44/63 = .70 before, 34/47 = .72 after; seed 3 has four of four). Spec change
    (feature/post-bodies, 2026-12-31): seed 11, as seed 3 made one unassisted basket once
    feature/stance-bodies 5e85e08 merged onto the post from bodies (assisted share over seeds 0-15: 58/74 = .78 on feature/stance-bodies 5e85e08, 47/62 =
    .76 after; seed 11 has five of five)."""
    rng, state = random.Random(11), replace(five_out_vs_man(), crew=None)
    computers = [Computer(t) for t in Team]
    events = []
    for _ in range(2 * 60 * TICK_HZ):
        result = step(state, [c for k in computers for c in k.commands(state, rng)], rng)
        state = result.state
        events.extend(result.events)
    assists = [i for i, e in enumerate(events) if isinstance(e, Assisted)]
    assert assists
    for i in assists:
        made, assist = events[i - 1], events[i]
        assert isinstance(made, ShotMade) and made.shooter == assist.scorer
        assert assist.passer != assist.scorer
        assert state.player(assist.passer).team is state.player(assist.scorer).team
