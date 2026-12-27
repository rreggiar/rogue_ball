"""Positions in the game log: a `Snapshot` record every SNAPSHOT_EVERY ticks, written by the
app between the events, so a playtest log can be replayed spatially (where everyone
stood, who guarded whom, where each was going), not just read as a list of events.

One JSON line: {"kind": "Snapshot", "tick", "offense", "transition", "ball": [x, y, state,
player], "players": [[id, x, y, target_x, target_y, assignment], ...], "refs": [[id, role,
x, y, heading], ...]}. Feet, one decimal; heading in radians, two. "refs" is there only with
a crew on the floor (sim/referees.py): logs from before it, and games without one, lack it.
`state` is the ball's class name (BallHeld, BallInFlight, ...); `player` is its holder,
receiver, shooter or inbounder, if it has one. A `Roster` record at the start gives each
player's body, top speed and ratings, for reading matchups.
"""

from dataclasses import asdict

from rogue_ball.sim.state import GameState, ball_position

SNAPSHOT_EVERY = 2  # ticks: 10 a second at 20 Hz, about 3 MB for a 12-minute game


def _r(v: float) -> float:
    return round(v, 1)


def snapshot(state: GameState) -> dict:
    """The record for `state`."""
    ball = state.ball
    who = next((getattr(ball, k) for k in ("holder", "receiver", "shooter", "inbounder")
                if hasattr(ball, k)), None)
    at = ball_position(state)
    record = {"kind": "Snapshot", "tick": state.tick, "offense": str(state.offense),
              "transition": state.transition,
              "ball": [_r(at.x), _r(at.y), type(ball).__name__, who],
              "players": [[p.id, _r(p.position.x), _r(p.position.y), _r(p.target.x),
                           _r(p.target.y), p.assignment] for p in state.players]}
    if state.crew is not None:
        record["refs"] = [[r.id, str(r.role), _r(r.position.x), _r(r.position.y),
                           round(r.heading, 2)] for r in state.crew.refs]
    return record


def roster(state: GameState) -> dict:
    """Every player's body, top speed and profile ratings."""
    return {"kind": "Roster", "tick": state.tick,
            "players": {p.id: {"body": asdict(p.body), "max_speed": _r(p.max_speed),
                               "profile": asdict(p.profile)} for p in state.players}}
