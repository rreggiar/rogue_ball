"""Act bench: dose-response of one rating on one defensive act, measured where it happens.

Game-level results are dominated by possession noise, so they cannot say whether a rating
does what it should. The bench isolates an act instead: everyone average (profile.AVERAGE,
slot archetype bodies), ONE trait on ONE player set to a level (`Dose`), many short reps
of one scene played through `step` with the sim's own commands, and the act's own result.

Levels (LEVELS): skill and mental ratings at 0.2 / 0.5 / 0.8; physical traits at
z = -1.65 / 0 / +1.65 of the sampler's spreads, as drills.BIG_LEVELS sets them (speed and
acceleration by setup's athleticism shares, wingspan by WINGSPAN_SD, weight by WEIGHT_SD).

Acts:

- containment (`drive_rep`): five out against man, the 1 drives from the top at his
  defender. Ends at the first strip, beat or pickup by any defender, the rim, or
  DRIVE_LIMIT. Measures the outcome, where it ended, and the ground he gained toward the
  rim per second while contained: his defender on the ball (`onball.ball_defender`), in
  front of him, the bodies holding him in (sim/hips.py).
- screen navigation (`screen_rep`): the drill set ("mid screen left", drop), the high pick
  and roll called; the 1's defender fights over. The handler drives off the screen as it
  is set (the user's key) and stops once past it, or keeps driving at the rim. Measures how long the screen held the guard, the
  handler-guard separation at SEPARATION_AT seconds after the screen is used, and how long
  the guard takes to get back in front (`defense.guard_back`).
- closeout (`closeout_rep`): five out, the 2's defender starts CLOSEOUT_OFF feet off him
  toward the rim; the 1 passes to the 2, who shoots on the catch (gather) or drives it.
  Measures the closer's distance, effective contest and readiness at release, or how the
  drive against him ends.

Every rep is seeded: the same seed gives the same rep, and the same seeds across levels
give common random numbers, so the levels differ by the dose, not the draw.
"""

import math
import random
import statistics
from dataclasses import dataclass, fields

from rogue_ball.court import Point
from rogue_ball.drills import BIG_LEVELS, DEFENSES, Drill, drill_state
from rogue_ball.fastcopy import replace
from rogue_ball.sim.commands import CallPlay, Drive, Pass, Shoot, Steer
from rogue_ball.sim.defense import guard_back
from rogue_ball.sim.events import (
    BeatenOnBall,
    KnockedLoose,
    PassCaught,
    PassStolen,
    PickedUp,
    PlayBroken,
    PlayStepped,
    Screened,
    ScreenSet,
    ShotTaken,
)
from rogue_ball.sim.onball import ball_defender
from rogue_ball.sim.plays import load_playbook
from rogue_ball.sim.profile import Profile
from rogue_ball.sim.readiness import readiness
from rogue_ball.sim.screens import blocks
from rogue_ball.sim.setup import (
    BURST_ATHLETICISM,
    SPEED_ATHLETICISM,
    WEIGHT_SD,
    WINGSPAN_SD,
    five_out_vs_man,
)
from rogue_ball.sim.shooting import contest_distance
from rogue_ball.sim.state import BallHeld, GameState, Player
from rogue_ball.sim.step import TICK_HZ, step

LEVELS = ("low", "avg", "high")
RATING_AT = {"low": 0.2, "avg": 0.5, "high": 0.8}
Z_AT = {"low": -1.65, "avg": 0.0, "high": 1.65}  # physical traits, as drills.BIG_LEVELS
PHYSICAL = ("speed", "acceleration", "wingspan", "weight")
RATINGS = tuple(f.name for f in fields(Profile))

DRIVE_LIMIT = 8.0  # seconds a drive rep may run
AT_RIM = 4.0  # feet from the rim: the drive got there (drives stop at 3, driving.DRIVE_STOP)
SCREEN_LIMIT = 8.0  # seconds for the screen to be set and used
SEPARATION_AT = (0.5, 1.0, 1.5)  # seconds after the screen is used
RECOVER_LIMIT = 3.0  # seconds after the use to watch for the guard getting back in front
CLOSEOUT_OFF = 12.0  # feet the closer starts off his man, toward the rim
CLOSEOUT_LIMIT = 4.0  # seconds from the pass for the shot, or the drive, to resolve


@dataclass(frozen=True)
class Dose:
    """`trait` of the scene's player `role` at `level` (one of LEVELS)."""

    role: str
    trait: str
    level: str = "avg"

    def __post_init__(self) -> None:
        if self.trait not in RATINGS + PHYSICAL:
            raise ValueError(f"unknown trait {self.trait!r}")
        if self.level not in LEVELS:
            raise ValueError(f"unknown level {self.level!r}")


def dosed(player: Player, trait: str, level: str) -> Player:
    """`player` with `trait` at `level`; every other trait as he is."""
    if trait in RATINGS:
        return replace(player, profile=replace(player.profile, **{trait: RATING_AT[level]}))
    z = Z_AT[level]
    if trait == "speed":
        return replace(player, max_speed=player.max_speed * (1 + SPEED_ATHLETICISM * z))
    if trait == "acceleration":
        return replace(player, acceleration=player.acceleration * (1 + BURST_ATHLETICISM * z))
    if trait == "wingspan":
        return replace(player, body=replace(player.body,
                                            wingspan_in=player.body.wingspan_in + WINGSPAN_SD * z))
    return replace(player, body=replace(player.body,
                                        weight_lb=player.body.weight_lb + WEIGHT_SD * z))


def _with(state: GameState, player: Player) -> GameState:
    return replace(state, players=tuple(player if p.id == player.id else p
                                        for p in state.players))


def _apply(state: GameState, roles: dict[str, str], dose: Dose) -> GameState:
    pid = roles[dose.role]
    return _with(state, dosed(state.player(pid), dose.trait, dose.level))


# --- containment -------------------------------------------------------------------------

DRIVE_ROLES = {"handler": "home-1", "defender": "away-1"}


def drive_scene(dose: Dose) -> GameState:
    """Five out against man, everyone average, the dose applied; ball with the 1 up top."""
    return _apply(five_out_vs_man(), DRIVE_ROLES, dose)


@dataclass(frozen=True)
class DriveRep:
    outcome: str  # beaten | pickup | strip | rim | timeout; "other:" + it, by another defender
    end_to_rim: float  # feet from the rim where it ended
    seconds: float  # from the drive to the outcome
    contained_s: float  # seconds his defender was on the ball in front of him
    contained_gain: float  # feet gained toward the rim while contained


def drive_rep(dose: Dose, seed: int) -> DriveRep:
    """One drive at the defender from the top; see the module docstring."""
    state, rng = drive_scene(dose), random.Random(seed)
    handler, defender = DRIVE_ROLES["handler"], DRIVE_ROLES["defender"]
    commands: list = [Drive(handler)]
    contained_ticks, gain, outcome = 0, 0.0, "timeout"
    for _ in range(round(DRIVE_LIMIT * TICK_HZ)):
        before = state.player(handler).position.distance_to(state.basket)
        on = ball_defender(state) if isinstance(state.ball, BallHeld) else None
        held = on is not None and on.id == defender
        result = step(state, commands, rng)
        commands, state = [], result.state
        if held:
            contained_ticks += 1
            gain += before - state.player(handler).position.distance_to(state.basket)
        outcome = _duel_outcome(result.events, defender) or outcome
        if outcome != "timeout":
            break
        if state.player(handler).position.distance_to(state.basket) <= AT_RIM:
            outcome = "rim"
            break
    return DriveRep(outcome, _to_rim(state, handler), state.tick / TICK_HZ,
                    contained_ticks / TICK_HZ, gain)


def _duel_outcome(events, defender: str) -> str | None:
    """The first on-ball result in `events`: beaten, pickup or strip, prefixed "other:" if
    another defender than `defender` had it."""
    for e in events:
        if isinstance(e, BeatenOnBall):
            name, by = "beaten", e.defender
        elif isinstance(e, PickedUp):
            name, by = "pickup", e.defender
        elif isinstance(e, KnockedLoose):  # the strip; whoever gets it after
            name, by = "strip", e.defender
        else:
            continue
        return name if by == defender else "other:" + name
    return None


def _to_rim(state: GameState, pid: str) -> float:
    return state.player(pid).position.distance_to(state.basket)


# --- screen navigation -------------------------------------------------------------------

SCREEN_ROLES = {"handler": "home-1", "guard": "away-1", "screener": "home-5", "big": "away-5"}
SCREEN_DRILL = Drill(DEFENSES[0], BIG_LEVELS[1])  # drop, an average big
PICK_AND_ROLL = "high pick and roll"


SCREEN_JITTER = 1.0  # feet: the handler's start, moved up to this far either way on x and y


def screen_scene(dose: Dose, rng: random.Random | None = None) -> GameState:
    """The drill start ("mid screen left": the 5 up top), the computer in drop, everyone
    average, the dose applied. A screen draws nothing from the rng, so with `rng` the
    handler starts up to SCREEN_JITTER off his spot: the reps average over the geometry
    instead of repeating one trajectory."""
    state = _apply(drill_state(five_out_vs_man(), SCREEN_DRILL), SCREEN_ROLES, dose)
    if rng is None:
        return state
    handler = state.player(SCREEN_ROLES["handler"])
    at = Point(handler.position.x + rng.uniform(-SCREEN_JITTER, SCREEN_JITTER),
               handler.position.y + rng.uniform(-SCREEN_JITTER, SCREEN_JITTER))
    return _with(state, replace(handler, position=at, target=at))


@dataclass(frozen=True)
class ScreenRep:
    used: bool  # the screen was set and used within SCREEN_LIMIT
    caught: bool  # the screen caught the guard
    hold_ticks: int  # ticks the screener's body stood on his line to the handler once he met
    # it (screens.blocks; 0 if not caught)
    separation: tuple[float, ...]  # feet, handler to guard, at each SEPARATION_AT (nan: ball gone)
    back_s: float  # seconds from the use until the guard is back in front (defense.guard_back);
    # nan if not within RECOVER_LIMIT


class ScreenUser:
    """Stands in for the user's ball handler on a ball screen (a play never moves him):
    the drive key once a screen is set for him, then a steer to a stop once the play steps
    on (he has used it). Call it with each tick's state and events; it gives the commands
    for the next tick."""

    def __init__(self):
        self.coming: str | None = None

    def __call__(self, state: GameState, events) -> list:
        ball = state.ball
        if not isinstance(ball, BallHeld):
            return []
        if self.coming == ball.holder and any(isinstance(e, PlayStepped) for e in events):
            self.coming = None
            return [Steer(ball.holder, 0.0, 0.0)]
        if any(isinstance(e, ScreenSet) and e.screened_for == ball.holder for e in events):
            self.coming = ball.holder
            return [Drive(ball.holder)]
        return []


def screen_rep(dose: Dose, seed: int, drive: bool = False) -> ScreenRep:
    """One high pick and roll; see the module docstring. The handler drives off the screen
    once it is set; `drive`: he keeps going at the rim once he has used it, instead of
    stopping past it (a Steer to a stop)."""
    rng = random.Random(seed)
    state = screen_scene(dose, rng)
    handler, guard, screener = (SCREEN_ROLES[r] for r in ("handler", "guard", "screener"))
    play = load_playbook()[PICK_AND_ROLL]
    commands: list = [CallPlay(state.offense, play)]
    hold, caught, used_at, seps, back = 0, False, None, {}, math.nan
    marks = {round(s * TICK_HZ): s for s in SEPARATION_AT}
    for _ in range(round((SCREEN_LIMIT + RECOVER_LIMIT) * TICK_HZ)):
        result = step(state, commands, rng)
        commands, state = [], result.state
        for e in result.events:
            if isinstance(e, Screened) and e.defender == guard and e.screener == screener:
                caught = True
            if isinstance(e, ScreenSet) and e.screener == screener and used_at is None:
                commands = [Drive(handler)]  # off the screen
            if isinstance(e, PlayStepped) and e.play == PICK_AND_ROLL and e.step == 2:
                used_at = state.tick  # the roll fires on screen_used
                commands = [] if drive else [Steer(handler, 0.0, 0.0)]
            if isinstance(e, PlayBroken):
                return ScreenRep(False, caught, hold, (), math.nan)
        s = state.player(screener)
        if caught and s.screen_set and blocks(s, state.player(guard),
                                              state.player(handler).position):
            hold += 1
        if used_at is None:
            if state.tick / TICK_HZ > SCREEN_LIMIT:
                break
            continue
        since = state.tick - used_at
        on_ball = isinstance(state.ball, BallHeld) and state.ball.holder == handler
        if since in marks:
            seps[marks[since]] = (state.player(handler).position.distance_to(
                state.player(guard).position) if on_ball else math.nan)
        if math.isnan(back) and on_ball and guard_back(state):
            back = since / TICK_HZ
        if since >= round(RECOVER_LIMIT * TICK_HZ):
            break
    if used_at is None:
        return ScreenRep(False, caught, hold, (), math.nan)
    return ScreenRep(True, caught, hold,
                     tuple(seps.get(s, math.nan) for s in SEPARATION_AT), back)


# --- closeout ----------------------------------------------------------------------------

CLOSEOUT_ROLES = {"passer": "home-1", "shooter": "home-2", "closer": "away-2"}
ATTACKS = ("shoot", "drive")


def closeout_scene(dose: Dose, off: float = CLOSEOUT_OFF) -> GameState:
    """Five out against man, everyone average, the dose applied; the 2's defender `off` feet
    from him on his line to the rim (in help), standing there."""
    state = _apply(five_out_vs_man(), CLOSEOUT_ROLES, dose)
    shooter = state.player(CLOSEOUT_ROLES["shooter"])
    closer = state.player(CLOSEOUT_ROLES["closer"])
    a = shooter.position.angle_to(state.basket)
    spot = Point(shooter.position.x + off * math.cos(a), shooter.position.y + off * math.sin(a))
    return _with(state, replace(closer, position=spot, target=spot,
                                heading=spot.angle_to(shooter.position),
                                target_heading=spot.angle_to(shooter.position)))


@dataclass(frozen=True)
class CloseoutRep:
    outcome: str  # shoot: shot | stolen | none; drive: beaten | pickup | strip | contained
    # | past | other:<duel result> | stolen | none
    gap: float  # shoot: feet from the closer to the shooter at release (nan otherwise)
    contest: float  # shoot: the closer's effective contest distance (shooting.contest_distance)
    ready: float  # shoot: the closer's readiness at release
    nearest: float  # shoot: ShotTaken.contest, the nearest effective contest by anyone
    make: float  # shoot: the shot's make probability


def closeout_rep(dose: Dose, seed: int, attack: str = "shoot",
                 off: float = CLOSEOUT_OFF) -> CloseoutRep:
    """One kick-out to the 2, who shoots on the catch or drives it; see the module docstring.

    Drive outcomes: the first strip / beat / pickup (by the closer, else "other:" + it);
    else, once the drive reaches the rim or the time runs out, "contained" if the closer
    dueled him on the way and "past" if he never got in front."""
    if attack not in ATTACKS:
        raise ValueError(f"attack must be one of {ATTACKS}")
    state, rng = closeout_scene(dose, off), random.Random(seed)
    passer, shooter, closer = (CLOSEOUT_ROLES[r] for r in ("passer", "shooter", "closer"))
    commands: list = [Pass(passer, shooter)]
    caught, dueled = False, False
    nan = math.nan
    for _ in range(round(CLOSEOUT_LIMIT * TICK_HZ)):
        prev = state
        result = step(state, commands, rng)
        commands, state = [], result.state
        for e in result.events:
            if isinstance(e, PassStolen):
                return CloseoutRep("stolen", nan, nan, nan, nan, nan)
            if isinstance(e, PassCaught) and e.receiver == shooter:
                caught = True
                commands = [Shoot(shooter) if attack == "shoot" else Drive(shooter)]
            if isinstance(e, ShotTaken) and e.shooter == shooter:
                s, c = prev.player(shooter), prev.player(closer)
                return CloseoutRep("shot", c.position.distance_to(s.position),
                                   contest_distance(s, c, prev.basket), readiness(c, s),
                                   e.contest, e.probability)
        if attack == "drive" and caught:
            outcome = _duel_outcome(result.events, closer)
            if outcome is not None:
                return CloseoutRep(outcome, nan, nan, nan, nan, nan)
            held = state.player(shooter)
            dueled = dueled or held.dueled_by == closer
            if _to_rim(state, shooter) <= AT_RIM:
                return CloseoutRep("contained" if dueled else "past", nan, nan, nan, nan, nan)
    if attack == "drive" and caught:
        return CloseoutRep("contained" if dueled else "past", nan, nan, nan, nan, nan)
    return CloseoutRep("none", nan, nan, nan, nan, nan)


# --- summaries ---------------------------------------------------------------------------


@dataclass(frozen=True)
class Stat:
    mean: float
    se: float
    n: int

    def __str__(self) -> str:
        return f"{self.mean:.3f}±{self.se:.3f}" if self.n else "-"


def stat(values) -> Stat:
    """Mean, standard error and n of the finite values."""
    xs = [float(v) for v in values if not math.isnan(float(v))]
    if not xs:
        return Stat(math.nan, math.nan, 0)
    se = statistics.stdev(xs) / math.sqrt(len(xs)) if len(xs) > 1 else math.nan
    return Stat(statistics.fmean(xs), se, len(xs))


def share(outcomes, *names: str) -> Stat:
    """The share of `outcomes` that are any of `names`, as a Stat over 0/1 values."""
    return stat([1.0 if o in names else 0.0 for o in outcomes])
