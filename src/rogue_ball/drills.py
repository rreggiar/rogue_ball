"""Coverage drills: half-court trips against each pick-and-roll coverage, with bigs of
three qualities, so the user can feel how a coverage plays with the big who runs it.

DRILLS is every pair of the computer's screen coverage (drop, hedge, blitz) and the
quality of its big (bad, medium, great), coverage-major: 9 drills, and after the 9th the
sequence loops back to the 1st (the tally keeps counting). Each drill is one possession:
the user's team (HOME) has the ball with its point guard against a set man defense,
and runs whatever it likes. The first drill opens in DRILL_ALIGNMENT, mid screen left:
the 5 starts up top, so his walk to the screen, and the big's with him, is the same
every trip; after that the user's own alignment call carries. When the possession ends
(`GameState.possession` moves on: a make, a defensive rebound, a turnover, a violation)
the app waits RESET_SECONDS so the result shows, then loads the next drill.

The big is the defender of the user's 5, the screener in the ball-screen plays (role 5).
Only he changes between drills: both rosters are sampled once from the roster seed, and
each drill puts the drill's big over that roster's AWAY-5 (`drill_state`).

Big levels (BIG_LEVELS), one standard-normal score `z` per level, applied to the same
spreads the roster sampler uses (profile.RATING_SD, setup's athleticism and wingspan
spreads), so "bad" and "great" are about the 5th and 95th percentile of the league:

    level   z      DEFENDING ratings   max speed  accel        wingspan
    bad    -1.65   0.2525              13.5 ft/s  15.6 ft/s2   85.5 in
    medium  0.00   0.5                 14.5 ft/s  18.0 ft/s2   88.0 in
    great  +1.65   0.7475              15.5 ft/s  20.4 ft/s2   90.5 in

DEFENDING are the ratings that decide his part of a ball screen: awareness (reads,
reaction), on_ball_d (containing the handler), discipline (gambles), hands (strips in a
trap), motor (how often he attacks the ball) and rebounding (finishing the trip). His
offensive ratings stay as sampled. His height, weight and turn rate are the slot-5
archetype's (6'11.5", 252 lb) at every level: he is always a big.

The computer's coach is a `DrillCoach`: man, normal pressure, normal help, no double or
deny, and the drill's coverage, held for the whole drill. Defense still auto-switches a
screen whose matchups have crossed under any coverage but blitz (`defense.switches`).
"""

import random
from dataclasses import dataclass, field, replace

from rogue_ball.sim.autopilot import Computer
from rogue_ball.sim.commands import (
    Command,
    SetCoverage,
    SetDefense,
    SetDeny,
    SetDouble,
    SetHelp,
    SetPressure,
)
from rogue_ball.sim.defense import man_target
from rogue_ball.sim.events import Event, ShotMade, ShotTaken
from rogue_ball.sim.possession import slot_spot
from rogue_ball.sim.profile import AVERAGE, RATING_SD
from rogue_ball.sim.setup import (
    ARCHETYPES,
    BURST_ATHLETICISM,
    SPEED_ATHLETICISM,
    WINGSPAN_SD,
)
from rogue_ball.sim.state import (
    Coverage,
    DefenseCalls,
    GameState,
    Help,
    Player,
    Pressure,
    Scheme,
    Team,
)
from rogue_ball.sim.step import TICK_HZ

USER = Team.HOME  # the user's team, always on offense in a drill
COMPUTER = USER.opponent
BIG_SLOT = 5  # the screener in the ball-screen plays; the computer's big guards him
COVERAGES = (Coverage.DROP, Coverage.HEDGE, Coverage.BLITZ)
DEFENDING = ("awareness", "on_ball_d", "discipline", "hands", "motor", "rebounding")
DRILL_ALIGNMENT = "mid screen left"  # the first drill's set; the user may call another
OPEN_FROM = 8.0  # feet of contest: an open look (as in harness.py)
RESET_SECONDS = 1.5  # after the possession ends, before the next drill loads


@dataclass(frozen=True)
class BigLevel:
    name: str
    z: float  # standard-normal score on every DEFENDING rating and on athleticism and length


BIG_LEVELS = (BigLevel("bad", -1.65), BigLevel("medium", 0.0), BigLevel("great", 1.65))


@dataclass(frozen=True)
class Drill:
    coverage: Coverage
    big: BigLevel


DRILLS = tuple(Drill(c, b) for c in COVERAGES for b in BIG_LEVELS)


def drill_label(index: int) -> str:
    """'drill 4/9 - hedge - bad big' for DRILLS[index]."""
    d = DRILLS[index]
    return f"drill {index + 1}/{len(DRILLS)} - {d.coverage} - {d.big.name} big"


def big_at(player: Player, level: BigLevel) -> Player:
    """`player` remade as a slot-5 big of `level`: DEFENDING ratings, speed, burst and
    wingspan at `level.z`; the archetype's height, weight and turn rate."""
    kind, z = ARCHETYPES[BIG_SLOT], level.z
    rating = min(1.0, max(0.0, AVERAGE + RATING_SD * z))
    body = replace(kind.body, wingspan_in=kind.body.wingspan_in + WINGSPAN_SD * z)
    return replace(player, body=body, turn_rate=kind.turn_rate,
                   max_speed=kind.max_speed * (1 + SPEED_ATHLETICISM * z),
                   acceleration=kind.acceleration * (1 + BURST_ATHLETICISM * z),
                   profile=replace(player.profile, **{name: rating for name in DEFENDING}))


def drill_state(roster: GameState, drill: Drill, after: GameState | None = None) -> GameState:
    """A fresh half-court start for `drill`. `roster` is the opening state, five out
    against man with both rosters sampled (`five_out_vs_man`, then the samplers): every
    drill starts from its players, with the drill's big over the computer's 5 and the
    drill's calls on the computer.

    `after`: the state the drill follows. Its tick, score and possession count carry on,
    so the log and HUD keep counting, and so do the user's own calls (alignment, pace,
    glass, handlers, inbounder, his defense): his men start at his alignment's spots, the
    ball with his 1, each defender on his man (`man_target`)."""
    big = f"{COMPUTER}-{BIG_SLOT}"
    players = tuple(big_at(p, drill.big) if p.id == big else p for p in roster.players)
    state = replace(roster, players=players)
    if after is None:
        state = replace(state, alignment=state.alignment.set(USER, DRILL_ALIGNMENT))
    else:
        state = replace(state, tick=after.tick, score=after.score,
                        possession=after.possession + 1, calls=after.calls,
                        glass=after.glass, inbound=after.inbound, handlers=after.handlers,
                        alignment=after.alignment, pace=after.pace)
    state = _at_spots(state)
    return replace(state, calls=drill_calls(state.calls, drill.coverage))


def drill_calls(calls: DefenseCalls, coverage: Coverage) -> DefenseCalls:
    """`calls` with the computer in man, normal pressure and help, no double or deny,
    and `coverage` on screens."""
    return (calls.set(COMPUTER, Scheme.MAN).set_pressure(COMPUTER, Pressure.NORMAL)
            .set_coverage(COMPUTER, coverage).set_help(COMPUTER, Help.NORMAL)
            .set_double(COMPUTER, None).set_deny(COMPUTER, None))


def _at_spots(state: GameState) -> GameState:
    """The user's men standing at their alignment's spots, each defender on his man."""
    spots = {p.id: slot_spot(state, USER, int(p.id.split("-")[1])) for p in state.team(USER)}
    ball = spots[f"{USER}-1"]

    def place(p: Player) -> Player:
        if p.team is USER:
            spot = spots[p.id]
        else:
            spot = man_target(spots[p.assignment], ball, state.basket)
        return replace(p, position=spot, target=spot)
    return replace(state, players=tuple(place(p) for p in state.players))


@dataclass
class DrillCoach:
    """The computer's defensive coach in a drill: man, normal pressure, normal help, no
    double or deny, and `coverage`, held. He reads nothing; if a call is ever off the
    drill's, he puts it back."""

    team: Team
    coverage: Coverage

    def call(self, state: GameState, rng: random.Random) -> list[Command]:
        calls, me = state.calls, self.team
        wanted: list[tuple[object, object, Command]] = [
            (calls[me], Scheme.MAN, SetDefense(me, Scheme.MAN)),
            (calls.pressure(me), Pressure.NORMAL, SetPressure(me, Pressure.NORMAL)),
            (calls.coverage(me), self.coverage, SetCoverage(me, self.coverage)),
            (calls.help(me), Help.NORMAL, SetHelp(me, Help.NORMAL)),
            (calls.double(me), None, SetDouble(me, None)),
            (calls.deny(me), None, SetDeny(me, None)),
        ]
        return [cmd for have, want, cmd in wanted if have != want]


def drill_computer(drill: Drill) -> Computer:
    """The normal computer with a `DrillCoach` on defense: a fresh one each drill, so no
    read carries over."""
    return Computer(COMPUTER, defense=DrillCoach(COMPUTER, drill.coverage))


@dataclass
class Tally:
    """One drill's results over every time it has run."""

    runs: int = 0
    points: int = 0
    open: int = 0  # shots with the nearest defender at least OPEN_FROM feet away
    contested: int = 0

    def line(self) -> str:
        return (f"runs {self.runs}  pts {self.points}  "
                f"shots {self.open} open / {self.contested} contested")


@dataclass
class Drills:
    """Where the user is in DRILLS, and what each drill has given up so far.

    `watch` every step's events; when the drill's possession has ended and RESET_SECONDS
    have passed it returns True, and the caller loads `drill_state(roster, drills.drill,
    state)` after calling `advance`."""

    index: int = 0
    possession: int = 1  # the possession the current drill is played in
    ended_at: int | None = None  # tick the drill's possession ended
    tallies: list[Tally] = field(default_factory=lambda: [Tally() for _ in DRILLS])

    @property
    def drill(self) -> Drill:
        return DRILLS[self.index]

    def start(self, state: GameState) -> dict:
        """Mark `state` as the current drill's start; its record for the event log."""
        self.possession, self.ended_at = state.possession, None
        d = self.drill
        return {"kind": "DrillStarted", "tick": state.tick, "drill": self.index + 1,
                "of": len(DRILLS), "coverage": str(d.coverage), "big": d.big.name,
                "big_z": d.big.z, "possession": state.possession}

    def watch(self, state: GameState, events: list[Event]) -> bool:
        """Count the drill's shots and points; True once its possession is over and the
        reset delay has run."""
        tally = self.tallies[self.index]
        for e in events if self.ended_at is None else []:
            if isinstance(e, ShotTaken) and e.shooter.startswith(f"{USER}-"):
                if e.contest >= OPEN_FROM:
                    tally.open += 1
                else:
                    tally.contested += 1
            elif isinstance(e, ShotMade) and e.shooter.startswith(f"{USER}-"):
                tally.points += e.points
        if self.ended_at is None and state.possession != self.possession:
            self.ended_at = state.tick
            tally.runs += 1
        return (self.ended_at is not None
                and state.tick - self.ended_at >= round(RESET_SECONDS * TICK_HZ))

    def end_record(self, state: GameState) -> dict:
        """The finished drill's running tally, for the event log."""
        t = self.tallies[self.index]
        return {"kind": "DrillEnded", "tick": state.tick, "drill": self.index + 1,
                "coverage": str(self.drill.coverage), "big": self.drill.big.name,
                "runs": t.runs, "points": t.points, "open": t.open, "contested": t.contested}

    def advance(self) -> None:
        """On to the next drill; after the last, back to the first."""
        self.index = (self.index + 1) % len(DRILLS)

    def hud_lines(self) -> list[str]:
        """The drill and its tally, for the top of the coach panel."""
        return [drill_label(self.index), self.tallies[self.index].line()]
