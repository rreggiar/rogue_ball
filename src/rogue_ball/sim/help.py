"""Help defense: stopping a ball that has beaten its man, at the cost of leaving another,
and the rotation that covers the man left open.

A drive is loose when its handler is driving at the rim (`transition.driving_at_rim`), is
nearer the rim than his assigned defender (`beaten`), and nobody is in front of him
(`onball.ball_defender`). A drop big or a man sagging in the paint is not help by standing
there: he keeps guarding his own man and drifts out of the path. He is the cheapest
helper (little run), so he is usually the one sent, and steered, into the path. With
nobody on the ball yet, early in a break, the transition stopper and protector are the
help (sim/transition.py), so this does not fire.
The episode (`state.helping`) lasts while the same handler is still driving past his man.

Help. Each off-ball defender notices the loose drive after his reaction time (REACT_TIME,
shorter for an aware one). Of those who have noticed, the one who helps is the cheapest:
his run to his meet spot plus what leaving his man costs, if that fits HELP_BUDGET. His
meet spot is the farthest point of the driver's path he reaches HELP_LEAD before the
driver (so he is set there; never deeper than HELP_FLOOR); a defender who beats the
driver to none of it, such as one trailing the play, cannot help. In front of the driver
he is the ball's defender like any other (sim/onball.py): he duels and contests.

Rotation. Once help has gone, the others notice after their own reaction time (counted
from the help) and the cheapest, by the same budget, leaves his man to pick up the
helper's: he goes ROTATE_GAP goal side of him.

Leaving a man costs LEAVE_COST × the rating that man shoots with from his spot (three
beyond the arc, mid inside it, finishing at the rim), scaled by the team's help call:
stay home makes it dear (help only comes off a poor shooter, and close by), load up cheap.
So the call sets how often help comes; speed, awareness and the duel set how well it does.

Everyone keeps his assignment through the drive: when it ends (a pass, a stop, a shot,
his man back in front), each goes back to his man, and a closeout at full tilt is an unset
contest (sim/readiness.py). That open man is the price of help. If the helper and the
rotator would then rather keep each other's men (`swaps.saving` > 0), they trade
(`Scrambled`); a poor trade gets swapped back later in the half court (sim/swaps.py).
"""

from dataclasses import replace

from rogue_ball.court import Point
from rogue_ball.sim.commands import SetHelp
from rogue_ball.sim.defense import denied, no_deeper
from rogue_ball.sim.events import Event, Helped, HelpSet, Rotated, Scrambled
from rogue_ball.sim.onball import ball_defender
from rogue_ball.sim.profile import tilt
from rogue_ball.sim.shooting import ZONE_SKILL, zone_of
from rogue_ball.sim.state import BallHeld, GameState, Help, Helping, Player
from rogue_ball.sim.swaps import saving
from rogue_ball.sim.transition import driving_at_rim

HELP_FLOOR = 4.0  # feet from the rim: no help spot is deeper than this
HELP_LEAD = 0.25  # seconds the helper must be there before the driver, to be set
LANE_HALF = 3.0  # feet either side of the driver's line to the rim that count as his path
STEP = 1.0  # feet between the points of the driver's path tried as meet spots
LEAVE_COST = 1.0  # seconds per rating point of the man he leaves (average shooter: 0.5 s)
LEAVE_SCALE = {Help.STAY_HOME: 3.0, Help.NORMAL: 1.0, Help.LOAD: 0.25}
HELP_BUDGET = 1.5  # seconds: the most a help or rotation may cost (run + leaving his man)
REACT_TIME = 0.3  # seconds an average defender takes to notice the drive (or the help)
REACT_K = 2.0  # reaction: x0.55 (0.16 s) for the most aware, x1.8 (0.55 s) for the least
ROTATE_GAP = 3.0  # feet goal side of the helper's man the rotator picks him up


def apply_help_call(state: GameState, cmd: SetHelp) -> tuple[GameState, Event]:
    state = replace(state, calls=state.calls.set_help(cmd.team, cmd.help))
    return state, HelpSet(state.tick, str(cmd.team), str(cmd.help))


def beaten(state: GameState, holder: Player) -> bool:
    """The handler has a man and is nearer the rim than he is: he has got past him."""
    to_rim = holder.position.distance_to(state.basket)
    men = [d for d in state.team(holder.team.opponent) if d.assignment == holder.id]
    return bool(men) and all(d.position.distance_to(state.basket) > to_rim for d in men)


def driver(state: GameState) -> Player | None:
    """The handler, if he is driving at the rim past his man."""
    if not isinstance(state.ball, BallHeld):
        return None
    holder = state.player(state.ball.holder)
    if not driving_at_rim(state) or not beaten(state, holder):
        return None
    return holder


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


def meet_spot(defender: Player, holder: Player, rim: Point,
              lead: float = HELP_LEAD) -> Point | None:
    """The farthest point on the driver's line to the rim that `defender` reaches `lead`
    seconds before the driver does, or None if he beats him to none of it."""
    out = holder.position.distance_to(rim)
    depth = out - STEP
    while depth >= HELP_FLOOR:
        spot = path_point(holder, rim, depth)
        driver_time = (out - depth) / holder.max_speed
        if defender.position.distance_to(spot) / defender.max_speed + lead <= driver_time:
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


def reaction_ticks(defender: Player, hz: int) -> int:
    """Ticks `defender` takes to notice: REACT_TIME, shorter the more aware he is."""
    return round(REACT_TIME / tilt(defender.profile.awareness, REACT_K) * hz)


def leave_cost(state: GameState, defender: Player) -> float:
    """Seconds: what leaving his man open costs, by the rating the man shoots with from his
    spot, scaled by the team's help call."""
    if defender.assignment is None:
        return 0.0
    man = state.player(defender.assignment)
    zone = zone_of(state, man.id)[0]
    call = state.calls.help(defender.team)
    return LEAVE_SCALE[call] * LEAVE_COST * getattr(man.profile, ZONE_SKILL[zone])


def cost(state: GameState, defender: Player, spot: Point) -> float:
    return defender.position.distance_to(spot) / defender.max_speed + leave_cost(state, defender)


def noticed(state: GameState, since: int, hz: int, exclude: set[str | None]) -> list[Player]:
    """Defenders free to help or rotate (not frozen, not in `exclude`, not denying) who
    have had their reaction time since tick `since`."""
    exclude = exclude | {denied(state, state.offense.opponent)} - {None}
    return [d for d in state.team(state.offense.opponent)
            if d.id not in exclude and d.assignment not in exclude and d.held_until <= state.tick
            and state.tick - since >= reaction_ticks(d, hz)]


def pick_helper(state: GameState, h: Helping, holder: Player, hz: int) -> Player | None:
    options = [(d, spot) for d in noticed(state, h.since, hz, {holder.id})
               if (spot := meet_spot(d, holder, state.basket)) is not None]
    options = [(d, spot) for d, spot in options if cost(state, d, spot) <= HELP_BUDGET]
    return min(options, key=lambda o: cost(state, *o), default=(None, None))[0]


def pick_rotator(state: GameState, h: Helping, holder: Player, hz: int) -> Player | None:
    helper = state.player(h.helper)
    if helper.assignment is None:
        return None
    spot = rotate_spot(state, state.player(helper.assignment))
    options = [d for d in noticed(state, h.helped_at, hz, {holder.id, helper.id})
               if d.assignment is not None and cost(state, d, spot) <= HELP_BUDGET]
    return min(options, key=lambda d: cost(state, d, spot), default=None)


def end_help(state: GameState) -> tuple[GameState, list[Event]]:
    """The drive is over: the helper and rotator trade men if that saves them time."""
    h, state = state.helping, replace(state, helping=None)
    return trade(state, h.helper, h.rotator)


def trade(state: GameState, left: str | None, rotator: str | None) -> tuple[GameState, list[Event]]:
    """The defender who `left` his man and the `rotator` who picked him up trade men, if
    that saves them time (`swaps.saving`)."""
    if left is None or rotator is None:
        return state, []
    a, b = state.player(left), state.player(rotator)
    if a.team is state.offense or a.assignment is None or b.assignment is None \
            or saving(state, a, b) <= 0.0:
        return state, []
    traded = {a.id: replace(a, assignment=b.assignment, man_seen=None),
              b.id: replace(b, assignment=a.assignment, man_seen=None)}
    state = replace(state, players=tuple(traded.get(p.id, p) for p in state.players))
    return state, [Scrambled(state.tick, a.id, b.id)]


def steer(state: GameState, holder: Player) -> GameState:
    """Point the helper at his spot on the drive (`chase_spot`) and the rotator at the
    helper's man."""
    h = state.helping
    targets = {}
    if h.helper is not None:
        helper = state.player(h.helper)
        targets[helper.id] = chase_spot(helper, holder, state.basket)
        if h.rotator is not None and helper.assignment is not None:
            targets[h.rotator] = rotate_spot(state, state.player(helper.assignment))
    return replace(state, players=tuple(replace(p, target=targets[p.id]) if p.id in targets else p
                                        for p in state.players))


def help_the_ball(state: GameState, hz: int) -> tuple[GameState, list[Event]]:
    """Start, advance or end the help episode, and steer the helper and the rotator. Runs
    after the scheme and transition targets and overrides them."""
    holder, events = driver(state), []
    if state.helping is not None and (holder is None or holder.id != state.helping.holder):
        state, events = end_help(state)
    if holder is None:
        return state, events
    h = state.helping
    if h is None:
        if ball_defender(state) is not None:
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
            h = replace(h, rotator=d.id)
            events.append(Rotated(state.tick, d.id, state.player(h.helper).assignment))
    state = replace(state, helping=h)
    return steer(state, holder), events
