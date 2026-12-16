---
name: verify-user-can-do-it
description: "rogue_ball: before calling a user-facing feature done, check the user can actually perform it in the app, not just that tests pass"
metadata:
  node_type: memory
  type: feedback
  originSessionId: 7948f196-9671-4952-88f9-cdf63dc6776c
  modified: 2026-12-15T20:37:59.444Z
---

Before calling an interactive feature done, check that the user can actually perform the action in the real app. Passing unit tests is not enough.

**Why:** The inbounds feature shipped with the sim auto-throwing for every team. The user could pick an inbounder but never throw it in themselves. Tests and rendered frames looked fine, and the user caught it.

**How to apply:**
- For every new user action, run it in the app path: commands from input only, with autopilot only on the opponent (as `app.py` does).
- Confirm that nothing in `step()` makes the user's decision for them.
- Decisions belong in the autopilot, never in `step()`.

See also [[keyboard-input-over-mouse]].
