"""Low man: the defender two passes away, low on the weak side, sits with a foot in the
paint, so a drive or a roll to the rim meets him there.

While the ball is out on the perimeter in the half court, the man defense sends the
defender of the weak-side corner man (his man below the free-throw line extended, LOW_X,
and out in the corner, CORNER_Y, on the side away from the ball; both corners with the
ball in the middle) to his low spot. With the weak corner empty, the lowest weak-side
defender is the low man: the defenders of the low men TWO_PASSES or more from the ball
(docs/codebase_knowledge.md 3.7: "the weak side defender lowest on the floor"). To his
spot (`low_spot`), where the help literature puts him
(docs/codebase_knowledge.md 3.7): with the ball below the free-throw line (the wing or a
corner), on the rim line, the help-side line down the middle of the lane, a step above the
restricted area (ARC_STEP), where he meets a drive or a roll in front of the rim; with the
ball above it (the top), one foot in the lane on his man's side, LOW_OUT up. His foot in
the lane starts his three-second count: he works it in and out (sim/three_seconds.py
`clear_the_paint`), as low men do.
His plain sag (sim/defense.py) leaves him a step outside it; he goes his help call's
`SHARE` of the way from there: none under stay home, most of the way under normal help,
all of it under load up. By his own awareness (`defense.help_sense`): an unaware one
hugs his man, an aware one sits in the paint. By his pressure, as his sag is
(sim/defense.py): pressing keeps him tight to his man and thins the paint, packing sits
him in it. And by his man's shot from his spot (`leaving.shot_rating`, which prices every
help): off a poor shooter he sits in the paint, on a great one he stays home.

A drive at the rim (`transition.driving_at_rim`) keeps them there: while the handler
drives, the weak corner's defender holds or sinks to his spot instead of drifting back out
to his man as the ball comes inside. The strong corner's stays home: nobody helps off the
strong-side corner (3.7), unless the drive reaches the middle and both corners are weak. He goes back out on the kick, a closeout like any other.

That is all the call does. When the handler beats his man, the help episode
(sim/help.py) sends the cheapest helper, and the low man is often near enough to meet the
drive. The price is his man: the skip to him meets a long closeout (sim/readiness.py).

Defenders with another job are not low men: the ball's, the screener's (his coverage),
a rolling man's, the nail man (sim/nail.py), and the load's low man and splitter
(sim/load.py), who are already in the paint.

The sink. Those spots cover only men low and two passes away. With one corner filled,
the ball high, or the low man pulled away (helping, trapping, loading, at the nail, or a
big out on a hedge), nobody may be home. So, in the same man calls, the rim must always
have a protector: a defender (not the ball's, not one helping or trapping) who reaches
the rim HELP_LEAD before the quickest attack does, the drive of the ball (or of the man
it is passed to) or a roll, as each reads them (`defense.read_point`, by his awareness).
He meets it HELP_FLOOR from the rim, after his reaction time, at his own speed
(`reach_depth`). If no one's target is within his reach of the rim, the weak-side
defender whose target is nearest the rim (`sinker`; not one denying his man) sinks: his target comes in along its
line to the rim to his reach, so he stands on the rim side of the ball and his man, as
deep as the ball's threat needs and no deeper. The ball far out needs no sink; a ball
at 15 ft pulls him to about 10 ft. He goes the same share of the way as a low man: by
the help call, his awareness, his pressure (an undisciplined one gambles up and holds
it less) and his man's shot. The next tick, if he is pulled away, the next one sinks.
The price is his man: the kick-out to him meets a longer closeout (sim/readiness.py).

On the kick-out to his man he closes out by the read, as any man defender does
(sim/closeout.py; user, 2026-12-31: "yes, zone and low man close out by the same read"),
and the chain behind him backfills by skill, as the help chain does (sim/help.py): while
a teammate is closing out, the next sinker is only one who has had his reaction time
since the closeout began (`help.reacting`). Until then the rim is empty.
"""

from rogue_ball import court
from rogue_ball.court import Point
from rogue_ball.fastcopy import replace
from rogue_ball.sim.defense import (
    MIDDLE,
    NORMAL_PRESSURE,
    READ_HZ,
    defender_pressure,
    denied,
    help_sense,
    no_deeper,
    read_point,
)
from rogue_ball.sim.help import HELP_FLOOR, HELP_LEAD, reacting
from rogue_ball.sim.leaving import shot_rating
from rogue_ball.sim.nail import OUT_FROM, _busy, nail_defender
from rogue_ball.sim.profile import AVERAGE
from rogue_ball.sim.reaction import reaction_ticks
from rogue_ball.sim.state import (
    BallHeld,
    BallInFlight,
    GameState,
    Help,
    Player,
    Scheme,
    ball_position,
)
from rogue_ball.sim.transition import driving_at_rim

LOW_X = 14.0  # feet out from the baseline's rim line: below the free-throw line extended
TWO_PASSES = 28.0  # feet from the ball: his man is two passes away
CORNER_Y = 15.0  # feet off the rim's line: nearer the corner three (22) than the lane (8)
LOW_OUT = 6.0  # feet out from the rim, along the baseline axis: the low spot, ball at the top
PAINT_IN = 7.0  # feet off the rim's line: a foot inside the paint (8 ft half-width)
ARC_STEP = 1.0  # placeholder feet past the restricted arc: his spot on the rim line
SHARE = {Help.STAY_HOME: 0.0, Help.NORMAL: 0.8, Help.LOAD: 1.0}  # of the way to the spot


def low_spot(state: GameState, man: Player) -> Point:
    """Where `man`'s low man sits: with the ball below the free-throw line, on the rim line
    a step above the restricted area; with it above, one foot in the lane on `man`'s side,
    LOW_OUT up from the rim."""
    rim = state.basket
    out = 1.0 if rim.x < court.LENGTH / 2 else -1.0
    if court.from_baseline(ball_position(state), rim) < court.FREE_THROW_LINE_FROM_BASELINE:
        return Point(rim.x + out * (court.RESTRICTED_AREA_RADIUS + ARC_STEP), rim.y)
    side = 1.0 if man.position.y >= rim.y else -1.0
    return Point(rim.x + out * LOW_OUT, rim.y + side * PAINT_IN)


def low_men(state: GameState) -> list[Player]:
    """The defenders in their low spots now, if the call and the floor put any there: the
    defender of the weak-side corner man (both corners' with the ball in the middle), on a
    drive too, the strong corner staying home; with the weak corner empty, the defenders of
    the low men two passes away (on a drive, all whose man is low)."""
    defending = state.offense.opponent
    if state.transition or state.calls[defending] is not Scheme.MAN \
            or SHARE[state.calls.help(defending)] == 0.0 or not isinstance(state.ball, BallHeld):
        return []
    holder = state.player(state.ball.holder)
    rim = state.basket
    drive = driving_at_rim(state)
    if not drive and holder.position.distance_to(rim) < OUT_FROM:
        return []
    nailed = nail_defender(state)
    busy = _busy(state) | ({nailed.id} if nailed is not None else set())

    ball_side = holder.position.y - rim.y

    def free(d: Player) -> bool:
        if d.assignment is None or d.assignment == holder.id or d.id in busy:
            return False
        man = state.player(d.assignment)
        return (not man.rolling and man.screen_for is None
                and abs(man.position.x - rim.x) <= LOW_X
                and man.position.distance_to(rim) > low_spot(state, man).distance_to(rim))

    def weak_corner(d: Player) -> bool:
        side = state.player(d.assignment).position.y - rim.y
        return abs(side) >= CORNER_Y and (abs(ball_side) <= MIDDLE or side * ball_side < 0)

    def two_passes(d: Player) -> bool:
        man = state.player(d.assignment)
        return drive or man.position.distance_to(holder.position) >= TWO_PASSES

    candidates = [d for d in state.team(defending) if free(d)]
    corners = [d for d in candidates if weak_corner(d)]
    return corners or [d for d in candidates if two_passes(d)]


def low_share(state: GameState, d: Player) -> float:
    """How far of the way to his spot a low man goes: the help call, his awareness, his
    pressure and his man's shot."""
    man = state.player(d.assignment)
    loose = (1.0 - defender_pressure(state, d)) / (1.0 - NORMAL_PRESSURE)
    off = (1.0 - shot_rating(state, man)) / (1.0 - AVERAGE)
    return min(SHARE[state.calls.help(d.team)] * help_sense(d) * loose * off, 1.0)


def low_man_help(state: GameState) -> GameState:
    """Move each low man's target his share of the way to his low spot."""
    targets = {}
    for d in low_men(state):
        spot = low_spot(state, state.player(d.assignment))
        share = low_share(state, d)
        targets[d.id] = Point(d.target.x + (spot.x - d.target.x) * share,
                              d.target.y + (spot.y - d.target.y) * share)
    if not targets:
        return state
    return replace(state, players=tuple(replace(p, target=targets[p.id]) if p.id in targets
                                        else p for p in state.players))


def _ball_man(state: GameState) -> Player:
    """The man with the ball, or the man it is passed to."""
    ball = state.ball
    return state.player(ball.holder if isinstance(ball, BallHeld) else ball.receiver)


def _attackers(state: GameState) -> list[Player]:
    """Who can attack the rim now: the ball's man and any roller."""
    holder = _ball_man(state).id
    return [p for p in state.team(state.offense) if p.id == holder or p.rolling]


def reach_depth(state: GameState, d: Player) -> float:
    """How far out from the rim `d` may stand and still meet the quickest attack, as he
    reads it, HELP_FLOOR from the rim and HELP_LEAD before it gets there."""
    rim = state.basket
    threat = min(max(read_point(state, d, p).distance_to(rim) - HELP_FLOOR, 0.0) / p.max_speed
                 for p in _attackers(state))
    lead = threat - HELP_LEAD - reaction_ticks(d, READ_HZ) / READ_HZ
    return HELP_FLOOR + d.max_speed * max(lead, 0.0)


def sinker(state: GameState) -> Player | None:
    """The weak-side defender who sinks to protect the rim, if nobody already does: the
    one whose target is nearest it. None in zone, transition or stay home."""
    defending = state.offense.opponent
    if state.transition or state.calls[defending] is not Scheme.MAN \
            or SHARE[state.calls.help(defending)] == 0.0 \
            or not isinstance(state.ball, (BallHeld, BallInFlight)):
        return None
    rim = state.basket
    ball = _ball_man(state)
    away = {state.helping.helper if state.helping else None,
            state.trapping.trapper if state.trapping else None}
    free = [d for d in state.team(defending)
            if d.assignment is not None and d.assignment != ball.id and d.id not in away]
    if any(d.target.distance_to(rim) <= reach_depth(state, d) for d in free):
        return None
    closeout = next((d.closing[1] for d in state.team(defending) if d.closing is not None), None)
    if closeout is not None:
        free = [d for d in free if reacting(state, d, closeout, READ_HZ) == 0]
    nailed = nail_defender(state) if isinstance(state.ball, BallHeld) else None
    busy = _busy(state) | ({nailed.id} if nailed is not None else set())
    denying = denied(state, defending)
    off_middle = ball.position.y - rim.y
    strong = 0.0 if abs(off_middle) <= MIDDLE else off_middle

    def weak(d: Player) -> bool:
        man = state.player(d.assignment)
        return (d.id not in busy and man.id != denying and not man.rolling
                and man.screen_for is None
                and strong * (man.position.y - rim.y) <= 0.0)

    return min((d for d in free if weak(d)),
               key=lambda d: (d.target.distance_to(rim), d.id), default=None)


def sink_low_man(state: GameState) -> GameState:
    """Move the sinker's target his share of the way in to his reach of the rim."""
    d = sinker(state)
    if d is None:
        return state
    spot = no_deeper(d.target, state.basket, reach_depth(state, d))
    share = low_share(state, d)
    target = Point(d.target.x + (spot.x - d.target.x) * share,
                   d.target.y + (spot.y - d.target.y) * share)
    return replace(state, players=tuple(replace(p, target=target) if p.id == d.id else p
                                        for p in state.players))
