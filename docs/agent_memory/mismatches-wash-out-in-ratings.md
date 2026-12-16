---
name: mismatches-wash-out-in-ratings
description: "rogue_ball: don't tune a coverage/scheme to \"win\"; mismatches it creates are settled by player ratings"
metadata:
  node_type: memory
  type: feedback
  originSessionId: 7948f196-9671-4952-88f9-cdf63dc6776c
  modified: 2026-12-16T01:27:06.852Z
---

When a defensive call loses because of the mismatch it creates (e.g. switch puts a slow big on a quick 1 and he gets outrun), that is acceptable. The user expects player ratings to wash it out, not scheme-level tuning.

**Why:** User, 2026-12-15, after I kept tuning the switch so it would be "the best defense vs Spain": "switch losing to mismatch is okay, this will ultimately wash out in the player rating, at least that's the goal".

**How to apply:** Fix the mechanical bugs in a call (wrong positioning, bodies walling defenders off). Once the remaining gap is a profile matchup (speed, burst, on-ball D), stop, report it, and move on. Related: [[calls-incidence-profiles-success]].
