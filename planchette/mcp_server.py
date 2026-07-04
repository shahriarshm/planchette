"""MCP server: the same window-control primitives, served over stdio."""

import subprocess
import sys
import time

from mcp.server.fastmcp import FastMCP, Image

from planchette import backend, cli, session
from planchette.windows import match_windows

mcp = FastMCP("planchette")


@mcp.tool()
def list_windows() -> str:
    """List candidate windows, frontmost first, one 'App — Title' per line."""
    return "\n".join(f"{w.owner} — {w.title}" for w in backend.list_windows())


@mcp.tool()
def capture(crop: list[float] | None = None) -> list:
    """Screenshot the selected window; returns 'PATH  WIDTHxHEIGHT' plus the
    image itself. Every click/drag/move/scroll coordinate is a pixel in THIS
    image, origin top-left — re-capture after every action and never act on a
    stale capture. crop=[x, y, w, h] (last-capture pixels) returns a
    native-resolution zoom for reading small text; it's a magnifier only —
    keep computing click coordinates in the full capture's space."""
    path, w, h = cli.do_capture(tuple(crop) if crop else None)
    return [f"{path}  {w}x{h}", Image(path=path)]


@mcp.tool()
def status() -> str:
    """Show the currently selected window and last capture size, or 'none'."""
    try:
        handle, img_w, img_h = session.load_session(require_capture=False)
    except RuntimeError:
        return "none"
    dims = f"{img_w}x{img_h}" if img_w else "no capture yet"
    return (f"{handle.owner} — {handle.title}  "
            f"({int(handle.width)}x{int(handle.height)} pts, last shot {dims})")


@mcp.tool()
def pick_window(name: str | None = None) -> str:
    """Select the window to drive (required before anything else). With name:
    frontmost window whose app or title contains it, case-insensitive — see
    list_windows. Without name (macOS only): a live overlay where the USER
    hovers and clicks the target — blocks until they do, so allow ~120s."""
    if name:
        matches = match_windows(backend.list_windows(), name)
        if not matches:
            raise RuntimeError(f"no window matching {name!r} — try list_windows")
        handle = matches[0]  # front-to-back order: first match is frontmost
        session.save_session(handle)
        backend.raise_window(handle)
        return f"Selected: {handle.owner} — {handle.title}"
    if sys.platform != "darwin":
        raise RuntimeError("interactive picker is macOS-only — pass name=")
    # Fresh process: the AppKit overlay needs its own main thread, which this
    # server (tool calls run off-main) can't offer. Session state is shared
    # through SESSION_DIR, so the pick lands here regardless.
    proc = subprocess.run([sys.executable, "-m", "planchette.cli", "pick"],
                          capture_output=True, text=True, timeout=180)
    if proc.returncode != 0:
        raise RuntimeError(proc.stderr.strip() or "pick failed")
    return proc.stdout.strip()


@mcp.tool()
def click(x: float, y: float, double: bool = False, right: bool = False) -> str:
    """Left-click at capture-image pixel (x, y). double: double-click.
    right: context menu."""
    handle, sx, sy = cli._resolve(x, y)
    backend.click(sx, sy, count=2 if double else 1, pid=handle.pid,
                  button="right" if right else "left")
    return "clicked"


@mcp.tool()
def drag(x1: float, y1: float, x2: float, y2: float) -> str:
    """Press-drag-release from (x1, y1) to (x2, y2) in capture-image pixels:
    select text, move sliders, drag & drop."""
    handle, sx1, sy1 = cli._resolve(x1, y1)
    _, sx2, sy2 = cli._resolve(x2, y2)
    backend.drag(sx1, sy1, sx2, sy2, pid=handle.pid)
    return "dragged"


@mcp.tool()
def move(x: float, y: float) -> str:
    """Move the mouse to capture-image pixel (x, y) without clicking."""
    handle, sx, sy = cli._resolve(x, y)
    backend.move(sx, sy, pid=handle.pid)
    return "moved"


@mcp.tool()
def type_text(text: str) -> str:
    """Type text into the selected window's focused field — click the field
    first."""
    handle, _, _ = cli._current(require_capture=False)
    backend.type_text(text, pid=handle.pid)
    return "typed"


@mcp.tool()
def press_key(combo: str, repeat: int = 1) -> str:
    """Press a key combo like 'cmd+t', 'enter', 'down' (cmd/ctrl/alt/shift
    modifiers), repeat times."""
    handle, _, _ = cli._current(require_capture=False)
    for i in range(repeat):
        if i:
            time.sleep(0.03)  # let the app process the previous press
        backend.key(combo, pid=handle.pid)
    return f"pressed {combo} x{repeat}"


@mcp.tool()
def scroll(x: float, y: float, direction: str, lines: int = 3) -> str:
    """Scroll at capture-image pixel (x, y); direction 'up' or 'down'."""
    if direction not in ("up", "down"):
        raise RuntimeError("direction must be 'up' or 'down'")
    handle, sx, sy = cli._resolve(x, y)
    backend.scroll(sx, sy, direction, lines, pid=handle.pid)
    return "scrolled"


@mcp.tool()
def raise_window() -> str:
    """Bring the selected window to the front (use if actions show no effect
    in the next capture)."""
    handle, _, _ = cli._current(require_capture=False)
    backend.raise_window(handle)
    return "raised"
