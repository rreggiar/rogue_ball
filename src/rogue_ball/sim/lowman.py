"""Low man: the weak side's lowest defender sits with a foot in the
paint, so a drive or a roll to the rim meets him there.

While the ball is out on the perimeter in the half court, the man defense sends the
weak side's low man to his low spot: on the side away from the ball (each side with the
ball in the middle, MIDDLE), the defender whose man is lowest on the floor, nearest the
baseline; the weak corner's when it is filled ("the weak side defender lowest on the
floor", docs/codebase_knowledge.md 3.7; user, 2027-01-01: "Weak side corner defender
becomes low man"), else whoever is next lowest fills it: the dunker's, the big's, a
wing's or a lifted corner's (user, 2027-01-01: "we always need a low man"). The role is
implied by the floor, not called: it is his once he has recognized it, his reaction time
(by awareness) after it became his (`recognized`, `low_since`); until then the sink below
covers the rim. Every man call has one (`low_men`); under stay home only off a man
he reads as no shooter (`stays_home`). In the 2-3 zone
the low man is the back-line defender farthest to the weak side (`zone_low_men`; user,
2027-01-01: "Weak-side back-line"), who goes all the way to his spot. To his
spot (`low_spot`), where the help literature puts him
(docs/codebase_knowledge.md 3.7): with the ball below the free-throw line (the wing or a
corner), on the rim line, the help-side line down the middle of the lane, a step above the
restricted area (ARC_STEP), where he meets a drive or a roll in front of the rim; with the
ball above it (the top), one foot in the lane on his man's side, LOW_OUT up. His foot in
the lane starts his three-second count: he works it in and out (sim/three_seconds.py
`clear_the_paint`), as low men do: with his count up (`clear_at`) he holds the lane line
level with the rim on his side, just outside (`lane_line`; user, 2027-01-01: "Lane line,
rim line"), and steps back in once it has reset.
His plain sag (sim/defense.py) leaves him a step outside it; he goes his help call's
`SHARE` of the way from there: most of the way under normal help or off stay home's
non-shooter, all of it under load up. By his own awareness (`defense.help_sense`): an unaware one
hugs his man, an aware one sits in the paint. By his pressure, as his sag is
(sim/defense.py): pressing keeps him tight to his man and thins the paint, packing sits
him in it. And by his man's shot from his spot (`leaving.shot_rating`, which prices every
help): off a poor shooter he sits in the paint, on a great one he stays home.

The ball coming inside, on a drive or walked in, keeps them there: the weak side's low
man holds or sinks to his spot instead of drifting back out to his man. The strong corner's stays home: nobody helps off the
strong-side corner (3.7), unless the drive reaches the middle and both sides are weak.
He goes back out on the kick, a closeout like any other.

That is all the call does until the rim is threatened. When the handler beats his man,
the help episode (sim/help.py) sends the cheapest helper to stop the ball, and the low man
rotates to meet the drive at the rim (`rotate_low_man`; user, 2027-01-01: "the lowman
needs to rotate in the paint more aggressively"): on his read of it (help.py `reads_beat`,
or his reaction time from the episode's start), so his awareness sets how early, he
leaves his man at a burst for the drive's path in front of the rim (`rim_spot`: HELP_FLOOR
out on the driver's line, or at the driver once he is inside it), where he takes the
charge or goes up with him. Geometry decides whether he gets there first. He holds that
job for the episode, whoever else holds the role meanwhile. A roll is the tag's
(sim/load.py). The price is his man: the kick-out to him meets a long closeout
(sim/readiness.py). Measured before (64 computer games, 04ca8c1): he was the one sent on
a third of rim finishes, ran at his run (.73 of his pace), his target stayed his spot,
and he stood with the finisher at 5% of them.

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
    ZONE_BACK_LINE,
    defender_pressure,
    denied,
    help_sense,
    no_deeper,
    read_point,
    threat,
)
from rogue_ball.sim.help import HELP_FLOOR, HELP_LEAD, path_point, reacting, reads_beat, run_time
from rogue_ball.sim.leaving import shot_rating
from rogue_ball.sim.nail import _busy, nail_defender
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
from rogue_ball.sim.three_seconds import ARMS_LENGTH, STEP_OUT, clear_at, lane_seconds

LOW_OUT = 6.0  # feet out from the rim, along the baseline axis: the low spot, ball at the top
PAINT_IN = 7.0  # feet off the rim's line: a foot inside the paint (8 ft half-width)
ARC_STEP = 1.0  # placeholder feet past the restricted arc: his spot on the rim line
SHARE = {Help.STAY_HOME: 0.8, Help.NORMAL: 0.8, Help.LOAD: 1.0}  # of the way to the spot.
# Stay home sinks only the defenders off a man they read as no shooter (`stays_home`;
# user, 2027-01-01, on the empty rim under stay home: "2) yes"); was no low man and no
# sink under stay home.


def stays_home(state: GameState, d: Player) -> bool:
    """Under stay home, `d` stays on his man: one he reads as a shooter, his three read
    at or above the average (`defense.threat`, the read his sag takes, by his awareness),
    so face-guarding a shooter stays. Off a man he reads as none, he sinks and can hold
    the low man's role."""
    if state.calls.help(d.team) is not Help.STAY_HOME or d.assignment is None:
        return False
    return threat(d, state.player(d.assignment)) >= 0.0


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
    """Who holds the low man's role now. In man, every coverage, under normal and load help
    (user, 2027-01-01: "standard man coverage needs a low man in most scenarios (drop:
    tagging the roller, for example)"): on the weak side (both sides with the ball in the
    middle), the defender whose man is lowest on the floor, the corner's when it is filled,
    else the next lowest. While the roll or a loose man is tagged (sim/load.py), the tagger
    is. With no one free on a weak side (his man screening or rolling, or he is at the
    nail), the weak-side defender nearest the rim; with nobody on the weak side at all,
    the off-ball defender nearest it. Under stay home only a defender off a man he reads
    as no shooter can hold it (`stays_home`), and with none there is no low man. A
    switch-everything scheme will have none. In the 2-3, `zone_low_men`."""
    defending = state.offense.opponent
    if state.transition or not isinstance(state.ball, BallHeld):
        return []
    holder = state.player(state.ball.holder)
    rim = state.basket
    if state.calls[defending] is Scheme.ZONE_2_3:
        return zone_low_men(state, holder)
    if state.calls[defending] is not Scheme.MAN:
        return []
    if state.loading is not None:
        return [state.player(state.loading.low)]
    nailed = nail_defender(state)
    off_ball = [d for d in state.team(defending)
                if d.assignment is not None and d.assignment != holder.id
                and not stays_home(state, d)]

    def free(d: Player) -> bool:
        man = state.player(d.assignment)
        return ((nailed is None or d.id != nailed.id) and not man.rolling and man.screen_for is None
                and man.position.distance_to(rim) > low_spot(state, man).distance_to(rim))

    def side(d: Player) -> float:
        return state.player(d.assignment).position.y - rim.y

    def height(d: Player) -> float:
        return abs(state.player(d.assignment).position.x - rim.x)

    def to_rim(d: Player) -> float:
        return d.position.distance_to(rim)

    ball_side = holder.position.y - rim.y
    weak = [1.0, -1.0] if abs(ball_side) <= MIDDLE else [-1.0 if ball_side > 0 else 1.0]
    lows = []
    for w in weak:
        mine = [d for d in off_ball if side(d) * w > MIDDLE]
        lowest = [d for d in mine if free(d)]
        if lowest:
            lows.append(min(lowest, key=lambda d: (height(d), d.id)))
        elif mine:
            lows.append(min(mine, key=lambda d: (to_rim(d), d.id)))
    if not lows and off_ball:
        lows.append(min(off_ball, key=lambda d: (to_rim(d), d.id)))
    return lows


def goes_low(state: GameState, d: Player) -> bool:
    """The low man goes to his low spot: not while he tags (sim/load.py moves him), and
    not off a man already nearer the rim than it, whom he guards where he is."""
    if state.loading is not None and state.loading.low == d.id:
        return False
    if d.assignment is None:
        return True
    man = state.player(d.assignment)
    return (not man.rolling and man.screen_for is None
            and man.position.distance_to(state.basket)
            > low_spot(state, man).distance_to(state.basket))


def zone_low_men(state: GameState, holder: Player) -> list[Player]:
    """The 2-3's low man: the back-line defender (ZONE_BACK_LINE) farthest to the weak
    side, not the one on the ball (user, 2027-01-01: "Weak-side back-line")."""
    rim = state.basket
    side = holder.position.y - rim.y
    weak = -1.0 if side > MIDDLE else 1.0 if side < -MIDDLE else 0.0
    back = [d for d in state.team(state.offense.opponent)
            if int(d.id.split("-")[1]) in ZONE_BACK_LINE
            and d.target.distance_to(holder.position) > ARMS_LENGTH]
    if not back:
        return []
    if weak == 0.0:
        return [min(back, key=lambda d: (d.target.distance_to(rim), d.id))]
    return [max(back, key=lambda d: (weak * (d.target.y - rim.y), d.id))]


def lane_line(state: GameState, d: Player) -> Point:
    """Just outside the lane on his side at the rim's depth: where a low man steps out
    to for his count (user, 2027-01-01: "Lane line, rim line"), and steps back in from."""
    rim = state.basket
    side = 1.0 if d.position.y >= rim.y else -1.0
    return Point(rim.x, rim.y + side * (court.LANE_WIDTH / 2 + STEP_OUT))


def recognized(state: GameState, d: Player) -> bool:
    """He has read that the role is his: his reaction time (sim/reaction.py, by awareness)
    since he came to hold it (`low_since`)."""
    since = state.tick if d.low_since is None else d.low_since
    return state.tick - since >= reaction_ticks(d, READ_HZ)


def low_share(state: GameState, d: Player) -> float:
    """How far of the way to his spot a low man goes: the help call, his awareness, his
    pressure and his man's shot."""
    man = state.player(d.assignment)
    loose = (1.0 - defender_pressure(state, d)) / (1.0 - NORMAL_PRESSURE)
    off = (1.0 - shot_rating(state, man)) / (1.0 - AVERAGE)
    return min(SHARE[state.calls.help(d.team)] * help_sense(d) * loose * off, 1.0)


def low_man_help(state: GameState) -> GameState:
    """Hold the role: who holds it now (`low_men`) starts his clock (`low_since`); once he
    has recognized it, his target goes his share of the way to his low spot (a zone's low
    man all the way), or out to the lane line when his count is up (`clear_at`), back in
    once it has reset. Anyone no longer holding it drops his clock."""
    low = low_men(state)
    ids = {d.id for d in low}
    targets = {}
    for d in low:
        if not recognized(state, d) or not goes_low(state, d):
            continue
        if lane_seconds(state, d, READ_HZ) >= clear_at(state, d, READ_HZ):
            targets[d.id] = lane_line(state, d)
            continue
        if d.assignment is None:
            targets[d.id] = low_spot(state, d)
            continue
        spot = low_spot(state, state.player(d.assignment))
        share = low_share(state, d)
        targets[d.id] = Point(d.target.x + (spot.x - d.target.x) * share,
                              d.target.y + (spot.y - d.target.y) * share)

    def held(p: Player) -> Player:
        if p.team is state.offense:
            return p
        since = (p.low_since if p.low_since is not None else state.tick) if p.id in ids else None
        if p.id in targets:
            return replace(p, target=targets[p.id], low_since=since)
        return p if since == p.low_since else replace(p, low_since=since)

    return replace(state, players=tuple(held(p) for p in state.players))


def rim_spot(attacker: Player, rim: Point) -> Point:
    """Where the low man meets a drive: on its line to the rim HELP_FLOOR out, in front of
    the rim, or at the driver once he is inside that."""
    if attacker.position.distance_to(rim) <= HELP_FLOOR:
        return attacker.position
    return path_point(attacker, rim, HELP_FLOOR)


def rotate_low_man(state: GameState) -> GameState:
    """On a loose drive (`state.helping`), the low man who reads it goes to meet it at the
    rim (`rim_spot`), and keeps that job for the episode. He reads it by `reads_beat`, or
    once his reaction time from the episode's start has run; of two low men (the ball in
    the middle), the one who gets there sooner. Not the tag's low man (sim/load.py): he is
    on the roll. The helper's own spot (sim/help.py `steer`) stands if he is sent."""
    h = state.helping
    if h is None or state.loading is not None:
        return state
    holder = state.player(h.holder)
    rim = state.basket
    spot = rim_spot(holder, rim)
    if h.low is None:
        reads = [d for d in low_men(state) if d.id != h.helper
                 and (reads_beat(state, d, holder) or reacting(state, d, h.since, READ_HZ) == 0)]
        if not reads:
            return state
        low = min(reads, key=lambda d: (run_time(d, spot), d.id))
        h = replace(h, low=low.id)
        state = replace(state, helping=h)
    if h.low == h.helper:
        return state
    return replace(state, players=tuple(replace(p, target=spot) if p.id == h.low else p
                                        for p in state.players))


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
    one whose target is nearest it. None in zone or transition; under stay home, only a
    defender off a man he reads as no shooter (`stays_home`)."""
    defending = state.offense.opponent
    if state.transition or state.calls[defending] is not Scheme.MAN \
            or not isinstance(state.ball, (BallHeld, BallInFlight)):
        return None
    rim = state.basket
    ball = _ball_man(state)
    away = {state.helping.helper if state.helping else None,
            state.helping.low if state.helping else None,
            state.trapping.trapper if state.trapping else None}
    free = [d for d in state.team(defending)
            if d.assignment is not None and d.assignment != ball.id and d.id not in away
            and not stays_home(state, d)]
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
