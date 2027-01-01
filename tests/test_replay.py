"""The replay tool (rogue_ball/replay.py) on a real game log: two minutes of computer
basketball with sampled rosters, written the way the app writes one (a Roster record, the
events, a Snapshot every two ticks)."""

import json
import random

import pytest

from rogue_ball import replay
from rogue_ball.court import Point
from rogue_ball.sim.autopilot import Computer
from rogue_ball.sim.events import EventLog
from rogue_ball.sim.setup import five_out_vs_man, with_sampled_bodies, with_sampled_profiles
from rogue_ball.sim.state import Team
from rogue_ball.sim.step import TICK_HZ, step
from rogue_ball.snapshot import SNAPSHOT_EVERY, roster, snapshot


@pytest.fixture(scope="module")
def game_log(tmp_path_factory):
    """Seed 19: its home shots include ones after a held ball, not off a catch-and-finish,
    so they can be replayed. The seed is only a game with replayable shots in it, and
    which seeds have them moves with the sim (seed 3's had none once defenders met a pass
    at its catch, sim/defense.py `read_man`; seed 1's had none once throw-ins came from
    the sideline, sim/inbound.py; seed 2's had none once the foot-line rules moved the
    spots, feature/foot-line-rules: of seeds 1-12, 5, 7 and 9 have two; seed 5's had none
    once jobs were run at a run, feature/pace-and-sprint; seed 7's had none once help
    loaded only as the ball came up, fix/backcourt-help-sag: of seeds 1-12 only 10 has two; seed 10's had none
    stacked on feature/ball-bounce: of seeds 1-24, 16 has four, 21 and 22 three; seed 16's had
    none with the catch read, fix/catch-and-swing-priced: of seeds 1-24, 7, 8, 15 and 17 have
    two; seed 7's had one from the deeper arc spots, fix/deeper-arc-spots: of seeds 1-24, 3,
    5, 6 and 24 have two; seed 3's had none once a beaten defender braked on his run instead
    of freezing and strips went with where the ball is, refactor/onball-as-bodies: of seeds
    1-24 only 21 has two; seed 21's home made no call once the dribble cost the cut, not the
    burst, feature/handle-cut, 2026-12-31: of seeds 1-24, 2, 7 and 20 have three, 3, 18 and
    22 two; seed 2's had none once fouls came from contact, feature/contact-fouls,
    2026-12-31: of seeds 1-24, 4 and 19 have two; seed 4's had one once the boards,
    gather and fouls merged on stance bodies, 2026-12-31: of seeds 1-24, 6 has three, 3
    and 7 two; seed 6's had none once a look was priced at the sim's release and the
    drive's beat by its duel, fix/beat-by-duel, user, 2027-01-01: of seeds 1-24, 1, 4 and
    24 have three, 9, 15, 18, 20 and 21 two; seed 1's had none once the low man was implied
    and help left on the read, feature/low-man-help, user, 2027-01-01: of seeds 1-24, 7 has
    three, 3, 4, 6, 15, 22 and 23 two; seed 7's had none once the pars were refit on the
    defense batch, integrate/defense-batch, 2027-01-01: of seeds 1-24, 19 has three, 5, 6
    and 13 two)."""
    path = tmp_path_factory.mktemp("replay") / "game.jsonl"
    rng, roster_rng = random.Random(19), random.Random(19)
    state = with_sampled_bodies(with_sampled_profiles(five_out_vs_man(), roster_rng), roster_rng)
    computers = [Computer(t) for t in Team]
    with path.open("w") as f:
        events = EventLog(f)
        f.write(json.dumps(roster(state)) + "\n")
        for _ in range(2 * 60 * TICK_HZ):
            result = step(state, [c for k in computers for c in k.commands(state, rng)], rng)
            state = result.state
            events.write([r for k in computers for r in k.take_reads()])
            events.write(result.events)
            if state.tick % SNAPSHOT_EVERY == 0:
                f.write(json.dumps(snapshot(state)) + "\n")
    return path


def replayable(play):
    """The shots with a clean start, and where they start."""
    starts = [(shot, replay.start_tick(play, shot, 3.0)) for shot in play.shots]
    return [(shot, start) for shot, (start, skipped) in starts if not skipped]


def test_the_log_is_read_for_one_teams_shots_and_both_teams_calls(game_log):
    play = replay.read_log(game_log, Team.HOME)
    assert play.shots and all(s["shooter"].startswith("home") for s in play.shots)
    assert set(play.roster) == {p.id for p in five_out_vs_man().players}
    assert {c.team for _, c in play.calls} == set(Team)


def test_a_rebuilt_game_stands_where_the_log_had_it(game_log):
    play = replay.read_log(game_log, Team.HOME)
    shot, start = replayable(play)[0]
    state = replay.rebuild(play, start)
    assert snapshot(state)["players"] == play.snapshots[start]["players"]
    assert state.ball.holder == shot["shooter"]
    assert state.player(shot["shooter"]).profile.__dict__ \
        == play.roster[shot["shooter"]]["profile"]


def test_the_same_code_replays_the_logs_shots_from_the_shooters_path(game_log):
    """Replayed on the code that wrote the log, the shooter on rails gets to his shot in
    most replays, from the spot the log had him: his final step toward the rim
    (`shooting.release_spot`) only brings it closer, and how far depends on the defense,
    which is re-run."""
    play = replay.read_log(game_log, Team.HOME)
    rows = [replay.ShotReplay(shot, start, "",
                              tuple(replay.replay_shot(play, shot, start, s) for s in range(4)))
            for shot, start in replayable(play)]
    assert rows
    reached = [r.shot for row in rows for r in row.replays if r.shot is not None]
    assert len(reached) >= len(rows) * 4 / 2
    for row in rows:
        basket = replay.rebuild(play, row.start).basket
        for r in row.replays:
            if r.shot is not None:
                assert r.shot.shooter == row.logged["shooter"]
                before = max(t for t in play.snapshots if t < row.logged["tick"])
                last = replay._row(play.snapshots[before], row.logged["shooter"])
                stood = Point(last[1], last[2]).distance_to(basket)
                run = play.roster[row.logged["shooter"]]["max_speed"] * SNAPSHOT_EVERY / TICK_HZ
                assert r.shot.distance <= stood + run  # his run since the snapshot


def test_a_log_without_a_roster_is_refused(tmp_path):
    path = tmp_path / "events.jsonl"
    path.write_text(json.dumps({"kind": "PassCaught", "tick": 3, "passer": "home-1",
                                "receiver": "home-2"}) + "\n")
    with pytest.raises(ValueError, match="no Roster"):
        replay.read_log(path)


def test_the_command_line_prints_a_line_a_shot_and_a_summary(game_log, capsys):
    replay.main([str(game_log), "--seeds", "2"])
    lines = capsys.readouterr().out.strip().splitlines()
    play = replay.read_log(game_log, Team.HOME)
    assert len(lines) == len(play.shots) + 2
    assert lines[-1].startswith("replayed ")
