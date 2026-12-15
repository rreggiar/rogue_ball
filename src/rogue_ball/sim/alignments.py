"""Offensive alignments: where each slot stands when no play is moving him.

An alignment is a team's standing call (`SetAlignment`), like the glass call: it lasts
across possessions until changed, and a play is run out of it without changing it. The
sets are the basic ones from hooptactics.net ("Basketball basics: 5 offenses"). The page
names them; the exact spots here are the standard court locations below, ours to tune.

Spots are (feet from the rim, degrees; 0 = toward half court, +90 = one sideline), as
`setup.spot_from_rim` reads them. Slot 1 is the point guard, slot 5 the center.
"""

# Court locations. "R" is the +90 sideline, "L" the -90 one.
TOP = (25.0, 0.0)
SLOT_R, SLOT_L = (24.0, 22.0), (24.0, -22.0)  # guard spots either side of the top
WING_R, WING_L = (24.5, 45.0), (24.5, -45.0)
FT_EXT_R, FT_EXT_L = (22.5, 53.0), (22.5, -53.0)  # wing at the free-throw line extended
DEEP_WING_R, DEEP_WING_L = (22.5, 68.0), (22.5, -68.0)  # wing dropped toward the corner
CORNER_R, CORNER_L = (23.0, 90.0), (23.0, -90.0)
HIGH_POST = (14.0, 0.0)  # middle of the free-throw line
ELBOW_R, ELBOW_L = (15.0, 24.0), (15.0, -24.0)
BLOCK_R, BLOCK_L = (9.0, 80.0), (9.0, -80.0)
STACK_R, STACK_L = (12.5, 62.0), (12.5, -62.0)  # on the lane line, just above the block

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
}
