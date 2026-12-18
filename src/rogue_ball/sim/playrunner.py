"""Runs the offense's called play, one step at a time, by moving players.

Roles are cast when the play is called: role 1 is the ball handler (the receiver if a
pass is in the air), and the caller's chosen screeners take the play's screener roles in
order, his chosen hand-off receivers its receiver roles. Every other role goes to its own slot if that player is free, else to whoever is
left. So a pick and roll always screens for the man with the ball. The cast holds until
the play ends.

A step fires when its trigger holds: `start` at once, `screen_set` when that role's screen
is set, `screen_used` once the player he screens for has come level with him (no farther
from the rim) or has picked up his dribble short of it (the screen is spent: the play
moves on and the screener becomes his outlet), `after` once enough seconds have passed since the step before,
`arrived` once that role has reached where he was sent (ARRIVED), `handed_off` once that
role has handed the ball off and the receiver has turned the corner. A `handoff` action sends
the receiver at the ball handler (sim/handoff.py); handing it over stays the caller's.
`attack` once that role drives at the rim with the ball (an isolation's clear-out holds until
he goes; if the ball leaves him first, a pass or a pull-up, the play is over: `PlayEnded`). A step whose
screen trigger has not held within its PATIENCE (the screen never got there, or was never
used), or whose ball screen the handler gave up by passing it on (a teammate has caught it:
user, 2026-12-17, plays ran on without the ball), breaks the play (`PlayBroken`): its screens are released and
the floor is spaced again (sim/spacing.py), rather than a cast left standing where the
play put them. The play only moves players; every other
command stays available while it runs. It ends after its last step,
when another play is called, or with the possession (a new possession starts with none).
A play that ends in transition (a drag screen, say) sends its free players on to their
alignment spots.

A play is written for the right side of the floor and runs mirrored (screen sides and
spots) on the left: the side the ball is on when it is called (an off-ball play: the side
its cutter is on, user 2026-12-18), or, with him in the middle (within CENTER_BAND of the
rim-to-half-court line), the side the set leans to.
A ball screen on a wing is set on the handler's middle side, whatever side the play
names, so it sends him middle (user, 2026-12-15).
"""

import logging
from dataclasses import replace

from rogue_ball import court
from rogue_ball.court import Point
from rogue_ball.sim.alignments import hand
from rogue_ball.sim.commands import CallPlay, PostUp
from rogue_ball.sim.driving import CUT_STOP, DRIVE_STOP, drive_target
from rogue_ball.sim.events import (
    CommandRejected,
    Event,
    PlayBroken,
    PlayCalled,
    PlayEnded,
    PlayStepped,
)
from rogue_ball.sim.handoff import handed_off, start_handoff
from rogue_ball.sim.offscreens import come_off
from rogue_ball.sim.plays import PlayAction, Trigger
from rogue_ball.sim.possession import slot_spot, to_spots
from rogue_ball.sim.post import apply_post_up
from rogue_ball.sim.screens import end_screen
from rogue_ball.sim.setup import spot_from_rim
from rogue_ball.sim.state import BallHeld, BallInFlight, GameState, Player, RunningPlay

log = logging.getLogger(__name__)

PAST_SCREEN = 6.0  # feet the handler runs beyond his screener
BERTH = 3.0  # feet wide of his screener's hip a handler with no feel for it comes off (`berth`)
SHORT_ROLL = 14.0  # feet from the rim a short roll stops: the free-throw line, in the middle
RUB_OFF = 3.5  # feet: a cutter this near an off-ball screener has come off him
CENTER_BAND = 5.0  # feet either side of the middle of the floor: the ball is in the middle
# Seconds a step waits on its screen before the play is broken (computer v computer, 64 games:
# a screen is set within a median 2.4 s, p90 5 s; a set screen is used within 0.5 s, p90 1.4 s).
# An isolation's attack: placeholder seconds of size-up before the floor is spaced again.
PATIENCE = {"screen_set": 6.0, "screen_used": 3.0, "arrived": 6.0, "handed_off": 6.0,
            "attack": 8.0}
ARRIVED = 1.5  # feet from where he was sent: an `arrived` trigger holds


def apply_play_call(state: GameState, cmd: CallPlay) -> tuple[GameState, Event]:
    if cmd.team is not state.offense:
        return state, CommandRejected(state.tick, repr(cmd), "only the offense calls plays")
    roles = cmd.play.screener_roles
    handler = _handler(state)
    if cmd.screeners and (len(cmd.screeners) != len(roles)
                          or len(set(cmd.screeners)) != len(cmd.screeners)
                          or handler in cmd.screeners
                          or any(state.player(s).team is not cmd.team for s in cmd.screeners)):
        return state, CommandRejected(
            state.tick, repr(cmd), f"needs {len(roles)} different screeners, not the handler")
    takers = cmd.play.receiver_roles
    if cmd.receivers and (len(cmd.receivers) != len(takers)
                          or len(set(cmd.receivers)) != len(cmd.receivers)
                          or handler in cmd.receivers
                          or set(cmd.receivers) & set(cmd.screeners)
                          or any(state.player(r).team is not cmd.team for r in cmd.receivers)):
        return state, CommandRejected(
            state.tick, repr(cmd), f"needs {len(takers)} different receivers, not the handler")
    for p in state.team(state.offense):
        if p.screen_for is not None:
            state = end_screen(state, p.id)
    chosen = dict(zip(roles, cmd.screeners, strict=False))
    chosen.update(zip(takers, cmd.receivers, strict=False))
    players = cast(state, chosen)
    # an off-ball play runs on its cutter's side of the floor, the ball's otherwise
    sided = players[cmd.play.cutter_roles[0] - 1] if cmd.play.cutter_roles else handler
    running = RunningPlay(cmd.play, index=0, step_tick=state.tick,
                          cast=players, hand=play_hand(state, sided))
    log.debug("%s cast %s", cmd.play.name, running.cast)
    return replace(state, play=running), PlayCalled(state.tick, str(cmd.team), cmd.play.name)


def play_hand(state: GameState, sided: str | None) -> int:
    """+1 to run the play as written (right side), -1 mirrored: the side of the floor
    `sided` is on (the ball handler, or an off-ball play's cutter), or the set's hand with
    him in the middle."""
    if sided is not None:
        right = _to_the_right(state, sided)
        if abs(right) > CENTER_BAND:
            return 1 if right > 0 else -1
    return hand(state.alignment[state.offense])


def _to_the_right(state: GameState, pid: str) -> float:
    """Feet the player stands to the attacker's right of the middle (setup.spot_from_rim)."""
    rim, at = state.basket, state.player(pid).position
    toward_center = 1.0 if rim.x < court.HALF_LENGTH else -1.0
    return (at.y - rim.y) * toward_center


def _screen_side(state: GameState, action: PlayAction, mirrored: bool) -> str:
    """The side to screen on: the play's (mirrored with it), except a ball screen on a
    wing, set on the handler's middle side. On the right wing his left is the middle."""
    screened = _role_id(state, action.screen_for)
    if action.side != "behind" and screened == _handler(state):
        right = _to_the_right(state, screened)
        if abs(right) > CENTER_BAND:
            return "left" if right > 0 else "right"
    return MIRRORED_SIDE[action.side] if mirrored else action.side


def _handler(state: GameState) -> str | None:
    ball = state.ball
    return (ball.holder if isinstance(ball, BallHeld)
            else ball.receiver if isinstance(ball, BallInFlight) else None)


def cast(state: GameState, chosen: dict[int, str] | None = None) -> tuple[str, ...]:
    """Player ids for roles 1-5: the handler in role 1, `chosen` (role -> id) next, then
    every other role to its own slot if free, else to the first player left."""
    roles: dict[int, str] = dict(chosen or {})
    handler = _handler(state)
    if handler is not None and handler.startswith(f"{state.offense}-"):
        roles[1] = handler
    free = [f"{state.offense}-{slot}" for slot in range(1, 6)]
    free = [pid for pid in free if pid not in roles.values()]
    for role in range(1, 6):
        own = f"{state.offense}-{role}"
        if role not in roles and own in free:
            roles[role] = own
            free.remove(own)
    for role in range(1, 6):
        if role not in roles:
            roles[role] = free.pop(0)
    return tuple(roles[r] for r in range(1, 6))


def _role_id(state: GameState, role: int) -> str:
    return state.play.cast[role - 1]


def _triggered(state: GameState, running: RunningPlay, trigger: Trigger, tick_hz: int) -> bool:
    if trigger.kind == "start":
        return True
    if trigger.kind == "screen_set":
        return state.player(_role_id(state, trigger.by)).screen_set
    if trigger.kind == "screen_used":
        return _screen_used(state, state.player(_role_id(state, trigger.by)))
    if trigger.kind == "arrived":
        me = state.player(_role_id(state, trigger.by))
        return not me.route and me.position.distance_to(me.target) <= ARRIVED
    if trigger.kind == "handed_off":
        return handed_off(state, state.player(_role_id(state, trigger.by)))
    if trigger.kind == "attack":
        return _has_ball(state, _role_id(state, trigger.by)) and \
            state.player(_role_id(state, trigger.by)).target.distance_to(state.basket) \
            <= DRIVE_STOP + 0.5
    return state.tick - running.step_tick >= round(trigger.seconds * tick_hz)


def _screen_used(state: GameState, screener: Player) -> bool:
    """The player he screens for has come level with him (no farther from the rim), or
    holds the ball with his dribble picked up and so can't come any farther. An off-ball
    screen at a spot (a pin-down runs away from the rim) is used once he has come within
    RUB_OFF of the screener."""
    if not screener.screen_set:
        return False
    if screener.screen_at is not None:  # off the ball: he has rubbed off the screener
        return state.player(screener.screen_for).position.distance_to(screener.position) \
            <= RUB_OFF
    ball = state.ball
    if isinstance(ball, BallHeld) and ball.picked_up and ball.holder == screener.screen_for:
        return True
    rim = state.basket
    return state.player(screener.screen_for).position.distance_to(rim) \
        <= screener.position.distance_to(rim)


def _has_ball(state: GameState, pid: str) -> bool:
    return isinstance(state.ball, BallHeld) and state.ball.holder == pid


def _gone(state: GameState, running: RunningPlay, trigger: Trigger) -> bool:
    """The step waits on a role's attack, and the ball has left him (it is neither his nor
    on its way to him): his isolation is over."""
    if trigger.kind != "attack":
        return False
    pid = running.cast[trigger.by - 1]
    coming = isinstance(state.ball, BallInFlight) and state.ball.receiver == pid
    return not (_has_ball(state, pid) or coming)


def _set(state: GameState, pid: str, **changes) -> GameState:
    return replace(state, players=tuple(replace(p, **changes) if p.id == pid else p
                                        for p in state.players))


MIRRORED_SIDE = {"left": "right", "right": "left", "behind": "behind"}


def _apply(state: GameState, action: PlayAction) -> GameState:
    """Carry out one play action; a mirrored play swaps its screen sides and spots."""
    mirrored = state.play.hand < 0
    pid = _role_id(state, action.role)
    me = state.player(pid)
    if action.do == "screen":
        at = None if action.to is None and action.to_slot is None else _spot(state, action)
        return _set(state, pid, screen_for=_role_id(state, action.screen_for),
                    screen_side=_screen_side(state, action, mirrored),
                    screen_set=False, screen_at=at, route=())
    if action.do == "handoff":
        return start_handoff(state, pid, _role_id(state, action.screen_for))
    if action.do == "use_screen":
        screeners = [p for p in state.team(state.offense) if p.screen_for == pid and p.screen_set
                     and (action.off is None or p.id == _role_id(state, action.off))]
        if not screeners:
            log.debug("%s has no set screen to use", pid)
            return state
        if screeners[0].screen_at is not None:  # off the ball: off his hip, out straight,
            if me.came_off == screeners[0].id:  # unless he has made his own read of it
                return state
            return come_off(state, pid, screeners[0], "straight")
        at = screeners[0].position
        d = me.position.distance_to(at) or 1.0
        hip = off_the_hip(state, me, screeners[0])
        past = Point(hip.x + (at.x - me.position.x) / d * PAST_SCREEN,  # on, the line he ran
                     hip.y + (at.y - me.position.y) / d * PAST_SCREEN)
        return _set(state, pid, target=hip, route=(past,))
    if action.do == "post":  # ends his screen; posts where he stands if he has the ball
        posted, event = apply_post_up(state, PostUp(pid))
        log.debug("%s post: %s", pid, event)
        return posted
    if me.screen_for is not None:
        state = end_screen(state, pid)
    if action.do == "roll":
        return _set(state, pid, target=drive_target(me.position, state.basket, CUT_STOP),
                    route=(), rolling=True)
    if action.do == "short_roll":
        return _set(state, pid, target=drive_target(me.position, state.basket, SHORT_ROLL),
                    route=(), rolling=True)
    return _set(state, pid, target=_spot(state, action), route=(), sent=True)  # his part till there


def _spot(state: GameState, action: PlayAction) -> Point:
    """The action's `to` on the floor, mirrored with the play, or its slot's spot."""
    if action.to_slot is not None:  # already on the set's hand: no mirroring
        return slot_spot(state, state.offense, action.to_slot)
    distance, angle = action.to
    return spot_from_rim(state.basket, distance, -angle if state.play.hand < 0 else angle)


def berth(handler: Player) -> float:
    """Feet wide of his screener's hip the handler comes off: shoulder to shoulder for a
    handler with the handle to turn the corner tight and the feel to set his man up for it,
    BERTH wide for one with neither, a lane his man goes over the top through untouched."""
    use = (handler.profile.handle + handler.profile.awareness) / 2
    return BERTH * min(1.0, max(0.0, 1.0 - use))


def off_the_hip(state: GameState, handler: Player, screener: Player) -> Point:
    """Where the handler passes his screener: `berth` feet to the side of him, square to
    his run, on the side away from his own defender (the side the screen walls him off)."""
    at, me = screener.position, handler.position
    run = me.distance_to(at)
    guard = next((d for d in state.team(handler.team.opponent)
                  if d.assignment == handler.id), None)
    if guard is None or run == 0.0:
        return at
    nx, ny = -(at.y - me.y) / run, (at.x - me.x) / run  # square to his run
    if nx * (at.x - guard.position.x) + ny * (at.y - guard.position.y) < 0.0:
        nx, ny = -nx, -ny
    wide = berth(handler)
    return Point(at.x + nx * wide, at.y + ny * wide)


def _abandoned(state: GameState, running: RunningPlay, trigger: Trigger) -> bool:
    """The step waits on a ball screen for the play's handler (role 1), and a teammate has
    caught the ball from him: he moved it on instead of using the screen."""
    if trigger.by is None:
        return False
    handler = running.cast[0]
    screener = state.player(running.cast[trigger.by - 1])
    ball = state.ball
    return (screener.screen_for == handler and isinstance(ball, BallHeld)
            and ball.holder != handler and state.player(ball.holder).team is state.offense)


def _break(state: GameState, running: RunningPlay) -> tuple[GameState, list[Event]]:
    """The play has stalled on a screen: release its screens and end it."""
    log.debug("tick %d: %s broken at step %d", state.tick, running.play.name, running.index + 1)
    for pid in running.cast:
        if state.player(pid).screen_for is not None:
            state = end_screen(state, pid)
    state = replace(state, play=None)
    return state, [PlayBroken(state.tick, running.play.name, running.index + 1)]


def advance_play(state: GameState, tick_hz: int) -> tuple[GameState, list[Event]]:
    """Fire the play's next step if its trigger holds (at most one step per tick)."""
    running = state.play
    if running is None:
        return state, []
    step = running.play.steps[running.index]
    if _abandoned(state, running, step.trigger):
        return _break(state, running)
    if _gone(state, running, step.trigger):
        state = replace(state, play=None)
        return state, [PlayEnded(state.tick, running.play.name)]
    if not _triggered(state, running, step.trigger, tick_hz):
        patience = PATIENCE.get(step.trigger.kind)
        if patience is not None and state.tick - running.step_tick >= round(patience * tick_hz):
            return _break(state, running)
        return state, []
    for action in step.actions:
        state = _apply(state, action)
    events: list[Event] = [PlayStepped(state.tick, running.play.name, running.index + 1)]
    if running.index + 1 == len(running.play.steps):
        events.append(PlayEnded(state.tick, running.play.name))
        state = replace(state, play=None)
        return (to_spots(state, state.offense) if state.transition else state), events
    return replace(state, play=replace(running, index=running.index + 1,
                                       step_tick=state.tick)), events
