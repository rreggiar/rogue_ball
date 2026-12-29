"""Transition defense: getting back after the ball changes hands.

Until the new offense has settled (`possession.settled`) or the defense has matched up
(`matched_up`: nobody behind the play, a man each), with every defender in his own half,
the defense plays it by the old rule of transition: protect the rim, stop the ball, then
match up. (Matched up ends it however deep the ball: a five-out set run from 40 ft kept the
break, and its low man at the rim, alive for seconds, his shooter open on the kick-out.) (Not "every defender nearer the rim than the ball": in the half court the
ball goes to the corner, the post and the rim, and the break would never end.) A handler
still driving at the rim has not settled: a rush is the break until it stops.

Within the break, a defender is back once he is as close to his rim as the ball is; he is
behind the play if not, or if his man has beaten him (is nearer the rim than him by more
than a step: a wing who ran his lane past him). Each defender keeps the man he took: a
beaten one chases him goal side, sprinting (`running_back`), rather than handing him to the
rim (giving men up and re-dealing them was most of the break's churn, and the open kick
went to the man just handed over). Only the ball is given up: its defender, once the ball
is past him and attacking the rim (`gives_up`), leaves it to the cheapest stopper, priced
by how late he is to it (BALL_LATE times), the mismatch and what he leaves
(`leaving.leave_cost`, as help is). While any
defender is behind the play the defense is outnumbered, and one of those back plays his man
from the paint (the low man, `_protector`: cheapest by his run to the rim plus what he
leaves, less his `rim_value`, so the big takes the rim when he can); once nobody is
behind, he goes back to his man. Defenders with nobody yet take the
unguarded men still in front of them; with none, they sprint to the rim. A matched
defender guards his man as in the half court, reading the lane he runs
(`defense.read_man`) so he beats him to the corner, but does not run out to meet him: the
ball's defender waits for it at its pickup point (sim/pickup.py; at the arc unless the
coach calls him picked up higher), the others inside theirs, deeper the farther their men
have to come (`defense.waiting_point`).

A man the defense denies (its deny call, in man) is out of all that while he is off the
ball: whoever guards him keeps him, back or not, and without one the cheapest matchup
(`matchup_cost`) picks him up at once. His defender plays him in the passing lane, or goal
side while he is ahead of the ball (`_shadow_spot`), and never protects the rim; the other
four play the break without either of them.

Who takes whom is the cheapest assignment (`match_up`), costed in seconds: how much later
the defender would reach his man's pickup spot than the man does (the ball's lateness
counting BALL_LATE times), plus the mismatch, the inches and speed the man has on him.
Time is the budget: a defense that got back early can afford its natural matchups, and a
late one takes whoever is nearest, so cross-matches come from being scrambled, not from a
rule; crossed pairs may trade back once in the half court (sim/swaps.py). When the offense
settles, anyone still without a man takes an unguarded one, and the matchups made in
transition are kept into the half court; a zone keeps its spots, and a zone defender behind
the play sprints to the rim first.

Under every call a defender sprints (`sprint_multiple`, as a pushing offense does) while he
is behind the play or not yet at his spot (beyond AT_SPOT of his target): a defense gets
back and set at full speed, not at a jog; how fast is the player's motor, not the call
(`running_back`). One already ahead of the ball (`ahead_of_play`: nearer his rim than it by
more than a step, his man not past him) runs the rest of the way to his spot (sim/gait.py
RUN): he is between the ball and his basket (user, 2026-12-28, amending 2026-12-16's
"defenders sprint back unless called otherwise"). Level with the ball or behind it, he
sprints. The race to a pickup (`matchup_cost`) and to the rim (`_protector`) is priced at
those speeds (`back_speed`), and the offense's at its sprint on a push, else its run.

The break defense call (`SetBreakDefense`) changes that. Normal is the above. Get back:
the whole defense sprints while in transition, those already at their spots too. Full-court
press: while the ball is held in the offense's backcourt, the defender nearest it picks it
up there, goal side, instead of waiting at half court; and while the outlet is on, the
defender nearest the outlet man fronts him on the ball side. After a make, the press
starts on the throw-in: the defender nearest the inbound spot stands in bounds in front of
the inbounder, and the next nearest fronts the receiver. The rest get back as normal,
so a beaten press leaves fewer men back. Matchups are not changed: only where they stand.
"""

import math
from itertools import permutations

from rogue_ball import court
from rogue_ball.court import Point
from rogue_ball.fastcopy import replace
from rogue_ball.sim.breaks import outlet_man, pushing, wants_outlet
from rogue_ball.sim.commands import SetBreakDefense
from rogue_ball.sim.defense import (
    GUARD_DISTANCE,
    TIGHTEST,
    denied,
    goal_side,
    help_sense,
    man_targets,
    no_deeper,
    read_man,
)
from rogue_ball.sim.driving import DRIVE_STOP
from rogue_ball.sim.events import BreakDefenseSet
from rogue_ball.sim.gait import run_speed, sprint_speed
from rogue_ball.sim.leaving import leave_cost
from rogue_ball.sim.matchups import called_man
from rogue_ball.sim.mismatch import mismatch
from rogue_ball.sim.pickup import pickup_depth
from rogue_ball.sim.possession import in_frontcourt, settled
from rogue_ball.sim.profile import AVERAGE
from rogue_ball.sim.state import (
    BallDead,
    BallHeld,
    BallInFlight,
    BallOut,
    BreakDefense,
    GameState,
    Player,
    Scheme,
    ball_position,
)

PROTECT_DEPTH = 4.0  # feet in front of the rim, toward the ball
RUN_PAST_RIM = 4.0  # feet: a run whose line passes this close to the rim is a drive at it
DOWN_THE_LANE = court.LANE_WIDTH / 2 + 4.0  # feet: a run toward the baseline passing this
#   close to the rim goes down the side of the lane: a drive (`down_the_lane`). The user's
#   ran 9-10.2 ft off it (refspbp02.jsonl tick 3729: lane line + 2 ft missed it by 0.2)
PENETRATION = court.CORNER_THREE_DISTANCE  # feet from the rim: inside the arc, a handler
#   coming at the rim is penetrating, whatever his line (`penetrating`)
CLOSING = 0.6  # of his top speed: he closes on the rim at least this fast. 0.6 and 22 ft
#   met the user's east-west drive that turned in at the rim (refs.jsonl tick 6191, replayed:
#   contest 11.6 -> 4.3 ft); 18 ft read it too late (10.9)
STICKY = 0.25  # seconds: a defender keeps his man unless another assignment saves this much
CALL_PULL = 1.0  # placeholder seconds: a defender takes his called man unless it costs more
BALL_LATE = 4.0  # stop the ball first: a second late on it outweighs the worst mismatch
PRESS_GAP = 3.0  # feet: a pressing defender picks up the ball this far in front of it
DENY_GAP = 3.0  # feet: the outlet man's denier stands this far off him, toward the ball
AT_SPOT = 3.0  # feet from his target: a defender this close has got back and stops sprinting
PROTECT_REACH = 2.0  # placeholder seconds a foot of reach over his team's: the big protects
PROTECT_CONTEST = 1.0  # placeholder seconds a unit of contest rating over average


def protect_spot(rim: Point, ball: Point) -> Point:
    """PROTECT_DEPTH in front of the rim on the line to the ball."""
    a = rim.angle_to(ball)
    return Point(rim.x + PROTECT_DEPTH * math.cos(a), rim.y + PROTECT_DEPTH * math.sin(a))


LEVEL = 1e-6  # feet: a defender level with the ball is back. Float rounding decided it (on the
# mirrored slot spot at 25.5 ft, 25.500000000000004 against the ball's 25.5: not back).


def is_back(defender: Player, ball: Point, rim: Point) -> bool:
    return defender.position.distance_to(rim) <= ball.distance_to(rim) + LEVEL


def gives_up(state: GameState, defender: Player) -> bool:
    """`defender` guards the ball, it is past him (`passed`) and it is headed at the rim
    (`attacking_rim`): he cannot stop that from behind, so it goes to a stopper. A man past
    him who is not attacking the rim (a pass ahead to a man spotting up) he keeps, and
    chases, as one off the ball: the stopper was the far corner's defender, 44 ft away,
    leaving his own man (user log threat02.jsonl tick 8306: the shooter open by 28 ft)."""
    first = ball_man(state)
    if first is None or defender.assignment != first:
        return False
    man = state.player(first)
    return passed(state, defender, man) and attacking_rim(state, man)


def behind_the_play(state: GameState, defender: Player) -> bool:
    """Not back of the ball, or beaten by his man: farther from the rim than him by more
    than a step (GUARD_DISTANCE)."""
    rim = state.basket
    if not is_back(defender, ball_position(state), rim):
        return True
    if defender.assignment is None:
        return False
    return passed(state, defender, state.player(defender.assignment))


def passed(state: GameState, defender: Player, man: Player) -> bool:
    """`man` is past `defender`: nearer the rim than him by more than a step."""
    rim = state.basket
    return defender.position.distance_to(rim) > man.position.distance_to(rim) + GUARD_DISTANCE


def ball_man(state: GameState) -> str | None:
    """The player the ball is with or headed to (after a make: the inbound receiver)."""
    ball = state.ball
    if isinstance(ball, BallHeld):
        return ball.holder
    if isinstance(ball, BallInFlight | BallDead | BallOut):
        return ball.receiver
    return None


def _threat_order(state: GameState) -> list[Player]:
    """The offense, ball first, then nearest the rim first."""
    first = ball_man(state)
    return sorted(state.team(state.offense),
                  key=lambda p: (p.id != first, p.position.distance_to(state.basket)))


def match_up(state: GameState, free: list[Player], men: list[Player] | None = None,
             in_the_break: bool = False) -> dict[str, str]:
    """Defender id -> man id: the cheapest assignment (`matchup_cost`) of `free` to the
    most threatening of `men` (default: the whole offense, by threat order); a defender's
    current man costs STICKY less so matchups do not flicker between ticks, and his called
    man (sim/matchups.py) CALL_PULL less, so the deal honours the call when it costs little
    of the race and leaves it to the half court when not. In the break a
    defender does not pick up a man already past him (`passed`): that one is the rim's."""
    men = (_threat_order(state) if men is None else men)[:len(free)]
    first = ball_man(state)

    cost = {(d.id, m.id): math.inf if in_the_break and passed(state, d, m) else
            matchup_cost(state, d, m, BALL_LATE if m.id == first else 1.0)
            - (STICKY if d.assignment == m.id else 0.0)
            - (CALL_PULL if called_man(state, d) == m.id else 0.0) for d in free for m in men}
    best = min(permutations(free, len(men)),
               key=lambda ds: sum(cost[d.id, m.id] for d, m in zip(ds, men, strict=True)),
               default=())
    return {d.id: m.id for d, m in zip(best, men, strict=False) if cost[d.id, m.id] < math.inf}


def matchup_cost(state: GameState, defender: Player, man: Player, late: float = 1.0) -> float:
    """Seconds: `late` times how much later `defender` reaches `man`'s pickup spot than
    `man` does, plus the mismatch (the inches and top speed `man` has on him)."""
    rim = state.basket
    spot = no_deeper(man.position, rim, pickup_depth(state, man))
    lateness = max(0.0, defender.position.distance_to(spot) / back_speed(state, defender)
                   - man.position.distance_to(spot) / break_speed(state, man))
    return late * lateness + mismatch(defender, man)


def driving_at_rim(state: GameState) -> bool:
    """The ball handler is on a drive to the rim: his target is the drive's stop, or his run
    to it passes within RUN_PAST_RIM of the rim on the way. A steered handler is pointed in
    one of eight directions, so most runs at the rim are not straight at it (user log
    keypress02.jsonl, 2026-12-24: help never saw ten steered drives that ended in dunks).
    Or he runs down the side of the lane toward the baseline (`down_the_lane`), or,
    whatever his target, he is `penetrating`."""
    return attacking_rim(state, state.player(state.ball.holder))


def attacking_rim(state: GameState, man: Player) -> bool:
    """`man` heads for the rim: his target is a drive's stop, his run passes it, runs down
    the lane or he is `penetrating` (`driving_at_rim`, for the holder)."""
    rim = state.basket
    return man.target.distance_to(rim) <= DRIVE_STOP + 0.5 or running_at_rim(man, rim) \
        or down_the_lane(man, rim) or penetrating(man, rim)


def down_the_lane(player: Player, rim: Point) -> bool:
    """`player` runs from in front of the rim to its depth or past it, toward the baseline,
    on a line passing within DOWN_THE_LANE of the rim: down the side of the lane, where he
    turns in at the rim (not a run to a spot short of it). Read from outside the arc,
    before he is `penetrating` (user log refs.jsonl tick 1478, replayed: contest 7.4 ft with
    penetration alone, 3.7 with this too)."""
    at, to = player.position, player.target
    if (to.x - rim.x) * (at.x - rim.x) > 0:
        return False  # he stops in front of the rim, or runs away from the baseline
    dx, dy = to.x - at.x, to.y - at.y
    length2 = dx * dx + dy * dy
    if length2 == 0.0:
        return False
    t = min(max(((rim.x - at.x) * dx + (rim.y - at.y) * dy) / length2, 0.0), 1.0)
    return Point(at.x + t * dx, at.y + t * dy).distance_to(rim) <= DOWN_THE_LANE


def penetrating(player: Player, rim: Point) -> bool:
    """`player` is inside PENETRATION of the rim and closing on it at CLOSING of his top
    speed or more: what a defender sees of a drive, read from how he moves, not where he
    means to go. A steered handler comes down the side of the lane toward the baseline, or
    across the free-throw line, and turns in at the rim at the last; read by his line, help
    saw those drives only at the turn, 0.6 s from the rim (user logs refs, refspbp,
    refspbp02, 2026-12-27: 12 of 22 rim shots against the computer open by 6 ft or more)."""
    out = player.position.distance_to(rim)
    if out == 0.0 or out > PENETRATION:
        return False
    toward = ((rim.x - player.position.x) * player.velocity.x
              + (rim.y - player.position.y) * player.velocity.y) / out
    return toward >= CLOSING * player.max_speed


def running_at_rim(player: Player, rim: Point) -> bool:
    """`player`'s run to his target passes within RUN_PAST_RIM of the rim: a drive or a cut
    at it."""
    at, to = player.position, player.target
    dx, dy = to.x - at.x, to.y - at.y
    length2 = dx * dx + dy * dy
    if length2 == 0.0:
        return False
    t = ((rim.x - at.x) * dx + (rim.y - at.y) * dy) / length2  # nearest the rim along his run
    if t <= 0.0:
        return False  # running away from it
    t = min(t, 1.0)
    return Point(at.x + t * dx, at.y + t * dy).distance_to(rim) <= RUN_PAST_RIM


def matched_up(state: GameState) -> bool:
    """The defense has won the race: the ball is held in the frontcourt and nobody is behind
    the play, and in man every offensive player has his own defender. Then the break is over
    however deep the ball is: a five-out set run from 40 ft is the half court."""
    if not isinstance(state.ball, BallHeld) \
            or not in_frontcourt(state, state.player(state.ball.holder)):
        return False
    defenders = state.team(state.offense.opponent)
    if any(behind_the_play(state, d) for d in defenders):
        return False
    if state.calls[state.offense.opponent] is not Scheme.MAN:
        return True
    return {d.assignment for d in defenders} == {p.id for p in state.team(state.offense)}


def get_back(state: GameState) -> GameState:
    """Override the defense's targets while in transition; end it once the offense has
    settled and every defender is back."""
    if not state.transition or ball_man(state) is None:  # a shot or loose ball: the glass
        return state
    rim, ball = state.basket, ball_position(state)
    if (settled(state) or matched_up(state)) and not driving_at_rim(state) \
            and all(in_frontcourt(state, d) for d in state.team(state.offense.opponent)):
        return replace(pick_up_the_rest(state), transition=False)
    shadow = _shadow(state)
    defenders = sorted((d for d in state.team(state.offense.opponent)
                        if shadow is None or d.id != shadow.id),
                       key=lambda d: d.position.distance_to(rim))
    home = protect_spot(rim, ball)
    if state.calls[state.offense.opponent] is not Scheme.MAN:
        return _retarget(state, {d.id: home for d in defenders if behind_the_play(state, d)}, {})
    # everyone keeps the man he took, a beaten one chasing him goal side; the ball's beaten
    # defender gives it up to the cheapest stopper; while outnumbered one plays from the paint
    first = ball_man(state)
    threats = [m for m in _threat_order(state) if shadow is None or m.id != shadow.assignment]
    assignments: dict[str, str | None] = {d.id: None for d in defenders if gives_up(state, d)}
    if shadow is not None:
        assignments[shadow.id] = shadow.assignment
    playing = [d for d in defenders if d.id not in assignments]
    outnumbered = any(behind_the_play(state, d) for d in defenders)
    back = [d for d in playing if d.assignment != first and not behind_the_play(state, d)]
    protector = _protector(state, back, home) if outnumbered else None
    targets: dict[str, Point] = {}
    if protector is not None:  # the low man: he plays his man from the paint
        playing.remove(protector)
        targets[protector.id] = home
    kept = {d.id: d.assignment for d in playing if d.assignment is not None}
    if first not in kept.values():
        stopper = _stopper(state, playing, state.player(first))
        if stopper is not None:
            kept[stopper.id] = first  # he leaves his own man to stop the ball
    assignments.update(kept)
    free = [d for d in defenders if d.id not in kept and d is not protector]
    taken = set(kept.values()) | {protector.assignment if protector else None}
    assignments.update(match_up(state, free, [m for m in threats if m.id not in taken],
                                in_the_break=True))
    state = _retarget(state, {}, assignments)
    targets.update({d.id: home for d in free if not assignments.get(d.id)})  # nobody for him
    matched = tuple(state.player(d.id) for d in defenders
                    if d is not protector and assignments.get(d.id))
    targets.update(man_targets(state, matched))  # each no deeper than his man's pickup point
    if shadow is not None:
        targets[shadow.id] = _shadow_spot(state, state.player(shadow.id))
    return _retarget(state, targets, {})


def _shadow_spot(state: GameState, shadow: Player) -> Point:
    """The denier's spot: in the passing lane (`man_targets`), unless his man is ahead of
    the ball, nearer the rim than it. Then the lane points back at the ball and trailing in
    it lets him run away (user log threat02.jsonl tick 8250: a leak-out lost 20 ft to his
    denier off the inbound); the pass to fear is over the top, so he runs with him goal
    side, tight (TIGHTEST), reading the lane he runs."""
    man, rim = state.player(shadow.assignment), state.basket
    if man.position.distance_to(rim) < ball_position(state).distance_to(rim):
        return goal_side(read_man(state, shadow, man), rim, TIGHTEST)
    return man_targets(state, (shadow,))[shadow.id]


def rim_value(state: GameState, defender: Player) -> float:
    """Seconds: what having `defender` at the rim is worth over an average teammate there,
    by his reach over his team's (PROTECT_REACH a foot) and his contest (PROTECT_CONTEST),
    as far as he reads it (`help_sense`, awareness): a big's place is at the rim."""
    team = state.team(defender.team)
    reach = defender.body.reach - sum(p.body.reach for p in team) / len(team)
    edge = PROTECT_REACH * reach + PROTECT_CONTEST * (defender.profile.contest - AVERAGE)
    return help_sense(defender) * edge


def _protector(state: GameState, candidates: list[Player], home: Point) -> Player | None:
    """The low man: of those back (not behind the play: a beaten man chases his own, so
    his sprint does not make him the low man) and not on the ball, the cheapest by his run
    to the rim (at `back_speed`) and what he leaves (`leave_cost`), less what he is worth
    there (`rim_value`): usually the big, else whoever guards the man farthest behind the
    play."""
    return min(candidates, key=lambda d: d.position.distance_to(home) / back_speed(state, d)
               + leave_cost(state, d) - rim_value(state, d), default=None)


def _stopper(state: GameState, back: list[Player], ball_man: Player) -> Player | None:
    """Who stops the ball: of those it has not passed, the cheapest by how late he is to
    it (BALL_LATE times), the mismatch, and what he leaves to go (`leave_cost`)."""
    def cost(d: Player) -> float:
        if d.assignment == ball_man.id:
            return matchup_cost(state, d, ball_man, BALL_LATE) - STICKY
        return matchup_cost(state, d, ball_man, BALL_LATE) + leave_cost(state, d)
    return min((d for d in back if not passed(state, d, ball_man)), key=cost, default=None)


def _shadow(state: GameState) -> Player | None:
    """In man, the defender on the man his team denies while that man is off the ball:
    the one guarding him, else the cheapest to pick him up (assigned to him here)."""
    defense = state.offense.opponent
    man_id = denied(state, defense)
    if man_id is None or man_id == ball_man(state) or state.calls[defense] is not Scheme.MAN:
        return None
    defenders = state.team(defense)
    on = next((d for d in defenders if d.assignment == man_id), None)
    if on is not None:
        return on
    man = state.player(man_id)
    return replace(min(defenders, key=lambda d: matchup_cost(state, d, man)), assignment=man_id)


def pick_up_the_rest(state: GameState) -> GameState:
    """Defenders still without a man (the one at the rim, any still running) take the
    unguarded men."""
    defenders = state.team(state.offense.opponent)
    taken = {d.assignment for d in defenders}
    free = [d for d in defenders if d.assignment is None]
    men = [m for m in _threat_order(state) if m.id not in taken]
    return _retarget(state, {}, match_up(state, free, men))


def _retarget(state: GameState, targets: dict[str, Point],
              assignments: dict[str, str | None]) -> GameState:
    players = []
    for p in state.players:
        if p.id in assignments:
            p = replace(p, assignment=assignments[p.id])
        if p.id in targets:
            p = replace(p, target=targets[p.id])
        players.append(p)
    return replace(state, players=tuple(players))


def apply_break_call(state: GameState, cmd: SetBreakDefense) -> tuple[GameState, BreakDefenseSet]:
    state = replace(state, calls=state.calls.set_break_defense(cmd.team, cmd.call))
    return state, BreakDefenseSet(state.tick, str(cmd.team), str(cmd.call))


def getting_back(state: GameState) -> bool:
    """The defense is sprinting back: in transition with a get-back call."""
    return state.transition \
        and state.calls.break_defense(state.offense.opponent) is BreakDefense.GET_BACK


def ahead_of_play(state: GameState, p: Player) -> bool:
    """`p`, defending in transition, is ahead of the ball: nearer his rim than it by more
    than a step (GUARD_DISTANCE), and his man has not got past him (`passed`)."""
    if not (state.transition and p.team is state.offense.opponent):
        return False
    rim = state.basket
    if p.position.distance_to(rim) >= ball_position(state).distance_to(rim) - GUARD_DISTANCE:
        return False
    return p.assignment is None or not passed(state, p, state.player(p.assignment))


def running_back(state: GameState, p: Player) -> bool:
    """`p` sprints back: a defender in transition behind the play, or level with the ball
    and not yet at his spot, whatever the call. One ahead of the ball (`ahead_of_play`)
    runs to his spot."""
    return state.transition and p.team is state.offense.opponent \
        and (behind_the_play(state, p)
             or (p.position.distance_to(p.target) > AT_SPOT and not ahead_of_play(state, p)))


def back_speed(state: GameState, d: Player) -> float:
    """Feet per second defender `d` gets back at: a run if he is ahead of the ball
    (`ahead_of_play`) and there is no get-back call, else a sprint."""
    if ahead_of_play(state, d) and not getting_back(state):
        return run_speed(d)
    return sprint_speed(d)


def break_speed(state: GameState, man: Player) -> float:
    """Feet per second `man` runs the break at: a sprint on a push, else a run."""
    return sprint_speed(man) if pushing(state) else run_speed(man)


def _toward(start: Point, end: Point, gap: float) -> Point:
    d = start.distance_to(end) or 1.0
    return Point(start.x + (end.x - start.x) / d * gap, start.y + (end.y - start.y) / d * gap)


def press_break(state: GameState) -> GameState:
    """A full-court press, while the ball is held in the offense's backcourt in transition:
    the nearest defender picks up the ball goal side; the nearest other defender fronts
    the outlet man while the outlet is on. After a make it presses the throw-in
    (`press_inbound`). Runs after `get_back` and overrides it."""
    defense = state.offense.opponent
    ball = state.ball
    if state.calls.break_defense(defense) is not BreakDefense.PRESS:
        return state
    if isinstance(ball, BallDead | BallOut):
        return press_inbound(state)
    if not (state.transition and isinstance(ball, BallHeld)):
        return state
    holder = state.player(ball.holder)
    if in_frontcourt(state, holder):
        return state
    defenders = list(state.team(defense))
    on_ball = min(defenders, key=lambda d: d.position.distance_to(holder.position))
    targets = {on_ball.id: _toward(holder.position, state.basket, PRESS_GAP)}
    if wants_outlet(state):
        man = state.player(outlet_man(state, state.offense))
        rest = [d for d in defenders if d.id != on_ball.id]
        denier = min(rest, key=lambda d: d.position.distance_to(man.position))
        targets[denier.id] = _toward(man.position, holder.position, DENY_GAP)
    return _retarget(state, targets, {})


def press_inbound(state: GameState) -> GameState:
    """Press the throw-in: the defender nearest the inbound spot stands in bounds in front
    of it, PRESS_GAP toward the court; the nearest other defender fronts the receiver,
    DENY_GAP off him toward the spot."""
    ball = state.ball
    defenders = list(state.team(state.offense.opponent))
    on_ball = min(defenders, key=lambda d: d.position.distance_to(ball.spot))
    receiver = state.player(ball.receiver)
    rest = [d for d in defenders if d.id != on_ball.id]
    denier = min(rest, key=lambda d: d.position.distance_to(receiver.position))
    targets = {on_ball.id: _toward(ball.spot, state.basket, PRESS_GAP),
               denier.id: _toward(receiver.position, ball.spot, DENY_GAP)}
    return _retarget(state, targets, {})
