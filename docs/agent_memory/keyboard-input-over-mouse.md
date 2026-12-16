---
name: keyboard-input-over-mouse
description: "rogue_ball game input should be keyboard-driven (number keys etc.) through a rebindable keymap, not mouse clicks"
metadata:
  node_type: memory
  type: feedback
  originSessionId: 7948f196-9671-4952-88f9-cdf63dc6776c
  modified: 2026-12-15T02:34:41.407Z
---

For rogue_ball game controls, use keyboard actions (e.g. number keys 1-5 to pass to that teammate) routed through a rebindable keymap, not click-to-select. User rejected a click-to-pass implementation on 2026-12-14: "no click to pass, number key to pass (mappable later)".

**Why:** the user wants keyboard-driven, remappable controls for a decision-focused game.
**How to apply:** new player actions get a key binding in the keymap (`DEFAULT_KEYMAP` in `src/rogue_ball/input.py`); ask before introducing mouse-driven interactions.
