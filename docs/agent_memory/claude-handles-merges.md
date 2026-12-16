---
name: claude-handles-merges
description: "In rogue_ball the user lets Claude do git merges (overrides the global \"user handles merges\" rule)"
metadata:
  node_type: memory
  type: feedback
  originSessionId: 7948f196-9671-4952-88f9-cdf63dc6776c
  modified: 2026-12-15T18:27:34.667Z
---

In rogue_ball, Claude handles all merges into `main` (user, 2026-12-15: "you can handle all merges"). This overrides the global git.md rule that the user merges.

**Why:** the user didn't want to manage a long chain of unmerged branches.

**How to apply:** each finished feature branch is merged into `main` (fast-forward where possible), and the next branch starts from `main`. Say so in the report.
