"""Offensive three seconds (NBA rule 10, section VII): no offensive player may stay in the
lane more than THREE_SECONDS while his team controls the ball in its frontcourt.

His count runs while he has a foot in the lane (`foot_in_lane`) and his team has the ball held or
passed in its frontcourt (`Player.in_lane_since`). It starts over when he steps out, and
for everyone when a shot goes up or the ball goes loose, dead or over. A man gathering his
shot when the count runs out is in the act of shooting: no call. Otherwise it is a
turnover, the ball dead where it is and thrown in from the sideline at the free-throw line
extended (rule 10-VI; sim/shot_clock.py, `dead_ball_turnover`).

Players keep the count themselves. Off the ball, a man in the lane for `clear_after`
seconds gets out of it (`clear_the_lane`): CLEAR_AFTER for an average player, sooner the
more disciplined he is (discipline, CLEAR_K: x1.28 to x0.82). With the ball, the same
count is the holder's to act on: the computer's (sim/autopilot.py) moves it on then,
shoot or pass, as off a dead dribble; the user's is up to the user.

A man working inside does not give up his spot: he steps out and straight back in. Getting
both feet out of the lane resets the count (rule 10-VII; one foot out does not). His job
is the end of a roll in the lane (`Player.inside`, set as the roll arrives,
sim/movement.py), or a roll still on its way there: the dump-off and the lob are his while
the handler reads the help. When his count gets close (`step_out_at`: as late as his walk
out still beats it, with more to spare the more disciplined he is) he heads for the
nearest spot just out of the lane from his spot (`_step_out`), and once his count has
started over he goes back to his spot (`work_inside`). The job lasts INSIDE_HOLD from the
roll's end while a teammate holds the ball and nothing else sends him elsewhere (a play, a
cut, a relocation: any other target ends it); a pass, a shot or the end of the possession
ends it too, and he rejoins the shape (sim/spacing.py). The block, the dunker spot and the
post spot stand just outside the lane (sim/alignments.py, sim/relocate.py, sim/post.py): a
man on them has no count to reset. Both teams' players do this: it is a player's own rule,
like the clear-out, and the user's men follow it too.

Defensive three seconds (NBA rule 12A, section V): no defender may stay in the lane more
than THREE_SECONDS while the offense is set in its half court, unless he is guarding a
man: within ARMS_LENGTH of one (`guarding`). His count is the same `in_lane_since`. It
runs while he stands in the lane guarding nobody and the offense has the ball held or
passed in its frontcourt, out of transition (`run_defensive_three_seconds`); it starts
over when he steps out or picks up a man, and for everyone while a shot is in the air,
the ball is loose or dead, or the offense is still bringing it up. A count running out
while the holder gathers his shot waits for it (the shot going up ends it). Otherwise it
is a technical foul: the offense's best shooter takes one free throw (sim/free_throw.py)
and the offense keeps the ball, dead where it is, its man nearest it taking it out beside
the lane under its rim (the sim throws in only from behind a baseline; the NBA from the
nearest spot out of bounds). The shot clock keeps what was left, at least 14 seconds, and
starts again on the catch (NBA rule 7-IV.5.b; sim/shot_clock.py `held_over`).

Defenders keep the count too. Help at the nail, the low man's foot in the paint, a tag on
the roll and a drop big are legal because they are brief or attached to a man; a
defender whose count reaches `clear_at` goes to the nearest legal
spot (`clear_the_paint`): just off the side of the lane at his depth, or ATTACH goal side
of a man no farther from the rim than he is (never up toward the ball, which would give a
roller a lead). He holds his ground while a man is `arriving`, about to run into arm's
length within ARRIVING (a roll or a cut at him): he is about to guard him. `clear_at` is
`clear_paint_after` (discipline), or sooner: the last moment he can still leave on his
man's side, read late by an unaware man (awareness, as his reaction time). Having cleared,
he stays out for the rest of that look (`Player.cleared_on`: the same holder, the same
catch): his help spot back in the lane waits for the ball to move, a pass or a drive he
is sent to help on, a man in the lane, or one to guard there (user log angle.jsonl,
2026-12-26, tick 7836: a helper whose man and ball stood still went in, out across the
lane and back in again within 2 s; computer games cleared 2.1 times a trip).
"""

import logging
import math
import random
from collections.abc import Callable

from rogue_ball import court
from rogue_ball.court import Point
from rogue_ball.fastcopy import replace
from rogue_ball.sim import referees
from rogue_ball.sim.defense import goal_side
from rogue_ball.sim.events import CallMissed, DefensiveThreeSeconds, Event, ThreeSeconds
from rogue_ball.sim.free_throw import free_throw
from rogue_ball.sim.inbound import free_throw_line_spot, sideline_spot
from rogue_ball.sim.profile import tilt
from rogue_ball.sim.reaction import REACT_TIME, reaction_ticks
from rogue_ball.sim.shot_clock import dead_ball_kept, dead_ball_turnover, held_over
from rogue_ball.sim.state import (
    BallHeld,
    BallInFlight,
    GameState,
    Player,
    Team,
    ball_position,
)

log = logging.getLogger(__name__)

THREE_SECONDS = 3.0
CLEAR_AFTER = 1.0  # seconds in the lane after which an average man gets out: stepping out
# of a paint packed with help takes him ~2 s (5.5 ft/s mean, 2026-12-17). 1.5 called 0.78 a
# team per 12 min, 1.0 0.36, 0.5 0.29 (NBA 2019-22: 0.06-0.09 a team per 48, about per 100
# trips: ~.02 a 12-minute team-game). With the off-ball jog and the foot rule, 192 computer
# games: 1.0 .53 a team-game; clearing free men whose spot is outside the lane too
# (`_on_a_part`) 1.0 .14, 0.5 .065. Below 1.0 the roll and the cut through lose the lane
# (0.75: 3 playrunner and cutting tests fail, 0.5: 9): it stays 1.0 (2026-12-28)
CLEAR_K = 0.5  # discipline: clear_after = CLEAR_AFTER / tilt(discipline, CLEAR_K)
STEP_OUT = 1.5  # feet past the lane line he steps out to
LANE_STEP = 0.25  # feet: the step `_out_in_time` walks his line out of the lane in
INSIDE_HOLD = 3.0  # placeholder seconds a man holds the end of his roll in the lane for the
# ball to come, as a post man holds the block (sim/post.py POST_HOLD), before he gives it up
ARMS_LENGTH = 4.0  # feet, centre to centre: a defender this near a man is guarding him. Half
# an average wingspan (82 in) is 3.4 ft from his chest to his fingertips, and those touch a
# man's chest about 4.4 ft away (body radius 1 ft); a referee's arm's length is a little
# shorter than a full reach. Covers a man defender at normal pressure (3 ft goal side,
# sim/defense.py) but not packing it in (4.5 ft)
# seconds, for an average defender (1.93 to 1.17 s by discipline). 128 computer games,
# 1.25 / 1.5: .08 / .18 calls a team-game (NBA ~.04 a 12 min); below 1.5 the drop big
# leaves the lane before the roll reaches him and the roller gets a lead (playrunner tests)
CLEAR_PAINT_AFTER = 1.5
CROSS_SLACK = 2.0  # placeholder: his run across the lane takes this x its time at top speed
ATTACH = 2.5  # feet goal side of a man a defender attaches to, well inside ARMS_LENGTH
ARRIVING = 0.5  # seconds: a defender holds his ground for a man running into arm's length
# within this long (a roll or a cut by him): he is about to be guarding him


def in_lane(state: GameState, at: Point) -> bool:
    """Inside the lane at the offense's end: 16 ft wide, baseline to the free-throw line,
    by the man's centre. The defensive count still reads the lane this way: under the foot
    rule (`foot_in_lane`) a drop big who follows the screener up to the free-throw line no
    longer steps out of it, his count runs on from before the screen and he clears the paint
    before the roll reaches him (roller's lead 5.7 ft against a drop where it was under 3,
    tests/test_playrunner.py, 2026-12-28). Kept by the user's decision (2026-12-28). The
    principled fix, for a later branch, is the NBA's own exemption (rule 12A-V): no count
    while a defender is within arm's length of an opponent and actively guarding him, so
    the drop big's count would stop while he plays the screener, not only while he stands
    within ARMS_LENGTH of one (`guarding`)."""
    return court.in_paint(at, state.basket)


def foot_in_lane(state: GameState, at: Point) -> bool:
    """A man at `at` has a foot in the lane at the offense's end: the lane lines are part
    of the lane (NBA Rule 1), so a foot on one counts (`court.foot_in_paint`). The
    offensive count reads the lane this way."""
    return court.foot_in_paint(at, state.basket)


def _controlled(state: GameState) -> bool:
    """The offense has the ball held, or passed, in its frontcourt (not a throw-in)."""
    ball = state.ball
    if not isinstance(ball, BallHeld | BallInFlight):
        return False
    if isinstance(ball, BallInFlight) and state.player(ball.passer).team is not state.offense:
        return False
    return (ball_position(state).x < court.HALF_LENGTH) == (state.basket.x < court.HALF_LENGTH)


def lane_seconds(state: GameState, p: Player, tick_hz: int) -> float:
    """How long his count has run (0: not counting)."""
    return 0.0 if p.in_lane_since is None else (state.tick - p.in_lane_since) / tick_hz


def clear_after(p: Player) -> float:
    """Seconds into his count at which he acts on it."""
    return CLEAR_AFTER / tilt(p.profile.discipline, CLEAR_K)


def _count(state: GameState, team: Team, counting: Callable[[Player], bool]) -> GameState:
    """Run one tick of `team`'s counts: a man's count starts or keeps running while
    `counting(p)`, else stops. The other team's are left as they are."""
    players = []
    for p in state.players:
        if p.team is team:
            since = (state.tick if p.in_lane_since is None else p.in_lane_since) if counting(p) else None
            p = p if since == p.in_lane_since else replace(p, in_lane_since=since)
        players.append(p)
    return replace(state, players=tuple(players))


def _ran_out(state: GameState, p: Player, tick_hz: int) -> bool:
    return p.in_lane_since is not None and state.tick - p.in_lane_since >= math.ceil(THREE_SECONDS * tick_hz)


def _shooting(state: GameState) -> str | None:
    """The holder, while he gathers his shot."""
    ball = state.ball
    return ball.holder if isinstance(ball, BallHeld) and ball.shot_at is not None else None


def _uncounted(state: GameState) -> GameState:
    return replace(state, players=tuple(replace(q, in_lane_since=None) for q in state.players))


def clear_paint_after(p: Player) -> float:
    """Seconds into a defender's count at which he acts on it."""
    return CLEAR_PAINT_AFTER / tilt(p.profile.discipline, CLEAR_K)


def run_three_seconds(state: GameState, rng: random.Random,
                      tick_hz: int) -> tuple[GameState, list[Event]]:
    """Run every offensive man's count one tick, and call the violation if the referees
    see it (`_whistle`)."""
    control = _controlled(state)
    state = _count(state, state.offense,
                   lambda p: control and foot_in_lane(state, p.position))
    missed: list[Event] = []
    for p in state.team(state.offense):
        if _ran_out(state, p, tick_hz) and p.id != _shooting(state):
            look, miss = _whistle(state, referees.THREE_SECONDS, p, rng, tick_hz)
            if not look.called:
                missed.extend(miss)
                continue
            log.debug("tick %d three seconds on %s", state.tick, p.id)
            called = ThreeSeconds(state.tick, str(state.offense), p.id, look.ref,
                                  *_spot(look))
            at = ball_position(state)
            spot = free_throw_line_spot(state.basket, at)  # rule 10-VI
            state, started = dead_ball_turnover(state, at, spot)
            return _uncounted(state), [*missed, called, started]
    return state, missed


def guarding(state: GameState, defender: Player) -> bool:
    """Within ARMS_LENGTH of an offensive man, or playing the roll of his own man (a drop
    big waiting in the paint for the roller is guarding him: without this the count sent
    him out of the lane as the roll came, 2026-12-18)."""
    if defender.assignment is not None and state.player(defender.assignment).rolling:
        return True
    return any(defender.position.distance_to(m.position) <= ARMS_LENGTH
               for m in state.team(state.offense))


def run_defensive_three_seconds(state: GameState, rng: random.Random,
                                tick_hz: int) -> tuple[GameState, list[Event]]:
    """Run every defender's count one tick, and call the technical foul."""
    set_up = _controlled(state) and not state.transition
    state = _count(state, state.offense.opponent, lambda p: set_up and in_lane(state, p.position)
                   and not guarding(state, p))
    if _shooting(state) is not None:
        return state, []
    missed: list[Event] = []
    for p in state.team(state.offense.opponent):
        if _ran_out(state, p, tick_hz):
            look, miss = _whistle(state, referees.DEFENSIVE_THREE_SECONDS, p, rng, tick_hz)
            if not look.called:
                missed.extend(miss)
                continue
            log.debug("tick %d defensive three seconds on %s", state.tick, p.id)
            called = DefensiveThreeSeconds(state.tick, str(p.team), p.id, look.ref,
                                           *_spot(look))
            state, shot = free_throw(state, rng)
            at = ball_position(state)
            spot = sideline_spot(at, state.basket)  # rule 12A-V: play resumes where it stopped
            kept = dead_ball_kept(state, at, spot, held_over(state, tick_hz))
            return _uncounted(kept), [*missed, called, shot]
    return state, missed


def _whistle(state: GameState, call: str, p: Player, rng: random.Random,
          tick_hz: int) -> tuple[referees.Look, list[Event]]:
    """The referees' look at a count past three seconds: once as it runs out (a miss is a
    CallMissed), then, while it keeps running, a late look each tick."""
    if state.tick - p.in_lane_since == math.ceil(THREE_SECONDS * tick_hz):
        look = referees.whistle(state, call, p.position, (p.id,), rng)
        if look.called:
            return look, []
        log.debug("tick %d %s missed on %s by %s", state.tick, call, p.id, look.ref)
        return look, [CallMissed(state.tick, call, p.id, look.ref, *_spot(look))]
    return referees.late_whistle(state, call, p.position, (p.id,), rng, tick_hz), []


def _spot(look: referees.Look) -> tuple[float, float]:
    return round(look.at.x, 1), round(look.at.y, 1)


def _on_a_part(p: Player) -> bool:
    """He is running a part of a play: a route, a roll or a screen."""
    return bool(p.route) or p.rolling or p.screen_for is not None or p.screen_at is not None


def _out_in_time(state: GameState, p: Player, tick_hz: int) -> bool:
    """On his line to his target, at his pace along it, he is out of the lane before his
    count runs out: a cut through on its way out is, a man crossing the lane slowly or
    held up in traffic is not."""
    dx, dy = p.target.x - p.position.x, p.target.y - p.position.y
    length = math.hypot(dx, dy)
    if length == 0.0:
        return False
    ux, uy = dx / length, dy / length
    pace = p.velocity.x * ux + p.velocity.y * uy
    if pace <= 0.0:
        return False
    along = 0.0
    while along < length and foot_in_lane(
            state, Point(p.position.x + ux * along, p.position.y + uy * along)):
        along += LANE_STEP
    return along / pace < THREE_SECONDS - lane_seconds(state, p, tick_hz)


def works_inside(state: GameState, p: Player) -> bool:
    """His job keeps him in the lane: his roll's end (`Player.inside`), or a roll on its
    way to a spot in the lane."""
    return p.inside is not None or (p.rolling and foot_in_lane(state, p.target))


def _inside_spot(p: Player) -> Point:
    return p.target if p.inside is None else p.inside


def _from_rest(p: Player, to: Point) -> float:
    """Seconds to run to `to` from a standstill: accelerating to his top speed, or only part
    way on a short run."""
    dist = p.position.distance_to(to)
    speeding_up = p.max_speed ** 2 / (2.0 * p.acceleration)  # feet it takes to reach top speed
    if dist < speeding_up:
        return math.sqrt(2.0 * dist / p.acceleration)
    return dist / p.max_speed + p.max_speed / (2.0 * p.acceleration)


def step_out_at(state: GameState, p: Player) -> float:
    """Seconds into his count at which a man working inside steps out: his walk out to
    `_step_out` of his spot takes CROSS_SLACK x its time from a standstill (`_from_rest`;
    turning, traffic), and he leaves that long before three seconds, x1.28 for the most
    disciplined to x0.78 for the least (discipline, CLEAR_K): a careless one cuts it finer.
    He starts out at a walk: timed at his top speed alone, he got both feet out at 2.85 s
    of his count (median, 23 step-outs, 96 computer games), and the ball moving on with him
    still in the lane cost 47 calls in 512 games."""
    walk = _from_rest(p, _step_out(state, _inside_spot(p))) * CROSS_SLACK
    return max(THREE_SECONDS - walk * tilt(p.profile.discipline, CLEAR_K), 0.0)


def work_inside(state: GameState, p: Player, tick_hz: int) -> Player:
    """One tick of a man working inside (module docstring): his job ends at
    `Player.inside_until` or with any target but his spot or its way out; at `step_out_at`
    he heads out, keeping his spot; once his count has started over he heads back in to it."""
    spot = _inside_spot(p)
    out = _step_out(state, spot)
    if p.inside is not None and (p.target not in (spot, out) or state.tick >= p.inside_until):
        return replace(p, inside=None)  # held long enough, or sent elsewhere: a play, a cut
    if p.in_lane_since is None and p.target == out:
        log.debug("tick %d %s steps back in to (%.1f, %.1f)", state.tick, p.id, spot.x, spot.y)
        return replace(p, target=spot)
    if p.in_lane_since is not None and p.target != out \
            and lane_seconds(state, p, tick_hz) >= step_out_at(state, p):
        log.debug("tick %d %s steps out of the lane to (%.1f, %.1f)", state.tick, p.id, out.x, out.y)
        until = p.inside_until if p.inside is not None else state.tick + round(INSIDE_HOLD * tick_hz)
        return replace(p, target=out, inside=spot, inside_until=until, rolling=False, route=())
    return p


def clear_the_lane(state: GameState, tick_hz: int) -> GameState:
    """Off-ball men whose count has reached `clear_after` step out of the lane, to the
    nearer of its sides and its top, dropping whatever kept them there (a roll, a cut, a
    screen gone stale). A man with no part to run goes out by the nearest line even when
    his spot is outside the lane, unless his line to it gets him out in time
    (`_out_in_time`): crossing the lane slowly, or waiting on traffic, is what the referees
    call (190 of 197 off-ball calls had their target outside the lane, 192 computer games).
    A man on a part keeps it unless it ends in the lane. A man working inside
    (`works_inside`) steps out and back in instead (`work_inside`); his job ends when the
    ball is not in a teammate's hands."""
    holder = state.ball.holder if isinstance(state.ball, BallHeld) else None
    players = []
    for p in state.players:
        if p.team is state.offense and p.inside is not None and holder in (None, p.id):
            p = replace(p, inside=None)  # a pass, a shot, a loose ball, or it is his
        if p.team is state.offense and p.id != holder and holder is not None and works_inside(state, p):
            p = work_inside(state, p, tick_hz)
        elif (p.team is state.offense and p.in_lane_since is not None and p.id != holder
                and (foot_in_lane(state, p.target)
                     or not (_on_a_part(p) or _out_in_time(state, p, tick_hz)))
                and lane_seconds(state, p, tick_hz) >= clear_after(p)):
            out = _step_out(state, p.position)
            log.debug("tick %d %s clears the lane to (%.1f, %.1f)", state.tick, p.id, out.x, out.y)
            p = replace(p, target=out, route=(), rolling=False, screen_for=None, screen_set=False)
        players.append(p)
    return replace(state, players=tuple(players))


def _look(state: GameState) -> tuple[str, int | None] | None:
    """The ball as a defense reads it: who holds it, since which catch. None in the air."""
    ball = state.ball
    return (ball.holder, ball.caught) if isinstance(ball, BallHeld) else None


def _on_the_drive(state: GameState, p: Player) -> bool:
    """He is helping, rotating, backfilling or meeting it at the rim as the low man on a
    loose drive (sim/help.py, sim/lowman.py): his spot is his job."""
    h = state.helping
    return h is not None and p.id in (h.helper, h.rotator, h.backfill, h.low)


def _stays_out(state: GameState, p: Player) -> bool:
    """He cleared the paint on this look and his spot is back in the lane with no job
    there: no drive he helps or rotates on, no man in the lane (a cut, a roll, a post),
    none to guard within ARMS_LENGTH of his spot."""
    return (p.cleared_on is not None and p.cleared_on == _look(state)
            and in_lane(state, p.target)
            and not _on_the_drive(state, p)
            and not any(in_lane(state, m.position)
                        or m.position.distance_to(p.target) <= ARMS_LENGTH
                        for m in state.team(state.offense)))


def clear_the_paint(state: GameState, tick_hz: int) -> GameState:
    """Defenders whose count has reached `clear_paint_after` and whose spot is in the lane
    go to the nearest legal spot instead, giving up no depth: just off the side of the lane
    (his man's, if he has time to cross: `_clear_side`; not its top), or ATTACH goal side
    of a man no farther from the rim than he is (not up to the ball: a drop big stays down
    for the roll). Not with a man `arriving` at him, nor the helper or rotator on a loose
    drive (user log hudNhelp.jsonl, 2026-12-27, tick 8127: the helper sent from the lane
    was turned out of it for 5 ticks, and the dunk went up uncontested). One who has
    cleared on this look keeps off the side he cleared to, at his spot's depth, while he
    `_stays_out` (not the side he stands on: crossing to his man's side, he would be
    turned back mid-lane)."""
    rim = state.basket
    look = _look(state)
    players = []
    for p in state.players:
        if p.cleared_on is not None and p.cleared_on != look:
            p = replace(p, cleared_on=None)
        if p.team is not state.offense and _stays_out(state, p):
            p = replace(p, target=_off_side(state, Point(p.target.x, p.cleared_to)))
        elif (p.team is not state.offense and p.in_lane_since is not None
                and in_lane(state, p.target) and not _on_the_drive(state, p)
                and lane_seconds(state, p, tick_hz) >= clear_at(state, p, tick_hz)
                and not arriving(state, p)):
            deep = p.position.distance_to(rim)
            legal = [_clear_side(state, p, tick_hz),
                     *(goal_side(m.position, rim, ATTACH) for m in state.team(state.offense)
                       if m.position.distance_to(rim) <= deep)]
            out = min(legal, key=p.position.distance_to)
            log.debug("tick %d %s clears the paint to (%.1f, %.1f)", state.tick, p.id, out.x, out.y)
            p = replace(p, target=out, cleared_on=look, cleared_to=out.y)
        players.append(p)
    return replace(state, players=tuple(players))


def _cross(state: GameState, p: Player) -> float:
    """Seconds his run off his man's side of the lane takes, CROSS_SLACK x top speed."""
    side = _off_side(state, Point(p.position.x, state.player(p.assignment).position.y))
    return p.position.distance_to(side) / p.max_speed * CROSS_SLACK


def clear_at(state: GameState, p: Player, tick_hz: int) -> float:
    """Seconds into his count at which he clears: `clear_paint_after`, or sooner, the last
    moment he can still leave on his man's side, where his job is. He reads that as late
    as his reaction time is slower than an average man's (sim/reaction.py): an aware one
    leaves in time, an unaware one is caught on the near side and crosses back later (user
    log tagNhelp.jsonl, 2026-12-26, tick 3400)."""
    after = clear_paint_after(p)
    if p.assignment is None:
        return after
    lag = (reaction_ticks(p, tick_hz) - round(REACT_TIME * tick_hz)) / tick_hz
    latest = THREE_SECONDS - _cross(state, p) - 1.0 / tick_hz
    return min(after, max(latest + lag, 0.0))


def _clear_side(state: GameState, p: Player, tick_hz: int) -> Point:
    """Off the side of the lane his man is on, if he can get there with CROSS_SLACK of his
    count to spare at his top speed (user log playing02.jsonl, tick 8980: a big just past
    the rim's line cleared out the far side as his man relocated to the corner); otherwise
    off the nearer side."""
    near = _off_side(state, p.position)
    if p.assignment is None:
        return near
    side = _off_side(state, Point(p.position.x, state.player(p.assignment).position.y))
    left = THREE_SECONDS - lane_seconds(state, p, tick_hz)
    return side if _cross(state, p) <= left else near


def arriving(state: GameState, defender: Player) -> bool:
    """An offensive man running by him comes within ARMS_LENGTH in the next ARRIVING
    seconds (at his closest, at his present velocity)."""
    at = defender.position
    for m in state.team(state.offense):
        v = m.velocity
        speed2 = v.x * v.x + v.y * v.y
        t = 0.0 if speed2 == 0.0 else ((at.x - m.position.x) * v.x + (at.y - m.position.y) * v.y) / speed2
        t = min(max(t, 0.0), ARRIVING)
        if Point(m.position.x + v.x * t, m.position.y + v.y * t).distance_to(at) <= ARMS_LENGTH:
            return True
    return False


def _off_side(state: GameState, at: Point) -> Point:
    """Just off the nearer side of the lane, as deep as `at`."""
    rim = state.basket
    side = 1.0 if at.y >= rim.y else -1.0
    return Point(at.x, rim.y + side * (court.LANE_WIDTH / 2 + STEP_OUT))


def _step_out(state: GameState, at: Point) -> Point:
    """The nearest spot just outside the lane: off its side, or above the free-throw line."""
    rim = state.basket
    off_side = _off_side(state, at)
    toward = 1.0 if rim.x < court.HALF_LENGTH else -1.0
    baseline = 0.0 if toward > 0 else court.LENGTH
    off_top = Point(baseline + toward * (court.FREE_THROW_LINE_FROM_BASELINE + STEP_OUT), at.y)
    return min(off_side, off_top, key=at.distance_to)
