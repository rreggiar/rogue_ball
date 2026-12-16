---
name: layered-sim-same-rules
description: "rogue_ball computer AI is hierarchical — coach-layer team calls constrain player-layer decisions, both under the user's rules"
metadata:
  node_type: memory
  type: feedback
  originSessionId: 7948f196-9671-4952-88f9-cdf63dc6776c
  modified: 2026-12-16T06:51:36.581Z
---

The computer's play is a layered simulation. The coach layer makes team calls, such as handler priority, alignment, plays and defense. It uses the same commands the user has. The player layer makes on-ball and off-ball decisions within those calls, again with only the user's commands.

**Why:** the user asked on 2026-12-15 that the computer follow the same rules as the player. The coach prioritizes ball handlers first, and player logic operates within the coach's choices.

**How to apply:**
- Any new computer behaviour needs a layer: either a coach call (a team call both sides can set) or a player decision inside the calls.
- If the computer needs a lever the user lacks, add it as a user call too.
- Same limits too: on 2026-12-16 the user asked that the computer's reads be no faster than a human's. The holder's reads now carry a decide-time floor; keep any new computer decision at human speed.
- See also [[verify-user-can-do-it]] and [[calls-incidence-profiles-success]].
