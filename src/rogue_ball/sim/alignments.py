"""Offensive alignments: where each slot stands when no play is moving him.

An alignment is a team's standing call (`SetAlignment`), like the glass call: it lasts
across possessions until changed, and a play is run out of it without changing it. The
sets are the basic ones from hooptactics.net ("Basketball basics: 5 offenses"). The page
names them; the exact spots here are the standard court locations below, ours to tune.

Spots are (feet from the rim, degrees; 0 = toward half court, +90 = the attacker's right
as he faces the rim), as `setup.spot_from_rim` reads them. Slot 1 is the point guard,
slot 5 the center.

A strong-side set leans right; its mirror, "<name> left", leans left. A play runs on the
ball's side of the floor; with the ball in the middle it runs on the set's side (`hand`;
see sim/playrunner.py).
"""

# Court locations. "R" is the attacker's right (+90), "L" his left (-90).
# Perimeter spots stand behind the arc (23.75 ft; 22 ft in the corner) with the shooter's
# foot (court.FOOT, 0.5 ft from his centre) clear of the line: a foot on it is a two (NBA
# Rule 5). A receiver steps up to meet the pass, about half a foot (user log latest.jsonl,
# build 6096fae: from 24.5 ft at the arc's break, tick 5331, and on the slot, tick 9961, the
# catch landed at 24.0 and the catch-and-shoot was a two). So spots stand ARC_SPOT, 1.75 ft
# off the arc. Measured, 192 computer games: catch-and-shoot twos from the wing 4.3% ->
# 0.8%, the top 1.9% -> 0.9%; 26.0 ft took no more off (docs/working_plan.md, 2026-12-28).
ARC_SPOT = 25.5
TOP = (26.0, 0.0)
SLOT_R, SLOT_L = (ARC_SPOT, 22.0), (ARC_SPOT, -22.0)  # guard spots either side of the top
WING_R, WING_L = (ARC_SPOT, 45.0), (ARC_SPOT, -45.0)
FT_EXT_R, FT_EXT_L = (ARC_SPOT, 53.0), (ARC_SPOT, -53.0)  # wing at the free-throw line extended
DEEP_WING_R, DEEP_WING_L = (ARC_SPOT, 68.0), (ARC_SPOT, -68.0)  # wing dropped toward the corner
CORNER_R, CORNER_L = (23.5, 90.0), (23.5, -90.0)  # mid-strip between the 22 ft corner line
# and the sideline (25 ft): his foot 1 ft clear of each (at 23.0, 5.6% of corner
# catch-and-shoots were twos; at 23.5, 2.5%)
# Inside spots keep the man's foot off the lane lines (court.foot_in_paint, three seconds):
HIGH_POST = (14.5, 0.0)  # middle of the free-throw line, his foot just above it
ELBOW_R, ELBOW_L = (16.5, 29.0), (16.5, -29.0)  # the elbow, where the free-throw line meets
# the lane line (19 ft from the baseline, 8 ft off the middle): on the lane line extended,
# his foot just above the free-throw line
BLOCK_R, BLOCK_L = (9.0, 80.0), (9.0, -80.0)  # just below the block, a foot outside the lane
STACK_R, STACK_L = (10.2, 62.0), (10.2, -62.0)  # stacked just above the block: in the first
# lane space (10 ft from the baseline), his foot just outside the lane line (9 ft off the middle)

DEFAULT_ALIGNMENT = "five out"

# name -> spots for slots 1-5 (five out is hooptactics' open / spread / donut).
ALIGNMENTS: dict[str, tuple[tuple[float, float], ...]] = {
    DEFAULT_ALIGNMENT: (TOP, WING_R, WING_L, CORNER_R, CORNER_L),
    "four out one in": (SLOT_L, SLOT_R, DEEP_WING_L, DEEP_WING_R, BLOCK_R),
    "single stack": (TOP, STACK_R, WING_L, CORNER_L, BLOCK_R),
    "double stack": (TOP, STACK_R, STACK_L, BLOCK_L, BLOCK_R),
    "three out two in": (TOP, WING_R, WING_L, BLOCK_L, BLOCK_R),
    "two-three high": (SLOT_L, SLOT_R, FT_EXT_L, FT_EXT_R, HIGH_POST),
    "one four high": (TOP, FT_EXT_R, FT_EXT_L, ELBOW_L, ELBOW_R),
    "one four low": (TOP, CORNER_R, CORNER_L, BLOCK_L, BLOCK_R),
    "mid screen": (TOP, WING_L, CORNER_R, CORNER_L, (18.0, 0.0)),
    "horns": (TOP, CORNER_R, CORNER_L, ELBOW_L, ELBOW_R),
    "one three one": (TOP, FT_EXT_R, FT_EXT_L, HIGH_POST, BLOCK_R),
    "overload": (SLOT_R, WING_R, CORNER_R, ELBOW_R, BLOCK_R),
    "box": (TOP, ELBOW_R, ELBOW_L, BLOCK_L, BLOCK_R),
}

LEFT = " left"  # suffix of a mirrored set's name


def mirror(spots: tuple[tuple[float, float], ...]) -> tuple[tuple[float, float], ...]:
    """The same spots across the rim-to-half-court line: right becomes left."""
    return tuple((distance, -angle) for distance, angle in spots)


# A set whose mirror stands on other spots gets a left-hand twin.
ALIGNMENTS |= {name + LEFT: mirror(spots) for name, spots in list(ALIGNMENTS.items())
               if set(mirror(spots)) != set(spots)}


def hand(name: str) -> int:
    """+1 for a set that leans right (or neither way), -1 for a left one."""
    return -1 if name.endswith(LEFT) else 1
