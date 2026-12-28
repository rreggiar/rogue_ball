"""Replay a play log's shots against the current code: how would today's defense have met
the user's offense?

usage: rogue-ball-replay LOG [--seeds 16] [--lead 3.0] [--team home] [--zone rim]

For each shot `team` took in LOG (a game log the app wrote: a Roster record, the events,
a Snapshot every two ticks), rebuild the game from the Snapshot `lead` seconds before the
shot, or just after the shooter's catch if that is later (`rebuild`): every player's
ratings, body, position, target, assignment and velocity, the ball in the shooter's hands,
the three-second counts and paint clears the snapshots imply (`paint_counts`), and every
call both teams made so far. Then step the current sim to the logged shot tick, `seeds`
times, and shoot.

The shooter is on rails (`on_rails`): every snapshot puts him back where the log had him,
so his path is the user's, and only the defense is re-simulated. Run free, his duels came
out differently and took him elsewhere. The other team defends with its own coach; its
call changes are dropped, since the log's calls are replayed. The shooter's teammates run
to the targets they had at the start; screens, plays, holds, duels and the shot clock are
not rebuilt, so replays of shots off screens come out tighter than logged.

Per shot it prints the logged contest, the replay's mean contest, how many seeds reached the
shot (and how the rest ended), and how many drew help and how early. A replay of one log
against two versions of the code (`uv run --project <worktree> rogue-ball-replay ...`)
shows what a change does to the user's real possessions. Measured first on the help reads
(docs/working_plan.md, "The open question: help reads a penetrating handler").
"""

import argparse
import json
import logging
import random
from dataclasses import dataclass
from pathlib import Path
from statistics import mean

from rogue_ball import court
from rogue_ball.court import Point
from rogue_ball.fastcopy import replace
from rogue_ball.sim import commands as C
from rogue_ball.sim import three_seconds
from rogue_ball.sim.autopilot import Computer
from rogue_ball.sim.events import Helped, ShotTaken
from rogue_ball.sim.profile import Profile
from rogue_ball.sim.setup import five_out_vs_man
from rogue_ball.sim.state import (
    BallHeld,
    Body,
    Coverage,
    GameState,
    Glass,
    Help,
    Pace,
    Pickup,
    Pressure,
    Scheme,
    Team,
)
from rogue_ball.sim.step import TICK_HZ, step
from rogue_ball.snapshot import SNAPSHOT_EVERY

log = logging.getLogger(__name__)

MIN_WINDOW = 1.0  # seconds: a shot within this of the catch is a catch-and-finish: skipped
PER_SECOND = TICK_HZ / SNAPSHOT_EVERY  # snapshot gaps a second: positions to a velocity
PAINT_LOOKBACK = 2.0  # seconds before the start a cleared defender was in the lane

# each call event in the log, as the command that makes it
CALLS = {
    "AlignmentSet": lambda team, e: C.SetAlignment(team, e["name"]),
    "CoverageSet": lambda team, e: C.SetCoverage(team, Coverage(e["coverage"])),
    "GlassSet": lambda team, e: C.SetGlass(team, Glass(e["glass"])),
    "HelpSet": lambda team, e: C.SetHelp(team, Help(e["help"])),
    "PressureSet": lambda team, e: C.SetPressure(team, Pressure(e["pressure"])),
    "DefenseSet": lambda team, e: C.SetDefense(team, Scheme(e["scheme"])),
    "PaceSet": lambda team, e: C.SetPace(team, Pace(e["pace"])),
    "DenySet": lambda team, e: C.SetDeny(team, e["slot"]),
    "FoulSet": lambda team, e: C.SetFoul(team, e["on"], e["slot"]),
    "DoubleSet": lambda team, e: C.SetDouble(team, e["slot"]),
    "PickupSet": lambda team, e: C.SetPickup(team, e["slot"], Pickup(e["pickup"])),
    "TimeoutCalled": lambda team, e: C.CallTimeout(team, e["advance"]),
}


@dataclass(frozen=True)
class PlayLog:
    """What a replay needs from a game log, for one team's shots."""

    team: Team
    roster: dict  # player id -> {"body", "max_speed", "profile"}
    snapshots: dict[int, dict]  # tick -> Snapshot record
    shots: list[dict]  # the team's ShotTaken records
    catches: list[tuple[int, str]]  # (tick, receiver) of every PassCaught
    calls: list[tuple[int, C.Command]]  # (tick, command) of every call, both teams


@dataclass(frozen=True)
class Replayed:
    """One seed's replay of a shot."""

    shot: ShotTaken | None  # the shooter's shot, if the replay got to it
    help_lead: float | None  # seconds before the shot help first came, if it did
    ended: str  # how a replay that did not get to the shot ended: "" if it did


@dataclass(frozen=True)
class ShotReplay:
    """A logged shot and its replays over the seeds (none if it was skipped)."""

    logged: dict  # the ShotTaken record
    start: int  # the tick the replay starts from
    skipped: str  # why it was not replayed: "" if it was
    replays: tuple[Replayed, ...] = ()

    def contests(self) -> list[float]:
        return [r.shot.contest for r in self.replays if r.shot is not None]

    def helped(self) -> list[float]:
        return [r.help_lead for r in self.replays if r.help_lead is not None]


def read_log(path: Path, team: Team = Team.HOME) -> PlayLog:
    roster, snapshots, shots, catches, calls = None, {}, [], [], []
    with path.open() as f:
        for line in f:
            record = json.loads(line)
            kind = record["kind"]
            if kind == "Roster":
                roster = record["players"]
            elif kind == "Snapshot":
                snapshots[record["tick"]] = record
            elif kind == "ShotTaken" and record["shooter"].startswith(team.value):
                shots.append(record)
            elif kind == "PassCaught":
                catches.append((record["tick"], record["receiver"]))
            elif kind in CALLS and "team" in record:
                calls.append((record["tick"], CALLS[kind](Team(record["team"]), record)))
    if roster is None:
        raise ValueError(f"{path}: no Roster record; not a game log the app wrote")
    log.info("%s: %d snapshots, %d %s shots, %d calls", path, len(snapshots), len(shots),
             team.value, len(calls))
    return PlayLog(team, roster, snapshots, shots, catches, calls)


def last_catch(play: PlayLog, receiver: str, tick: int) -> int | None:
    return max((t for t, r in play.catches if r == receiver and t <= tick), default=None)


def start_tick(play: PlayLog, shot: dict, lead: float) -> tuple[int, str]:
    """Where a replay of `shot` starts, and why it is skipped ("" if it is not)."""
    caught = last_catch(play, shot["shooter"], shot["tick"])
    start = max(shot["tick"] - round(lead * TICK_HZ), (caught or 0) + SNAPSHOT_EVERY)
    start -= start % SNAPSHOT_EVERY
    if shot["tick"] - start < MIN_WINDOW * TICK_HZ:
        return start, "catch and finish"
    snap = play.snapshots.get(start)
    if snap is None or start - SNAPSHOT_EVERY not in play.snapshots:
        return start, "no snapshot"
    if snap["ball"][2] != "BallHeld" or snap["ball"][3] != shot["shooter"]:
        return start, "shooter not holding"
    return start, ""


def _row(snap: dict, player: str) -> list:
    return next(q for q in snap["players"] if q[0] == player)


def _velocity(now: list, before: list) -> Point:
    return Point((now[1] - before[1]) * PER_SECOND, (now[2] - before[2]) * PER_SECOND)


def rebuild(play: PlayLog, tick: int) -> GameState:
    """The game at the snapshot at `tick`, as far as the log tells it."""
    snap, before = play.snapshots[tick], play.snapshots[tick - SNAPSHOT_EVERY]
    base = five_out_vs_man(play.team)
    players = []
    for p in base.players:
        now, rated = _row(snap, p.id), play.roster[p.id]
        velocity = _velocity(now, _row(before, p.id))
        players.append(replace(
            p, profile=Profile(**rated["profile"]), body=Body(**rated["body"]),
            max_speed=rated["max_speed"], position=Point(now[1], now[2]),
            target=Point(now[3], now[4]), assignment=now[5], velocity=velocity,
            heading=velocity.angle_to(Point(0.0, 0.0)) if velocity != Point(0.0, 0.0)
            else p.heading))
    holder = snap["ball"][3]
    caught = last_catch(play, holder, tick)
    state = replace(base, players=tuple(players), tick=tick, transition=snap["transition"],
                    ball=BallHeld(holder, caught=caught))
    return paint_counts(state, play, holder, caught)


def paint_counts(state: GameState, play: PlayLog, holder: str, caught: int | None) -> GameState:
    """The three-second counts and paint clears the snapshots imply. A man's count starts
    at the first snapshot of his unbroken run in the lane this possession; a defender within
    arm's length of an offensive man is guarding him, which ends it. A defender running to
    a spot just off the lane's side, who was in the lane since the catch, has cleared on
    this look (`three_seconds.clear_the_paint`)."""
    look = (holder, caught)
    offense = play.snapshots[state.tick]["offense"]
    players = []
    for p in state.players:
        since, t = None, state.tick
        while t in play.snapshots and play.snapshots[t]["offense"] == offense:
            snap = play.snapshots[t]
            q = _row(snap, p.id)
            at = Point(q[1], q[2])
            guarding = p.team is not play.team and any(
                Point(m[1], m[2]).distance_to(at) <= three_seconds.ARMS_LENGTH
                for m in snap["players"] if m[0].startswith(play.team.value))
            if not three_seconds.in_lane(state, at) or guarding:
                break
            since, t = t, t - SNAPSHOT_EVERY
        cleared = None
        just_off = abs(p.target.y - state.basket.y) \
            <= court.LANE_WIDTH / 2 + three_seconds.STEP_OUT + 0.5
        if p.team is not play.team and just_off and not three_seconds.in_lane(state, p.target):
            back = range(state.tick - round(PAINT_LOOKBACK * TICK_HZ), state.tick, SNAPSHOT_EVERY)
            if any(three_seconds.in_lane(state, Point(*_row(play.snapshots[t], p.id)[1:3]))
                   for t in back if t in play.snapshots and (caught is None or t >= caught)):
                cleared = look
        players.append(replace(p, in_lane_since=since, cleared_on=cleared,
                               cleared_to=p.target.y if cleared else p.cleared_to))
    return replace(state, players=tuple(players))


def on_rails(state: GameState, play: PlayLog, player: str) -> GameState:
    """`player` where the log had him at this tick: position, target, velocity."""
    now = _row(play.snapshots[state.tick], player)
    velocity = _velocity(now, _row(play.snapshots[state.tick - SNAPSHOT_EVERY], player))
    return replace(state, players=tuple(
        replace(p, position=Point(now[1], now[2]), target=Point(now[3], now[4]),
                velocity=velocity, route=()) if p.id == player else p
        for p in state.players))


def replay_shot(play: PlayLog, logged: dict, start: int, seed: int) -> Replayed:
    """One replay of `logged` from `start`, with sim seed `seed`."""
    rng = random.Random(seed)
    state = rebuild(play, start)
    pending = [c for t, c in play.calls if t < start]
    defense = Computer(play.team.opponent)
    shooter = logged["shooter"]
    help_lead = None
    for tick in range(start + 1, logged["tick"] + 1):
        commands = pending + [C.Shoot(shooter)] if tick == logged["tick"] else pending
        pending = []
        commands += [c for c in defense.commands(state, rng)
                     if not type(c).__name__.startswith("Set")]
        result = step(state, commands, rng)
        state = result.state
        if state.tick < logged["tick"] and state.tick in play.snapshots:
            state = on_rails(state, play, shooter)
        for e in result.events:
            if isinstance(e, Helped) and help_lead is None:
                help_lead = (logged["tick"] - state.tick) / TICK_HZ
            if isinstance(e, ShotTaken) and e.shooter == shooter:
                return Replayed(e, help_lead, "")
        if not (isinstance(state.ball, BallHeld) and state.ball.holder == shooter):
            kinds = ",".join(e.kind for e in result.events
                             if e.kind not in ("Steered", "Tagged", "BoxedOut"))
            return Replayed(None, help_lead, f"{state.tick}:{kinds or type(state.ball).__name__}")
    return Replayed(None, help_lead, "no shot")


def replay_log(play: PlayLog, seeds: int, lead: float, zone: str | None = None) -> list[ShotReplay]:
    out = []
    for logged in play.shots:
        if zone is not None and logged["zone"] != zone:
            continue
        start, skipped = start_tick(play, logged, lead)
        if skipped:
            out.append(ShotReplay(logged, start, skipped))
            continue
        replays = tuple(replay_shot(play, logged, start, seed) for seed in range(seeds))
        out.append(ShotReplay(logged, start, "", replays))
        log.info("shot %d: %d/%d replays reached it", logged["tick"],
                 sum(r.shot is not None for r in replays), seeds)
    return out


def describe(row: ShotReplay, seeds: int) -> str:
    logged = row.logged
    head = f"{logged['tick']:6d} {logged['zone']:5s}"
    if row.skipped:
        return f"{head} skipped ({row.skipped})"
    contests, helped = row.contests(), row.helped()
    ended = sorted({r.ended for r in row.replays if r.ended})
    replayed = f"{mean(contests):5.1f}" if contests else "    -"
    return (f"{head} from {(logged['tick'] - row.start) / TICK_HZ:.1f}s  contest "
            f"{logged['contest']:5.1f} -> {replayed}  shots {len(contests)}/{seeds}  "
            f"help {len(helped)}/{seeds} lead {mean(helped) if helped else 0.0:.2f}s"
            + (f"  other: {', '.join(ended[:2])}" if ended else ""))


def summary(rows: list[ShotReplay], seeds: int) -> str:
    replayed = [r for r in rows if r.contests()]
    if not replayed:
        return "no shot replayed"
    contests = [mean(r.contests()) for r in replayed]
    return (f"replayed {len(replayed)} of {len(rows)} shots: mean contest "
            f"{mean(contests):.2f} ft (logged {mean(r.logged['contest'] for r in replayed):.2f}), "
            f"open >= 6 ft {sum(c >= 6.0 for c in contests)}, help share "
            f"{mean(len(r.helped()) / seeds for r in replayed):.2f}")


def main(argv: list[str] | None = None) -> None:
    parser = argparse.ArgumentParser(
        description="Replay a play log's shots against the current code.")
    parser.add_argument("log", type=Path, help="a game log the app wrote (--log)")
    parser.add_argument("--seeds", type=int, default=16, help="sim seeds per shot")
    parser.add_argument("--lead", type=float, default=3.0,
                        help="seconds before each shot to start, at most (not before the catch)")
    parser.add_argument("--team", type=Team, default=Team.HOME, help="whose shots (home, away)")
    parser.add_argument("--zone", default=None, help="only shots from this zone (rim, short, mid, three, corner3)")
    args = parser.parse_args(argv)
    logging.basicConfig(level=logging.INFO, format="%(levelname)s %(name)s: %(message)s")
    play = read_log(args.log, args.team)
    rows = replay_log(play, args.seeds, args.lead, args.zone)
    print(f"{args.log.name}: tick zone, logged contest -> replay mean, over {args.seeds} seeds")
    for row in rows:
        print(describe(row, args.seeds))
    print(summary(rows, args.seeds))


if __name__ == "__main__":
    main()
