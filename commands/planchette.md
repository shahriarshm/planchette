---
description: Control a macOS window toward a goal — Claude picks the window and drives it.
---

Use the `control-window` skill to drive a macOS window toward this goal:

$ARGUMENTS

Run `planchette pick` first so the user can select the target window, then loop
(capture → Read the screenshot → one action) until the goal is done. If no goal
is given above, ask what to do after the window is picked.
