"""Referees: a three-man crew that calls, or misses, what the rules detect.

The rules stay the ground truth: sim/three_seconds.py counts a man's time in the lane and
sim/contact_fouls.py judges a contact a foul (on the shot, a charge, a block, a reach-in). The crew
decides whether that infraction is called. A call not made is a `CallMissed` event and play goes on.

The crew (`Crew` on the GameState, a matchup setting like the arena: no coach calls it)
works the NBA's three-man mechanics, set by the ball, at the end the offense attacks:

- the LEAD on the baseline, just out of bounds, on the ball's side of the rim at the lane
  line (LEAD_WIDE);
- the TRAIL on his sideline, TRAIL_BEHIND feet behind the ball and never deeper than the
  top of the key extended (TRAIL_DEPTH);
- the SLOT on the other sideline at the free-throw line extended (SLOT_DEPTH).

Refs run to their spots at REF_SPEED (`move_crew`); they are not players and touch nobody.
On a change of ends the lead and the trail swap roles, as in the NBA: the old lead trails
the break, the old trail runs ahead to the new baseline. The slot keeps his sideline.

Seeing. Each ref covers a primary area: the part of the half court nearer his anchor than
the others' (the lead the ball-side block, the slot his side's elbow and wing, the trail
the top on his side). A ref misses an infraction at `at` with odds

    MISS[call] x OFF_AREA (outside his area) x max(1, feet / CLOSE) x SCREENED (a body
    stands in his line to it) x tilt(accuracy, -ACCURACY_K)

capped at 1, and the call is missed only if all three miss (`miss_odds`). With no crew
(GameState.crew None: the drills, the unit tests) every infraction is called and no dice
are rolled.

Counts (three seconds, both ends). The crew looks once when a count reaches three seconds
(`whistle`). A count they miss keeps running, and while it does they may still catch it,
late, at LATE_PER_SECOND x the odds they would have seen it (`late_whistle`), the way a ref
picks up a man still camped in the lane a beat after the count. Only the first miss is an
event. A count that stops (he steps out, picks up a man, a shot goes up) is let go.

Fouls are seen at the contact, between the two men. A shooting foul missed still bothered
the shot (FOULED_MAKE in sim/shooting.py) and there are no free throws; a charge or a block
missed plays on, the bodies having met as they met; a reach-in missed plays on, the ball
still his.

The clear violations are left certain: the shot clock has a horn, and the lines (out of
bounds, backcourt) are bright, and a missed one would be caught the next tick a man stands
on them.

MISS and every other constant here are placeholders to calibrate: NBA called rates are
defensive three seconds 0.16 a team per 48 min and offensive 0.06-0.09 (2019-22 Kaggle
play-by-play, docs/rating_map.md); missed rates are not in the play-by-play at all.
"""

import math
import random
from dataclasses import dataclass

from rogue_ball import court
from rogue_ball.court import Point
from rogue_ball.fastcopy import replace
from rogue_ball.sim.profile import AVERAGE, tilt
from rogue_ball.sim.state import Crew, GameState, Ref, Role, ball_position

DEFENSIVE_THREE_SECONDS = "defensive three seconds"
THREE_SECONDS = "three seconds"
SHOOTING_FOUL = "shooting foul"
CHARGE = "charge"  # the holder runs into a set man (sim/contact_fouls.py)
BLOCKING_FOUL = "blocking foul"  # a defender runs into the holder (sim/contact_fouls.py)
REACH_IN = "reach-in"  # a swipe at the ball meets the handler instead (sim/onball.py `swipe_foul`)
# placeholders to calibrate: a ref's odds of missing the call when it is in his area, near
# him, in plain view, for an average crew. Three seconds is a count kept with one eye while
# watching the ball, the defensive one more so (who is guarding whom); a shooting foul is
# contact on the man everyone is watching
MISS = {DEFENSIVE_THREE_SECONDS: 0.5, THREE_SECONDS: 0.35, SHOOTING_FOUL: 0.1, CHARGE: 0.1,
        BLOCKING_FOUL: 0.1,  # body contact on a drive: as plain as contact on the shot
        REACH_IN: 0.1}  # a hand on the man with the ball, whom everyone is watching
OFF_AREA = 2.5  # placeholder: his miss odds x this outside his primary area
CLOSE = 15.0  # placeholder, feet: nearer than this, distance costs him nothing; past it, x d/CLOSE
SCREENED = 1.6  # placeholder: his miss odds x this with a body in his line of sight
SIGHT_SLACK = 0.5  # feet past a body's radius that blocks a line of sight to a point
ACCURACY_K = 1.0  # crew accuracy: miss odds x1.65 for the worst crew ... x0.61 the best
LATE_PER_SECOND = 0.5  # placeholder: a missed count still running is caught at this x the
# odds they would have seen it, a second

OFF_LINE = 2.0  # feet outside the line a ref stands
LEAD_WIDE = court.LANE_WIDTH / 2  # feet off the rim's line, ball side: the lane line
TRAIL_BEHIND = 8.0  # feet behind the ball, toward half court
TRAIL_DEPTH = 28.0  # feet from the baseline the trail stays at least: the top of the key
SLOT_DEPTH = court.FREE_THROW_LINE_FROM_BASELINE  # the free-throw line extended
REF_SPEED = 18.0  # feet a second: a ref runs the floor
# primary-area anchors, (feet from the baseline, feet off the rim's line toward his side)
ANCHORS = {Role.LEAD: (6.0, 4.0), Role.SLOT: (16.0, 10.0), Role.TRAIL: (30.0, 8.0)}


def seat_crew(state: GameState, accuracy: float = AVERAGE, trail_side: float = 1.0) -> GameState:
    """Put a crew of `accuracy` on the floor, each ref on his spot."""
    crew = Crew((), state.basket, trail_side, accuracy)
    spots = _spots(state, crew)
    ball = ball_position(state)
    refs = tuple(Ref(f"ref-{i}", role, spots[role], spots[role].angle_to(ball))
                 for i, role in enumerate(Role, start=1))
    return replace(state, crew=replace(crew, refs=refs))


def move_crew(state: GameState, tick_hz: int) -> GameState:
    """Each ref runs a tick toward his spot; a change of ends swaps lead and trail."""
    crew = state.crew
    if crew is None:
        return state
    if crew.basket != state.basket:
        swap = {Role.LEAD: Role.TRAIL, Role.TRAIL: Role.LEAD, Role.SLOT: Role.SLOT}
        crew = replace(crew, basket=state.basket,
                       refs=tuple(replace(r, role=swap[r.role]) for r in crew.refs))
    spots = _spots(state, crew)
    stride = REF_SPEED / tick_hz
    ball = ball_position(state)
    refs = []
    for r in crew.refs:
        at = _toward(r.position, spots[r.role], stride)
        refs.append(replace(r, position=at, heading=at.angle_to(ball) if at != ball else r.heading))
    return replace(state, crew=replace(crew, refs=tuple(refs)))


@dataclass(frozen=True)
class Look:
    """The crew's look at an infraction."""

    called: bool
    ref: str | None  # who calls it, or had the best look at one missed; None: no crew
    at: Point  # where it happened


def whistle(state: GameState, call: str, at: Point, involved: tuple[str, ...],
            rng: random.Random) -> Look:
    """The crew looks at an infraction at `at` by `involved`."""
    if state.crew is None:
        return Look(True, None, at)
    return Look(rng.random() >= miss_odds(state, call, at, involved),
                _best_look(state, call, at, involved), at)


def late_whistle(state: GameState, call: str, at: Point, involved: tuple[str, ...],
                 rng: random.Random, tick_hz: int) -> Look:
    """A tick of a missed count still running: called if the crew catches it now."""
    if state.crew is None:
        return Look(True, None, at)
    seen = 1.0 - miss_odds(state, call, at, involved)
    return Look(rng.random() < seen * LATE_PER_SECOND / tick_hz,
                _best_look(state, call, at, involved), at)


def miss_odds(state: GameState, call: str, at: Point, involved: tuple[str, ...]) -> float:
    """That no ref of the crew sees it (see the module docstring)."""
    return math.prod(ref_miss_odds(state, r, call, at, involved) for r in state.crew.refs)


def ref_miss_odds(state: GameState, ref: Ref, call: str, at: Point,
                  involved: tuple[str, ...]) -> float:
    """That `ref` does not see it."""
    odds = (MISS[call] * tilt(state.crew.accuracy, -ACCURACY_K)
            * max(1.0, ref.position.distance_to(at) / CLOSE))
    if not in_area(state, ref, at):
        odds *= OFF_AREA
    if screened(state, ref.position, at, involved):
        odds *= SCREENED
    return min(1.0, odds)


def _best_look(state: GameState, call: str, at: Point, involved: tuple[str, ...]) -> str:
    return min(state.crew.refs, key=lambda r: ref_miss_odds(state, r, call, at, involved)).id


def in_area(state: GameState, ref: Ref, at: Point) -> bool:
    """`at` is in his primary area: nearer his anchor than either other ref's."""
    anchors = {r.role: _anchor(state, r.role) for r in state.crew.refs}
    mine = at.distance_to(anchors[ref.role])
    return all(mine <= at.distance_to(a) for a in anchors.values())


def screened(state: GameState, eye: Point, at: Point, involved: tuple[str, ...]) -> bool:
    """A player other than `involved` stands in the line from `eye` to `at`."""
    dx, dy = at.x - eye.x, at.y - eye.y
    span2 = dx * dx + dy * dy
    if span2 == 0.0:
        return False
    for p in state.players:
        if p.id in involved:
            continue
        t = ((p.position.x - eye.x) * dx + (p.position.y - eye.y) * dy) / span2
        if 0.0 < t < 1.0 and p.position.distance_to(
                Point(eye.x + dx * t, eye.y + dy * t)) < p.body.radius + SIGHT_SLACK:
            return True
    return False


def _toward(at: Point, to: Point, stride: float) -> Point:
    d = at.distance_to(to)
    if d <= stride:
        return to
    return Point(at.x + (to.x - at.x) * stride / d, at.y + (to.y - at.y) * stride / d)


def _frame(state: GameState) -> tuple[float, float]:
    """The baseline the offense attacks, and the direction from it toward half court."""
    toward = 1.0 if state.basket.x < court.HALF_LENGTH else -1.0
    return (0.0 if toward > 0 else court.LENGTH), toward


def _ball_side(state: GameState) -> float:
    return 1.0 if ball_position(state).y >= state.basket.y else -1.0


def _side(state: GameState, role: Role) -> float:
    """The side of the rim's line (y) a ref works: the lead the ball's, the others theirs."""
    if role is Role.LEAD:
        return _ball_side(state)
    return state.crew.trail_side if role is Role.TRAIL else -state.crew.trail_side


def _anchor(state: GameState, role: Role) -> Point:
    baseline, toward = _frame(state)
    depth, wide = ANCHORS[role]
    return Point(baseline + toward * depth, state.basket.y + _side(state, role) * wide)


def _spots(state: GameState, crew: Crew) -> dict[Role, Point]:
    baseline, toward = _frame(state)
    rim = state.basket
    sideline = court.WIDTH / 2 + OFF_LINE
    ball = ball_position(state)
    lead_side = 1.0 if ball.y >= rim.y else -1.0
    trail_x = ball.x + toward * TRAIL_BEHIND
    deepest = baseline + toward * TRAIL_DEPTH
    trail_x = max(trail_x, deepest) if toward > 0 else min(trail_x, deepest)
    trail_x = min(max(trail_x, 0.0), court.LENGTH)
    return {
        Role.LEAD: Point(baseline - toward * OFF_LINE, rim.y + lead_side * LEAD_WIDE),
        Role.TRAIL: Point(trail_x, rim.y + crew.trail_side * sideline),
        Role.SLOT: Point(baseline + toward * SLOT_DEPTH, rim.y - crew.trail_side * sideline),
    }
