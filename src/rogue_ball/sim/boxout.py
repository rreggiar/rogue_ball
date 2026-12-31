"""Box-outs: on a miss, a defender gets between a crasher and the ball and holds him off.

While a shot is up or the ball is loose off the rim (a free throw's too, from the lane
spots), each of the shooting team's crashers draws a box-out. While the shot is
up the crashers are the glass call's (sim/glass.py); once the ball is loose they are the
men still going for it (sim/rebounding.py `crashers`). The box-out comes from the
defender guarding him if that defender is within BOX_REACH of him, else from the nearest
free defender within BOX_REACH who is near the paint (BOX_PAINT of the rim). A defender
who releases for the break (rebounding.release_targets) boxes nobody: that is the trade.

A box-out is the boxer's own read and run. He reads the miss (`has_read`) once he sees the
ball (sim/vision.py `sees`) and has had his read time since it went up (or, for a man
going after a carom he was not crashing for, since it came off the rim): his reaction time
(sim/reaction.py, his awareness) shortened by his rebounding (READ_K), so a good
rebounder finds his man first. Until then he plays his defense and boxes nobody. He runs
to his man as hard as his motor takes him (sim/gait.py `effort`, in sim/movement.py
`gait_shares`), and turns his back into him (sim/hips.py `hips_target`).

No roll decides it. Every boxer runs for his man's ball side (the rim while the shot is
up, the landing spot once it is loose), touching him, met where the crasher is going
rather than chased (`box_spot`), until the ball comes down. He seals him (`held`) when
he touches him (within SEAL_GAP) with the man behind the line through his hips (sim/hips.py
`hip_past`): his back to him, watching the ball. The seal holds until the man gets his own
hips past the boxer's or comes off him. A sealed man meets him by
braced weight (sim/contact.py): he cannot run through him, only around. Until the
boxer gets there, or once the crasher gets his hips by on his way round, the
boxer has his back to a man he is not holding: he is bumped aside as blind and the
crasher runs on. Beating a box-out is that geometry: the boxer's legs (sliding with his
hips to the ball, sim/hips.py `in_gait`) against the crasher's run and the boxer's
weight and strength against his. BoxedOut marks each seal and each beat. Where the
bodies end up is the board (sim/rebounding.py). Once the ball is down, the boxers go
for it.
"""

from rogue_ball.court import Point
from rogue_ball.fastcopy import replace
from rogue_ball.sim.events import BoxedOut, Event
from rogue_ball.sim.glass import glass_roles
from rogue_ball.sim.hips import hip_past
from rogue_ball.sim.profile import tilt
from rogue_ball.sim.reaction import reaction_ticks
from rogue_ball.sim.rebounding import crashers, release_targets
from rogue_ball.sim.state import BallLoose, BallShot, BoxingOut, GameState, Player, ball_position
from rogue_ball.sim.vision import sees

BOX_REACH = 8.0  # feet from a crasher: a defender this close can box him out
BOX_PAINT = 16.0  # feet from the rim: a defender this close boxes out a crasher he is not guarding
SEAL_GAP = 0.5  # feet between bodies within which a boxer is still on his man (an arm bar)
READ_K = 1.0  # placeholder: rebounding's tilt on his read time, x0.61 worst .. x1.65 best
READ_HZ = 20  # sim ticks a second (sim/step.py TICK_HZ), for the read clock


def read_ticks(defender: Player) -> int:
    """Ticks `defender` takes to read a miss: his reaction time (awareness), shorter the
    better a rebounder he is."""
    return round(reaction_ticks(defender, READ_HZ) / tilt(defender.profile.rebounding, READ_K))


def has_read(state: GameState, defender: Player) -> bool:
    """`defender` has read the miss: he sees the ball and has had his `read_ticks` since it
    was launched (the shot, or the carom off the rim). A missed free throw he has watched
    all the way from the line, longer than any read."""
    ball = state.ball
    watched = isinstance(ball, BallLoose) and ball.free_throw
    read = watched or state.tick - ball.launch_tick >= read_ticks(defender)
    return read and sees(defender, ball_position(state))


def _crashing(state: GameState) -> list[Player]:
    """The shooting team's men the defense must box out now."""
    ball = state.ball
    if isinstance(ball, BallShot):
        return glass_roles(state, ball.shooter, ball.start.distance_to(ball.end))[0]
    going = crashers(state)
    return [p for p in state.team(state.offense) if p.id in going]


def sealed(defender: Player, man: Player, held: bool) -> bool:
    """`defender` has `man` sealed: touching him (within SEAL_GAP) with him behind his hips.
    A seal he `held` holds until the man gets his own hips past him (`hip_past` the other
    way) or off him."""
    gap = defender.position.distance_to(man.position) - defender.body.radius - man.body.radius
    if gap > SEAL_GAP:
        return False
    return not hip_past(man, defender) if held else hip_past(defender, man)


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


def box_out(state: GameState) -> tuple[GameState, list[Event]]:
    """Keep, start and hold the box-outs (after the targets for the miss are set): each
    boxer is `sealed` or not by where the bodies are; BoxedOut marks each change."""
    ball = state.ball
    live = isinstance(ball, BallShot) or (isinstance(ball, BallLoose) and not ball.race)
    if not live:
        return (replace(state, boxing=()) if state.boxing else state), []
    crashing = {p.id for p in _crashing(state)}
    releasing = set(release_targets(state, crashers(state))) if isinstance(ball, BallLoose) else set()
    kept = [b for b in state.boxing if b.man in crashing and b.defender not in releasing]
    taken = {b.defender for b in kept}
    boxed = {b.man for b in kept}
    unboxed = [p for p in state.team(state.offense) if p.id in crashing and p.id not in boxed]
    for man in sorted(unboxed, key=lambda p: p.position.distance_to(state.basket)):
        free = [d for d in state.team(state.offense.opponent)
                if d.id not in taken and d.id not in releasing and has_read(state, d)]
        defender = _boxer(state, man, free)
        if defender is None:
            continue
        kept.append(BoxingOut(defender.id, man.id, False))
        taken.add(defender.id)
    events: list[Event] = []
    boxing = []
    for b in kept:
        held = sealed(state.player(b.defender), state.player(b.man), b.held)
        if held != b.held:
            events.append(BoxedOut(state.tick, b.defender, b.man, held))
        boxing.append(BoxingOut(b.defender, b.man, held))
    state = replace(state, boxing=tuple(boxing))
    if isinstance(ball, BallLoose) and state.tick >= ball.arrival_tick:
        return state, events  # the ball is down: the boxers go for it
    toward = ball.end
    spots = {b.defender: box_spot(state.player(b.man), state.player(b.defender), toward)
             for b in boxing}
    players = tuple(replace(p, target=spots[p.id], route=()) if p.id in spots else p
                    for p in state.players)
    return replace(state, players=players), events
