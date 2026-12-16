import json

from rogue_ball.sim.setup import five_out_vs_man, with_sampled_profiles
from rogue_ball.snapshot import roster, snapshot


def test_a_snapshot_records_every_player_and_the_ball_as_json():
    state = five_out_vs_man()
    record = json.loads(json.dumps(snapshot(state)))
    assert record["kind"] == "Snapshot" and record["tick"] == state.tick
    assert {row[0] for row in record["players"]} == {p.id for p in state.players}
    away_1 = next(row for row in record["players"] if row[0] == "away-1")
    assert away_1[5] == state.player("away-1").assignment
    x, y, kind, who = record["ball"]
    assert kind == type(state.ball).__name__
    assert (x, y) == (round(state.player(who).position.x, 1), round(state.player(who).position.y, 1)) \
        or kind != "BallHeld"


def test_the_roster_records_bodies_speed_and_ratings():
    import random
    state = with_sampled_profiles(five_out_vs_man(), random.Random(0))
    record = json.loads(json.dumps(roster(state)))
    p = state.players[0]
    assert record["players"][p.id]["body"]["height_in"] == p.body.height_in
    assert record["players"][p.id]["profile"]["awareness"] == p.profile.awareness
