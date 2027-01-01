"""Help defense: stopping a ball that has beaten its man, at the cost of leaving another,
and the rotation that covers the man left open.

A drive is loose when its handler is driving at the rim (`transition.driving_at_rim`), is
nearer the rim than his assigned defender, or has none (`beaten`: early in a break,
nobody has picked him up), and nobody is in front of him (`onball.ball_defender`). A drop
big or a man sagging in the paint is not help by standing there: he keeps guarding his own
man and drifts out of the path. He is the cheapest helper (little run), so he is usually
the one sent, and steered, into the path. What a helper leaves is priced the same way in
the break, where a stopper leaves his man for the ball (`leaving.leave_cost`).
The episode (`state.helping`) lasts while the same handler is still driving past his man.

Help. Each off-ball defender leaves on his read of the drive (user, 2027-01-01: "On the
read"): `reads_beat`, the handler past his man where he reads them (sim/defense.py
`read_point`: the drive's line and speed against the gap), so an aware helper goes before
the beat, an average one at it and an unaware one after it. The read opens the episode
even with the ball's man still in front. One who has not read it notices after his
reaction time (REACT_TIME, shorter for an aware one) from the episode's start. The one who helps is the cheapest: the reaction he has left,
his run to his meet spot and what leaving his man costs, if run and leaving fit
HELP_BUDGET; every run is timed with his momentum (`run_time`: one running the other way
pays to turn). He goes once he has noticed; until then nobody does, so a quicker man on the
strong side does not jump in ahead of the weak-side help the call wants (sim game trace,
2026-12-25: 83% of strong-side helps with the weak side out of reach were weak-side men
still reacting). His meet spot is the farthest point of the driver's path he reaches HELP_LEAD before the
driver (so he is set there; never deeper than HELP_FLOOR); a defender who beats the
driver to none of it in time to be set may still be sent if he gets to some of it no later
than the driver (he arrives unset, sim/readiness.py). If nobody gets to any of it in time, the
cheapest who reaches the rim no more than LATE after the driver goes there to contest the
finish, late and unset (user log hud.jsonl, 2026-12-27: baseline drives finished at 8-13 ft
with nobody sent). One trailing the play cannot help. In front of the driver
he is the ball's defender like any other (sim/onball.py): he duels and contests.

Rotation. Once help has gone, the others notice after their own reaction time (counted
from the help) and the cheapest, by the same budget, leaves his man to pick up the
helper's: he goes ROTATE_GAP goal side of him.

Backfill (user, 2026-12-31: "Help should backfill, should be dependent on skill"). The
rotator left a man too. Once he has gone, the rest notice after their own reaction time
(counted from the rotation) and the cheapest, by the same budget, sinks off his man to
the middle of his man and the rotator's (`backfill_spot`: one man guarding two, the
kick-out's closeout, as the load's splitter). He runs to them as he reads them
(sim/defense.py `read_point`): an aware man to where they are going, an unaware one to
where they were. So awareness sets both how soon he goes and how true his spot is.

The zone backfills the same way (`zone_backfill`; user, 2026-12-31: "yes, zone and low man
close out by the same read"). When a zone defender closes out on a catch (sim/closeout.py),
the rest notice after their own reaction time (counted from the closeout's start) and the
cheapest, by the same budget, slides to split his spot and the one the closer left, the
zone's spots where he reads the ball's man.

Leaving a man costs what he shoots from his spot, scaled by the team's help call
(sim/leaving.py): stay home makes it dear (help only comes off a poor shooter, and close
by), load up cheap.
So the call sets how often help comes; speed, awareness and the duel set how well it does.

Everyone keeps his assignment through the drive: when it ends (a pass, a stop, a shot,
his man back in front), each goes back to his man, and a closeout at full tilt is an unset
contest (sim/readiness.py). That open man is the price of help. If the helper and the
rotator would then rather keep each other's men (`swaps.saving` > 0), they trade
(`Scrambled`); a poor trade gets swapped back later in the half court (sim/swaps.py). A
kick-out to any of their men (the helper's, the rotator's, the backfill's) is a race
instead (`load.scramble`), run by all three: whoever reads it and gets to the catch first
closes out, the helper recovering, the rotator or the backfill, and the rest take the men
left (the X-out).
"""

from collections.abc import Callable

from rogue_ball.court import Point
from rogue_ball.fastcopy import replace
from rogue_ball.sim.commands import SetHelp
from rogue_ball.sim.defense import denied, no_deeper, read_point, zone_ball, zone_home
from rogue_ball.sim.events import Backfilled, Event, Helped, HelpSet, Rotated, Scrambled
from rogue_ball.sim.leaving import leave_cost
from rogue_ball.sim.load import scramble
from rogue_ball.sim.onball import ball_defender
from rogue_ball.sim.reaction import reaction_ticks
from rogue_ball.sim.state import (
    BallHeld,
    BallInFlight,
    GameState,
    Help,
    Helping,
    Player,
    Scheme,
)
from rogue_ball.sim.swaps import saving
from rogue_ball.sim.transition import driving_at_rim

HELP_FLOOR = 4.0  # feet from the rim: no help spot is deeper than this
HELP_LEAD = 0.25  # seconds the helper must be there before the driver, to be set
LANE_HALF = 3.0  # feet either side of the driver's line to the rim that count as his path
STEP = 1.0  # feet between the points of the driver's path tried as meet spots
HELP_BUDGET = 1.5  # seconds: the most a help or rotation may cost (run + leaving his man)
ROTATE_GAP = 3.0  # feet goal side of the helper's man the rotator picks him up
DUNKER = 10.0  # placeholder feet from the rim: a man this close is a dump-off behind the help
LATE = 0.3  # placeholder seconds: the most a late contest may trail the driver to the rim


def apply_help_call(state: GameState, cmd: SetHelp) -> tuple[GameState, Event]:
    state = replace(state, calls=state.calls.set_help(cmd.team, cmd.help))
    return state, HelpSet(state.tick, str(cmd.team), str(cmd.help))


def beaten(state: GameState, holder: Player) -> bool:
    """The handler is nearer the rim than his man, or has none (the break): nobody is
    guarding him."""
    to_rim = holder.position.distance_to(state.basket)
    men = [d for d in state.team(holder.team.opponent) if d.assignment == holder.id]
    return all(d.position.distance_to(state.basket) > to_rim for d in men)


def driver(state: GameState) -> Player | None:
    """The handler, if he is driving at the rim past his man."""
    if not isinstance(state.ball, BallHeld):
        return None
    holder = state.player(state.ball.holder)
    if not driving_at_rim(state) or not beaten(state, holder):
        return None
    return holder


def reads_beat(state: GameState, d: Player, holder: Player) -> bool:
    """`d` reads the handler past his man: `beaten` with the handler and his men where `d`
    reads them (`defense.read_point`), so an aware helper sees the drive's line and speed
    beating the gap before it is beaten, an average one as it is, an unaware one after."""
    rim = state.basket
    to_rim = read_point(state, d, holder).distance_to(rim)
    men = [m for m in state.team(holder.team.opponent) if m.assignment == holder.id]
    return all(read_point(state, d, m).distance_to(rim) > to_rim for m in men)


def loose(state: GameState) -> Player | None:
    """The handler, if he is driving at the rim past his man, or a free defender off the
    ball reads him so (`reads_beat`): the help episode's drive."""
    if not isinstance(state.ball, BallHeld) or not driving_at_rim(state):
        return None
    holder = state.player(state.ball.holder)
    if beaten(state, holder) or any(reads_beat(state, d, holder)
                                    for d in free(state, {holder.id})):
        return holder
    return None


def in_lane(p: Point, holder: Point, rim: Point) -> bool:
    """`p` stands on the driver's path: between him and the rim, within LANE_HALF of it."""
    dx, dy = rim.x - holder.x, rim.y - holder.y
    length2 = dx * dx + dy * dy
    if length2 == 0.0:
        return False
    t = ((p.x - holder.x) * dx + (p.y - holder.y) * dy) / length2
    if not 0.0 < t <= 1.0:
        return False
    return abs((p.x - holder.x) * dy - (p.y - holder.y) * dx) / length2 ** 0.5 <= LANE_HALF


def path_point(holder: Player, rim: Point, depth: float) -> Point:
    """The point of the driver's line to the rim `depth` feet from the rim."""
    out = holder.position.distance_to(rim)
    return Point(rim.x + (holder.position.x - rim.x) * depth / out,
                 rim.y + (holder.position.y - rim.y) * depth / out)


def run_time(p: Player, spot: Point) -> float:
    """Seconds for `p` to run to `spot`: at full speed, plus what turning his momentum costs
    beyond a start from a standstill. Changing his velocity to full speed at the spot
    takes |dv| / acceleration; the time lost against a runner already at full speed is
    |dv|^2 / (2 a v_max), and a standstill start loses v_max / (2a) of that, which the
    straight run already leaves out. So a man standing, or running at it, costs his run;
    one running away from it pays to stop and turn (a full about-face at full speed:
    1.5 v_max / a more). User logs threat03.jsonl 9585 and hudNhelp.jsonl 8127: helpers
    sent while running the other way took most of a second to turn."""
    dist = p.position.distance_to(spot)
    if dist == 0.0:
        return 0.0
    want = Point((spot.x - p.position.x) / dist * p.max_speed,
                 (spot.y - p.position.y) / dist * p.max_speed)
    dv2 = (want.x - p.velocity.x) ** 2 + (want.y - p.velocity.y) ** 2
    turning = max(0.0, dv2 - p.max_speed ** 2) / (2.0 * p.acceleration * p.max_speed)
    return dist / p.max_speed + turning


def meet_spot(defender: Player, holder: Player, rim: Point,
              lead: float = HELP_LEAD) -> Point | None:
    """The farthest point on the driver's line to the rim that `defender` reaches `lead`
    seconds before the driver does, or None if he beats him to none of it. Once the
    driver is inside the deepest help spot there is no path left: he is met where he is
    (a catch at the rim draws help like a drive), by a defender who gets there no more
    than LATE after the driver could reach the rim, as a late contest (`late_spot`). A
    run capped only by `cost` sent helpers 6.5 ft behind a driver 4.5 ft out: the shot
    went up 0.25 s later with the helper still 5 ft off it, and his man open."""
    out = holder.position.distance_to(rim)
    if out < HELP_FLOOR + STEP:
        if run_time(defender, holder.position) + lead <= out / holder.max_speed + LATE:
            return holder.position
        return None
    depth = out - STEP
    while depth >= HELP_FLOOR:
        spot = path_point(holder, rim, depth)
        driver_time = (out - depth) / holder.max_speed
        if run_time(defender, spot) + lead <= driver_time:
            return spot
        depth -= STEP
    return None


def chase_spot(helper: Player, holder: Player, rim: Point) -> Point:
    """Where a helper already sent goes: his meet spot, or, once the drive has outrun it
    (he was sent with no time to spare, and is still getting going), the farthest point he
    still reaches no later than the driver; failing that, the deepest help spot, in front
    of the rim. Inside that, he goes at the driver to contest. He never stops where he
    stands while the driver goes by."""
    if holder.position.distance_to(rim) <= HELP_FLOOR:
        return holder.position
    return (meet_spot(helper, holder, rim) or meet_spot(helper, holder, rim, lead=0.0)
            or path_point(holder, rim, HELP_FLOOR))


def rotate_spot(state: GameState, man: Player) -> Point:
    """ROTATE_GAP goal side of `man`, on his line to the rim."""
    out = man.position.distance_to(state.basket)
    return no_deeper(man.position, state.basket, max(0.0, out - ROTATE_GAP))


def cost(state: GameState, defender: Player, spot: Point) -> float:
    return run_time(defender, spot) + leave_cost(state, defender)


def free(state: GameState, exclude: set[str | None]) -> list[Player]:
    """Defenders free to help or rotate: not frozen, not in `exclude`, not denying."""
    exclude = exclude | {denied(state, state.offense.opponent)} - {None}
    return [d for d in state.team(state.offense.opponent)
            if d.id not in exclude and d.assignment not in exclude and d.held_until <= state.tick]


def reacting(state: GameState, d: Player, since: int, hz: int) -> float:
    """Seconds of his reaction time he still has to go, counted from tick `since`."""
    return max(0, reaction_ticks(d, hz) - (state.tick - since)) / hz


def noticed(state: GameState, since: int, hz: int, exclude: set[str | None]) -> list[Player]:
    """Free defenders who have had their reaction time since tick `since`."""
    return [d for d in free(state, exclude) if reacting(state, d, since, hz) == 0]


def dump_off_covered(state: GameState, helper: Player, holder: Player) -> bool:
    """`helper` may leave his man: he is not at the rim (DUNKER), or the team loads up, or
    another defender could rotate to him within HELP_BUDGET. Leaving the dunker spot with
    nobody behind is a dump-off dunk (user log cutfix.jsonl, 2026-12-24, tick 4488)."""
    man = state.player(helper.assignment) if helper.assignment else None
    if man is None or man.position.distance_to(state.basket) > DUNKER \
            or state.calls.help(helper.team) is Help.LOAD:
        return True
    spot = rotate_spot(state, man)
    return any(cost(state, d, spot) <= HELP_BUDGET for d in state.team(helper.team)
               if d.id != helper.id and d.assignment not in (None, holder.id)
               and d.held_until <= state.tick)


def late_spot(defender: Player, holder: Player, rim: Point, lag: float) -> Point | None:
    """The deepest help spot, in front of the rim, if `defender` gets there no more than
    LATE after the driver: too late to stop the drive, in time to contest the finish."""
    if holder.position.distance_to(rim) <= HELP_FLOOR:
        return None  # he is met where he is (meet_spot)
    spot = path_point(holder, rim, HELP_FLOOR)
    driver_time = holder.position.distance_to(spot) / holder.max_speed
    if lag + run_time(defender, spot) <= driver_time + LATE:
        return spot
    return None


def pick_helper(state: GameState, h: Helping, holder: Player, hz: int) -> Player | None:
    """The cheapest helper, counting the reaction he has left: none once he reads the beat
    (`reads_beat`), else his reaction from the episode's start; None while he is still
    reacting (or nobody can help). If nobody can get into the drive's path in time, the
    cheapest who reaches the rim a step late (`late_spot`) goes to contest the finish."""
    rim = state.basket
    options, late = [], []
    for d in free(state, {holder.id}):
        if not dump_off_covered(state, d, holder):
            continue
        lag = 0.0 if reads_beat(state, d, holder) else reacting(state, d, h.since, hz)
        spot = meet_spot(d, holder, rim, HELP_LEAD + lag) or meet_spot(d, holder, rim, lag)
        pool = options
        if spot is None:
            spot, pool = late_spot(d, holder, rim, lag), late
        if spot is not None and cost(state, d, spot) <= HELP_BUDGET:
            pool.append((lag + cost(state, d, spot), lag, d))
    if not options and not late:
        return None
    _, lag, d = min(options or late, key=lambda o: o[0])
    return d if lag == 0 else None


def pick_rotator(state: GameState, h: Helping, holder: Player, hz: int) -> Player | None:
    helper = state.player(h.helper)
    if helper.assignment is None:
        return None
    spot = rotate_spot(state, state.player(helper.assignment))
    options = [d for d in noticed(state, h.helped_at, hz, {holder.id, helper.id, h.low})
               if d.assignment is not None and cost(state, d, spot) <= HELP_BUDGET]
    return min(options, key=lambda d: cost(state, d, spot), default=None)


def backfill_spot(state: GameState, d: Player, other: str) -> Point:
    """Halfway between his man and `other` (the rotator's man), as `d` reads them
    (`read_point`)."""
    a = read_point(state, d, state.player(d.assignment))
    b = read_point(state, d, state.player(other))
    return Point((a.x + b.x) / 2, (a.y + b.y) / 2)


def pick_backfill(state: GameState, since: int, hz: int, exclude: set[str | None],
                  spot: Callable[[Player], Point | None]) -> tuple[Player, Point] | None:
    """The cheapest to backfill (to his `spot`, None: not one who can), of those not in
    `exclude` who have noticed what left the gap at tick `since`, within HELP_BUDGET; None
    while they are still reacting."""
    options = [(cost(state, d, at), d, at) for d in noticed(state, since, hz, exclude)
               if (at := spot(d)) is not None]
    options = [o for o in options if o[0] <= HELP_BUDGET]
    best = min(options, key=lambda o: o[0], default=None)
    return None if best is None else (best[1], best[2])


def backfill_rotation(state: GameState, h: Helping, holder: Player, hz: int) -> Player | None:
    """The backfill behind the rotator (`pick_backfill`): from the rotation, to split his
    man and the rotator's (`backfill_spot`)."""
    left = state.player(h.rotator).assignment
    if left is None:
        return None
    picked = pick_backfill(state, h.rotated_at, hz, {holder.id, h.helper, h.rotator, h.low, left},
                           lambda d: None if d.assignment is None
                           else backfill_spot(state, d, left))
    return None if picked is None else picked[0]


def zone_spot_read(state: GameState, d: Player, closer: Player, man: Player) -> Point:
    """Halfway between `d`'s zone spot and the one `closer` left, with the ball where `d`
    reads `man` (`read_point`)."""
    ball = zone_ball(state, read_point(state, d, man))
    home = zone_home(state, state.team(d.team), ball)
    a, b = home[d.id], home[closer.id]
    return Point((a.x + b.x) / 2, (a.y + b.y) / 2)


def zone_backfill(state: GameState, hz: int) -> GameState:
    """The zone's backfill behind its closer (module docstring): after the zone's targets,
    the cheapest of the rest who has read the closeout (`pick_backfill`, from its start)
    splits his spot and the closer's."""
    defending = state.offense.opponent
    if state.transition or state.calls[defending] is not Scheme.ZONE_2_3:
        return state
    closer = next((d for d in state.team(defending) if d.closing is not None), None)
    if closer is None:
        return state
    man = state.player(closer.closing[0])
    picked = pick_backfill(state, closer.closing[1], hz, {closer.id},
                           lambda d: zone_spot_read(state, d, closer, man))
    if picked is None:
        return state
    back, spot = picked
    return replace(state, players=tuple(replace(p, target=spot) if p.id == back.id else p
                                        for p in state.players))


def end_help(state: GameState) -> tuple[GameState, list[Event]]:
    """The drive is over: the helper, rotator and backfill trade men if that saves them
    time, or race a kick-out (`trade`)."""
    h, state = state.helping, replace(state, helping=None)
    return trade(state, h.helper, h.rotator, h.backfill)


def trade(state: GameState, left: str | None, rotator: str | None,
          backfill: str | None = None) -> tuple[GameState, list[Event]]:
    """The defender who `left` his man and the `rotator` who picked him up trade men, if
    that saves them time (`swaps.saving`). On a pass to one of their men, or the
    `backfill`'s, it is a race instead (`load.scramble`), run by all of them: the first to
    the catch takes him, the rest the men left; size is sorted out later."""
    if left is None or rotator is None:
        return state, []
    a, b = state.player(left), state.player(rotator)
    if a.team is state.offense or a.assignment is None or b.assignment is None:
        return state, []
    ids = [a.id, b.id] + ([backfill] if backfill is not None else [])
    men = [state.player(i).assignment for i in ids]
    ball = state.ball
    if isinstance(ball, BallInFlight) and ball.receiver in men:
        return scramble(state, ids, ball.receiver)  # on a pass, the race
    if saving(state, a, b) <= 0.0:
        return state, []
    traded = {a.id: replace(a, assignment=b.assignment, man_seen=None),
              b.id: replace(b, assignment=a.assignment, man_seen=None)}
    state = replace(state, players=tuple(traded.get(p.id, p) for p in state.players))
    return state, [Scrambled(state.tick, a.id, b.id)]


def steer(state: GameState, holder: Player) -> GameState:
    """Point the helper at his spot on the drive (`chase_spot`), the rotator at the
    helper's man and the backfill between his man and the rotator's."""
    h = state.helping
    targets = {}
    if h.helper is not None:
        helper = state.player(h.helper)
        targets[helper.id] = chase_spot(helper, holder, state.basket)
        if h.rotator is not None and helper.assignment is not None:
            targets[h.rotator] = rotate_spot(state, state.player(helper.assignment))
        if h.backfill is not None and state.player(h.rotator).assignment is not None:
            back = state.player(h.backfill)
            if back.assignment is not None:
                targets[back.id] = backfill_spot(state, back, state.player(h.rotator).assignment)
    return replace(state, players=tuple(replace(p, target=targets[p.id]) if p.id in targets else p
                                        for p in state.players))


def frozen(state: GameState, helper: str | None) -> bool:
    """The helper is held (beaten by the driver too, or caught on a screen): he is out of
    the play, and the drive is loose again for the next defender to stop."""
    return helper is not None and state.player(helper).held_until > state.tick


def help_the_ball(state: GameState, hz: int) -> tuple[GameState, list[Event]]:
    """Start, advance or end the help episode, and steer the helper, the rotator and the
    backfill. Runs after the scheme and transition targets and overrides them."""
    holder, events = loose(state), []
    if state.helping is not None and (holder is None or holder.id != state.helping.holder):
        state, events = end_help(state)
    if state.helping is not None and frozen(state, state.helping.helper):
        state = replace(state, helping=Helping(state.helping.holder, state.tick))
    if holder is None:
        return state, events
    h = state.helping
    if h is None:
        if ball_defender(state) is not None and beaten(state, holder):
            return state, events
        h = Helping(holder.id, state.tick)
    if h.helper is None:
        d = pick_helper(state, h, holder, hz)
        if d is not None:
            h = replace(h, helper=d.id, helped_at=state.tick)
            events.append(Helped(state.tick, d.id, holder.id))
    elif h.rotator is None:
        d = pick_rotator(state, h, holder, hz)
        if d is not None:
            h = replace(h, rotator=d.id, rotated_at=state.tick)
            events.append(Rotated(state.tick, d.id, state.player(h.helper).assignment))
    elif h.backfill is None:
        d = backfill_rotation(state, h, holder, hz)
        if d is not None:
            h = replace(h, backfill=d.id)
            events.append(Backfilled(state.tick, d.id, state.player(h.rotator).assignment))
    state = replace(state, helping=h)
    return steer(state, holder), events
