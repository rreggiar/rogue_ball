"""Breaks: getting the ball up the floor after it changes hands.

Outlet. While a teammate holds the ball in the backcourt in transition (a defensive
rebounder, say), the 1 releases to the outlet spot: the free-throw line extended on the
ball's side, near the sideline, at the end where the ball is. Once he has the ball, or the
ball is over half court, he heads for his alignment spot, the ball in his hands where his
handler takes it (sim/carrying.py). If the 1 rebounds, he brings it up himself. The outlet pass is the holder's decision (a `Pass` like any other).

The outlet man is the team's primary handler (sim/handlers.py), the 1 by default.

Pace. A team's standing call (`SetPace`), push or pull. Pull brings the ball up into the
alignment at the normal pace. Push: the sprint (`PUSH_SPRINT` times its
speed) is the new offense's while in transition, taken by the ball and by lane fillers
racing their defenders (sim/movement.py `racing`), the 2 and 3 fill the corner lanes on their alignment side and
a big (the 4, or the 5 if the 4 has the ball) runs to the rim. The big flows on to his
alignment spot; the corner runners stay in the corners, the last spots to empty, and the
half court's spacing (sim/spacing.py) fills the shape around them (coordinator,
2026-12-21: corner men were filling the corner lane, then lifting out of it as the ball
came up). Lanes are filled once the ball is live (a rebound, a steal, the throw-in
after a make), by runners still in the backcourt. A runner who catches the ball (a
throw-ahead) stops filling his lane; where he takes it is his handler's call. Push will cost stamina, and defenses will counter it (get back, press).

Running up. In transition, a man with no job whose target is still in the backcourt (the
one who gave the ball up there, as the rebounder who throws the outlet) heads for his
alignment spot (`run_up`).

Numbers. In transition, the attackers level with or ahead of the ball (the handler
included) against the defenders between the ball and the rim: a 3 on 2. It is information
for the handler; attacking it stays his call.
"""

from rogue_ball import court
from rogue_ball.court import Point
from rogue_ball.fastcopy import replace
from rogue_ball.sim.alignments import CORNER_R
from rogue_ball.sim.commands import SetPace
from rogue_ball.sim.events import PaceSet
from rogue_ball.sim.handlers import primary
from rogue_ball.sim.possession import in_frontcourt, spot_for
from rogue_ball.sim.profile import tilt
from rogue_ball.sim.setup import BASKETS, spot_from_rim
from rogue_ball.sim.state import BallHeld, BallInFlight, GameState, Pace, Player, Team

OUTLET_FROM_SIDELINE = 4.0  # feet in from the sideline
OUTLET_TOP = court.RIM_FROM_BASELINE + court.THREE_POINT_RADIUS  # 29 ft: the top of the key
PUSH_SPRINT = 1.25  # speed multiple of an average player in a sprint (push, get back)
SPRINT_MOTOR_K = 1.0  # the extra over a jog: 0.15 for no motor, 0.41 for the most
CORNER_LANE = CORNER_R  # (feet from the rim, degrees), mirrored to the runner's side: a
#   foot behind the corner three's line (22 ft), as the half court's corner spot; at 22 ft
#   he stood on the line, and a kick-out to him was a long two
RIM_LANE = (4.0, 0.0)  # in front of the rim
LEVEL_WITH_BALL = 3.0  # feet behind the ball an attacker still counts as in the break


def sprint_multiple(player: Player) -> float:
    """How much faster than his own pace a player runs in a sprint: effort, so motor."""
    return 1.0 + (PUSH_SPRINT - 1.0) * tilt(player.profile.motor, SPRINT_MOTOR_K)


def outlet_man(state: GameState, team: Team) -> str:
    """`team`'s outlet man: its primary handler (sim/handlers.py)."""
    return primary(state, team)


def outlet_spot(state: GameState, side_y: float) -> Point:
    """The outlet spot at the offense's backcourt end, on the side of `side_y`."""
    return outlet_spot_at(BASKETS[state.offense.opponent], side_y)  # the end it comes from


def outlet_spot_at(rim: Point, side_y: float) -> Point:
    """The outlet spot at `rim`'s end, on the side of `side_y`."""
    toward_center = 1.0 if rim.x < court.HALF_LENGTH else -1.0
    baseline = rim.x - court.RIM_FROM_BASELINE * toward_center
    x = baseline + court.FREE_THROW_LINE_FROM_BASELINE * toward_center
    near = side_y < court.WIDTH / 2
    y = OUTLET_FROM_SIDELINE if near else court.WIDTH - OUTLET_FROM_SIDELINE
    return Point(x, y)


def wants_outlet(state: GameState) -> bool:
    """A teammate of the outlet man holds the ball in the backcourt, in transition, not yet
    up the floor past the top of the key at the end it comes from (the arc's top,
    OUTLET_TOP feet off the baseline). Past it, the outlet spot, at the free throw line
    extended, is well behind him: a pass back to it gives up ground the ball has already
    made (user log cnswing.jsonl, ticks 3851 and 5265: a guard who had brought it to 40 ft
    threw 27 ft back to the 1 at the outlet spot, near the baseline with nobody on him;
    9633, a rebounder from 36 ft)."""
    ball = state.ball
    if not (state.transition and isinstance(ball, BallHeld)):
        return False
    holder = state.player(ball.holder)
    if holder.id == outlet_man(state, state.offense) or in_frontcourt(state, holder):
        return False
    end = BASKETS[state.offense.opponent]  # the end the ball comes from
    return court.from_baseline(holder.position, end) <= OUTLET_TOP


def outlet_targets(state: GameState) -> GameState:
    """The outlet man goes to the outlet spot while the outlet is on, else (if he was
    there for it) on to his alignment spot. A running play leaves him alone."""
    if state.play is not None:
        return state
    man = state.player(outlet_man(state, state.offense))
    if isinstance(state.ball, BallHeld) and state.ball.holder == man.id:
        return state  # the ball is in his hands: his handler takes him on
    if wants_outlet(state):
        target = outlet_spot(state, state.player(state.ball.holder).position.y)
    elif man.target in (outlet_spot(state, 0.0), outlet_spot(state, court.WIDTH)):
        target = spot_for(state, man)
    else:
        return state
    if target == man.target:
        return state
    return replace(state, players=tuple(replace(p, target=target) if p.id == man.id else p
                                        for p in state.players))


def run_up(state: GameState) -> GameState:
    """In transition, an offensive man with no job (not the ball or its receiver; no
    screen, roll or route; not the outlet man while the outlet is on, `outlet_targets`)
    whose target is still in the backcourt heads for his alignment spot. That is the man
    who gave the ball up there: the possession's start sent everyone but him (user log
    assists02.jsonl, 2026-12-26: a rebounder who threw the outlet where he caught the
    board stood there 4-6 s). The lanes, on a push, come after (`fill_lanes`). A running
    play leaves them alone."""
    if not state.transition or state.play is not None \
            or not isinstance(state.ball, BallHeld | BallInFlight):
        return state
    ball = state.ball  # the man with it, or the one it is thrown to, has his job
    holder = ball.holder if isinstance(ball, BallHeld) else ball.receiver
    outlet = outlet_man(state, state.offense) if wants_outlet(state) else None

    def idle(p: Player) -> bool:
        return (p.team is state.offense and p.id not in (holder, outlet)
                and p.screen_for is None and not p.rolling and not p.route
                and not in_frontcourt(state, replace(p, position=p.target)))

    return replace(state, players=tuple(replace(p, target=spot_for(state, p)) if idle(p) else p
                                        for p in state.players))


def apply_pace_call(state: GameState, cmd: SetPace) -> tuple[GameState, PaceSet]:
    state = replace(state, pace=state.pace.set(cmd.team, cmd.pace))
    return state, PaceSet(state.tick, str(cmd.team), str(cmd.pace))


def pushing(state: GameState) -> bool:
    """The offense is pushing the ball up: in transition with a push call."""
    return state.transition and state.pace[state.offense] is Pace.PUSH


def _lane(state: GameState, p: Player, holder: str | None) -> Point | None:
    """Where `p` runs on a push, or None if he has no lane (the 1, the trailer, the ball)."""
    slot = int(p.id.split("-")[1])
    rim_runner = 5 if holder == f"{p.team}-4" else 4
    if p.id == holder or slot not in (2, 3, rim_runner):
        return None
    if slot == rim_runner:
        return spot_from_rim(state.basket, *RIM_LANE)
    spot = spot_for(state, p)
    return corner_lane(state.basket, spot.y if spot.y != state.basket.y else p.position.y)


def corner_lane(rim: Point, side_y: float) -> Point:
    """The corner lane at `rim`'s end on the side of `side_y`."""
    distance, angle = CORNER_LANE
    corner = spot_from_rim(rim, distance, angle)
    if (corner.y > rim.y) != (side_y > rim.y):
        corner = spot_from_rim(rim, distance, -angle)
    return corner


def _off_lane_with_ball(state: GameState) -> GameState:
    """A runner who has the ball stops filling his lane."""
    if not isinstance(state.ball, BallHeld):
        return state
    holder = state.player(state.ball.holder)
    if holder.target != _lane(state, holder, None):
        return state
    return replace(state, players=tuple(
        replace(p, target=p.pull_up, route=()) if p.id == holder.id else p
        for p in state.players))


def fill_lanes(state: GameState) -> GameState:
    """On a push with a live ball, runners still in the backcourt take their lanes, then
    their alignment spots; one who gets the ball leaves his lane. A running play leaves
    them alone."""
    if state.transition and state.play is None:
        state = _off_lane_with_ball(state)
    if not pushing(state) or state.play is not None \
            or not isinstance(state.ball, BallHeld | BallInFlight):
        return state
    holder = state.ball.holder if isinstance(state.ball, BallHeld) else None
    players = []
    for p in state.players:
        lane = _lane(state, p, holder) if p.team is state.offense else None
        if lane is not None and p.target != lane and not p.route \
                and not in_frontcourt(state, p):
            rim_lane = lane == spot_from_rim(state.basket, *RIM_LANE)
            onward = (spot_for(state, p),) if rim_lane else ()
            p = replace(p, target=lane, route=onward)  # the big flows on; corners stay
        players.append(p)
    return replace(state, players=tuple(players))


def numbers(state: GameState) -> tuple[int, int] | None:
    """(attackers, defenders) in the break while the ball is held in transition, else None.
    Depth is distance from the attacked rim along the court."""
    if not (state.transition and isinstance(state.ball, BallHeld)):
        return None
    def depth(p: Player) -> float:
        return abs(p.position.x - state.basket.x)
    ball = depth(state.player(state.ball.holder))
    attackers = sum(depth(p) <= ball + LEVEL_WITH_BALL for p in state.team(state.offense))
    defenders = sum(depth(p) < ball for p in state.team(state.offense.opponent))
    return attackers, defenders
