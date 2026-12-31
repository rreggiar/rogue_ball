"""Box-outs: on a miss, a defender gets between a crasher and the ball and holds him off.

While a shot is up or the ball is loose (not off a free throw: there the lane spots are
already inside), each of the shooting team's crashers draws a box-out. While the shot is
up the crashers are the glass call's (sim/glass.py); once the ball is loose they are the
men still going for it (sim/rebounding.py `crashers`). The box-out comes from the
defender guarding him if that defender is within BOX_REACH of him, else from the nearest
free defender within BOX_REACH who is near the paint (BOX_PAINT of the rim). A defender
who releases for the break (rebounding.release_targets) boxes nobody: that is the trade.

When the box-out starts, the crasher may beat it. An average crasher against an average
defender beats it BEAT_CHANCE of the time; the odds tilt by his rebounding and motor
against the defender's (BEAT_K each). A held box-out puts the defender on his man's ball
side (the rim while the shot is up, the landing spot once it is loose), touching him, until
the ball comes down, met where the crasher is going rather than chased (`box_spot`). Body
contact does the holding (sim/contact.py), by weight: he cannot run through the defender,
only around him. A beaten box-out leaves the defender to his read of the carom. Either
way the position shows up in the board roll (sim/rebounding.py) as grab distance and
nothing else. Once the ball is down, the boxers go for it.
"""

import random

from rogue_ball.court import Point
from rogue_ball.fastcopy import replace
from rogue_ball.sim.events import BoxedOut, Event
from rogue_ball.sim.glass import glass_roles
from rogue_ball.sim.profile import edge
from rogue_ball.sim.rebounding import crashers, release_targets
from rogue_ball.sim.state import BallLoose, BallShot, BoxingOut, GameState, Player

BOX_REACH = 8.0  # feet from a crasher: a defender this close can box him out
BOX_PAINT = 16.0  # feet from the rim: a defender this close boxes out a crasher he is not guarding
BEAT_CHANCE = 0.25  # an average crasher beats an average box-out this often
BEAT_K = 1.5  # rebounding, and motor, his against the defender's: odds x0.22 to x4.5 at the extremes


def _crashing(state: GameState) -> list[Player]:
    """The shooting team's men the defense must box out now."""
    ball = state.ball
    if isinstance(ball, BallShot):
        return glass_roles(state, ball.shooter, ball.start.distance_to(ball.end))[0]
    going = crashers(state)
    return [p for p in state.team(state.offense) if p.id in going]


def beat_chance(man: Player, defender: Player) -> float:
    """How often `man` beats `defender`'s box-out."""
    odds = BEAT_CHANCE / (1.0 - BEAT_CHANCE)
    odds *= edge(man.profile.rebounding, defender.profile.rebounding, BEAT_K)
    odds *= edge(man.profile.motor, defender.profile.motor, BEAT_K)
    return odds / (1.0 + odds)


def _boxer(state: GameState, man: Player, free: list[Player]) -> Player | None:
    """Who boxes `man` out: his defender if near enough, else the nearest free defender
    near the paint."""
    near = [d for d in free if d.position.distance_to(man.position) <= BOX_REACH]
    guarding = [d for d in near if d.assignment == man.id]
    if guarding:
        return guarding[0]
    inside = [d for d in near if d.position.distance_to(state.basket) <= BOX_PAINT]
    return min(inside, key=lambda d: d.position.distance_to(man.position), default=None)


def box_spot(man: Player, defender: Player, ball: Point) -> Point:
    """Touching `man` on his side toward `ball`, where he will be when the defender gets
    there: `man` led by his velocity over the time the defender needs at his top speed. A
    man on the move is met in his path, not chased."""
    t = defender.position.distance_to(man.position) / defender.max_speed
    at = Point(man.position.x + man.velocity.x * t, man.position.y + man.velocity.y * t)
    away = at.distance_to(ball)
    gap = man.body.radius + defender.body.radius
    if away <= gap:
        return ball
    f = gap / away
    return Point(at.x + (ball.x - at.x) * f, at.y + (ball.y - at.y) * f)


def box_out(state: GameState, rng: random.Random) -> tuple[GameState, list[Event]]:
    """Keep, start and hold the box-outs (after the targets for the miss are set)."""
    ball = state.ball
    live = isinstance(ball, BallShot) or (isinstance(ball, BallLoose) and not ball.free_throw
                                           and not ball.race)
    if not live:
        return (replace(state, boxing=()) if state.boxing else state), []
    crashing = {p.id for p in _crashing(state)}
    releasing = set(release_targets(state, crashers(state))) if isinstance(ball, BallLoose) else set()
    kept = [b for b in state.boxing if b.man in crashing and b.defender not in releasing]
    taken = {b.defender for b in kept}
    boxed = {b.man for b in kept}
    events: list[Event] = []
    unboxed = [p for p in state.team(state.offense) if p.id in crashing and p.id not in boxed]
    for man in sorted(unboxed, key=lambda p: p.position.distance_to(state.basket)):
        free = [d for d in state.team(state.offense.opponent)
                if d.id not in taken and d.id not in releasing]
        defender = _boxer(state, man, free)
        if defender is None:
            continue
        held = rng.random() >= beat_chance(man, defender)
        kept.append(BoxingOut(defender.id, man.id, held))
        taken.add(defender.id)
        events.append(BoxedOut(state.tick, defender.id, man.id, held))
    state = replace(state, boxing=tuple(kept))
    if isinstance(ball, BallLoose) and state.tick >= ball.arrival_tick:
        return state, events  # the ball is down: the boxers go for it
    toward = ball.end
    spots = {b.defender: box_spot(state.player(b.man), state.player(b.defender), toward)
             for b in kept if b.held}
    players = tuple(replace(p, target=spots[p.id], route=()) if p.id in spots else p
                    for p in state.players)
    return replace(state, players=players), events
