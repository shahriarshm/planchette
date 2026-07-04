---
name: control-window
description: Use when the user wants Claude to control, drive, or automate another app's window on macOS — clicking, typing, pressing keys, scrolling, or reading what's on screen in a window that isn't the terminal. Triggers on requests like "control my Telegram window", "drive this app for me", "click the button in that window", "fill this form in <app>".
---

# Controlling a macOS window

You drive a real macOS window through the `planchette` CLI. You ARE the agent loop:
capture the window, look at it, decide the next action, run it, look again.

## Prerequisites
- `planchette` must be on PATH (`uv tool install .` from the plugin repo).
- The terminal app running your agent needs **Screen Recording** and
  **Accessibility** permission (System Settings → Privacy & Security). Without
  them, captures come out black and input does nothing.

## The loop

1. **Pick the target window.** Run `planchette pick`. A dim overlay appears — tell
   the user to hover the window they want and click it (Escape cancels). The
   command blocks until they click, so allow a generous timeout (e.g. 120s). On
   success it selects and raises that window.
   If the user already named the app, skip the overlay: `planchette pick --name
   "Telegram"` selects the frontmost match by app/title substring, and
   `planchette pick --list` shows the candidates.

2. **Capture.** Run `planchette capture`. It prints `PATH  WIDTHxHEIGHT`. **View
   that PNG** with your file-reading/image tool. Every coordinate you pass below is a pixel in
   this image: (0,0) at top-left, up to WIDTH×HEIGHT.

3. **Act — one action, then look again.** Pick the single next step toward the
   goal and run the matching command:
   - `planchette click X Y` — left click (`--double` for double-click, `--right`
     for a context menu)
   - `planchette drag X1 Y1 X2 Y2` — press-drag-release: select text, move
     sliders, drag & drop
   - `planchette move X Y`
   - `planchette type "text"` — types into the selected window; click the field first
   - `planchette key "cmd+t"` — combos use cmd/ctrl/alt/shift + a key; add
     `--repeat N` to press it N times (e.g. arrow-key navigation)
   - `planchette scroll X Y up|down [lines]`

   Text too small to read in the capture? `planchette capture --crop X Y W H`
   saves a native-resolution zoom of that region (coords in last-capture
   pixels). It's a magnifier only — keep computing click coordinates in the
   full capture's space.

4. **Re-capture and Read** after each action to see what changed, then go back
   to step 3. Repeat until the goal is met.

5. **Report and stop** when done — or sooner if you're stuck, unsure, or about to
   do something destructive. Ask instead of guessing.

## Rules
- On macOS each input action briefly fronts the target window, delivers the
  event, and hands focus back (Chromium apps drop input sent to a background
  process). The user can keep working in the terminal between actions, but warn
  them not to type or click at the exact moment an action fires. On
  Windows/Linux input follows real focus — there, tell the user not to touch
  mouse or keyboard at all.
- One action per capture. Never fire clicks blind — always look, then act.
- If a command prints `error: no window selected` / `no capture yet`, satisfy
  that precondition (`planchette pick` / `planchette capture`) and retry. If it
  prints `window is gone`, the window was closed or minimized — re-run pick.
- If actions have no visible effect in the next capture, the app is receiving
  input but ignoring it — usually a wedged page or a stuck overlay (web pages
  do this). Try Escape once; on a browser, reload the page (`planchette key
  "cmd+r"`). Still frozen after that → tell the user instead of looping.
- Cap yourself at a sensible number of steps; if you loop without progress, stop
  and ask.
