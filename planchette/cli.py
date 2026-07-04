import argparse
import sys
import time
from contextlib import contextmanager
from pathlib import Path

from planchette import backend, session
from planchette.mapping import image_point_to_screen, clamp_to_window
from planchette.windows import match_windows

MAX_IMAGE_DIM = 1280  # cap longest side; keeps the PNG cheap for the Read tool


def _current(require_capture: bool = True):
    """Session handle with bounds refreshed from the live window."""
    handle, img_w, img_h = session.load_session(require_capture)
    fresh = backend.find_window(handle.window_id)
    if fresh is None:
        raise RuntimeError("window is gone (closed or minimized) — run `planchette pick`")
    # Keep stored owner/title: fresh ones can be blank without Screen Recording.
    handle.x, handle.y = fresh.x, fresh.y
    handle.width, handle.height = fresh.width, fresh.height
    return handle, img_w, img_h


def _resolve(cx: float, cy: float):
    """Map an image-pixel point to (handle, clamped screen point) for the session."""
    handle, img_w, img_h = _current()
    sx, sy = image_point_to_screen(handle, cx, cy, img_w, img_h)
    sx, sy = clamp_to_window(handle, sx, sy)
    return handle, sx, sy


@contextmanager
def _front(handle):
    """Front the target window around input, then hand focus back.

    Chromium (Chrome, Electron, ...) silently drops mouse and key events posted
    to a background pid, and scroll routes to whatever window is under the real
    cursor — so every input needs the target frontmost for a beat.
    ponytail: the focus hand-back closes context menus the action just opened —
    add a hold-front flag if that ever bites.
    """
    prev = backend.frontmost_pid()
    switched = bool(prev) and prev != handle.pid
    backend.raise_window(handle)
    if switched:
        # Chromium discards input for ~1s after app activation: 0.5s settle
        # measurably lost clicks to the renderer, 1.0s landed them.
        time.sleep(1.0)
    yield
    if switched:
        time.sleep(0.3)  # let the app ingest the event before it loses focus
        backend.activate_pid(prev)


def cmd_pick(args) -> int:
    if args.list:
        for w in backend.list_windows():
            print(f"{w.owner} — {w.title}")
        return 0
    if args.name:
        matches = match_windows(backend.list_windows(), args.name)
        if not matches:
            print(f"error: no window matching {args.name!r} — try `planchette pick --list`",
                  file=sys.stderr)
            return 1
        handle = matches[0]  # front-to-back order: first match is frontmost
    else:
        if sys.platform != "darwin":
            print("error: interactive picker is macOS-only — use --list / --name",
                  file=sys.stderr)
            return 1
        from planchette.picker import pick_window
        handle = pick_window()
        if handle is None:
            print("No window selected.", file=sys.stderr)
            return 1
    session.save_session(handle)
    backend.raise_window(handle)  # bring it to the front, ready to drive
    print(f"Selected: {handle.owner} — {handle.title}")
    return 0


def _capped(img):
    scale = min(1.0, MAX_IMAGE_DIM / max(img.width, img.height))
    if scale < 1.0:
        img = img.resize((round(img.width * scale), round(img.height * scale)))
    return img


def do_capture(crop: tuple[float, float, float, float] | None = None,
               out: str | None = None) -> tuple[str, int, int]:
    """Capture the picked window to PNG; returns (path, width, height).

    crop=(x, y, w, h) in last-capture pixels saves a native-res zoom and
    leaves the session's click space untouched.
    """
    if crop:
        cx, cy, cw, ch = crop
        handle, img_w, img_h = _current()
        img, _, _ = backend.capture(handle)
        fx, fy = img.width / img_w, img.height / img_h  # last-capture px -> native px
        box = (max(0, round(cx * fx)), max(0, round(cy * fy)),
               min(img.width, round((cx + cw) * fx)),
               min(img.height, round((cy + ch) * fy)))
        if box[0] >= box[2] or box[1] >= box[3]:
            raise RuntimeError("crop region is outside the capture")
        img = _capped(img.crop(box))
        out = out or str(session.SESSION_DIR / "crop.png")
    else:
        handle, _, _ = _current(require_capture=False)
        img, _, _ = backend.capture(handle)
        img = _capped(img)
        out = out or str(session.default_shot())
    Path(out).parent.mkdir(parents=True, exist_ok=True)
    img.save(out)
    if not crop:
        session.update_capture_dims(img.width, img.height)
    return out, img.width, img.height


def cmd_capture(args) -> int:
    crop = tuple(args.crop) if args.crop else None
    out, w, h = do_capture(crop, args.out)
    if crop:
        cx, cy, cw, ch = crop
        print(f"{out}  {w}x{h}  "
              f"(zoom of {cx:g},{cy:g} {cw:g}x{ch:g} — click coords stay full-capture)")
    else:
        print(f"{out}  {w}x{h}")
    return 0


def cmd_click(args) -> int:
    handle, sx, sy = _resolve(args.x, args.y)
    with _front(handle):
        backend.click(sx, sy, count=2 if args.double else 1, pid=handle.pid,
                      button="right" if args.right else "left")
    return 0


def cmd_drag(args) -> int:
    handle, sx1, sy1 = _resolve(args.x1, args.y1)
    _, sx2, sy2 = _resolve(args.x2, args.y2)
    with _front(handle):
        backend.drag(sx1, sy1, sx2, sy2, pid=handle.pid)
    return 0


def cmd_move(args) -> int:
    handle, sx, sy = _resolve(args.x, args.y)
    backend.move(sx, sy, pid=handle.pid)  # hover only — not worth a focus blip
    return 0


def cmd_type(args) -> int:
    handle, _, _ = _current(require_capture=False)  # require a live selected window
    with _front(handle):
        backend.type_text(args.text, pid=handle.pid)
    return 0


def cmd_key(args) -> int:
    handle, _, _ = _current(require_capture=False)
    with _front(handle):
        for i in range(args.repeat):
            if i:
                time.sleep(0.03)  # let the app process the previous press
            backend.key(args.combo, pid=handle.pid)
    return 0


def cmd_scroll(args) -> int:
    handle, sx, sy = _resolve(args.x, args.y)
    with _front(handle):
        backend.scroll(sx, sy, args.direction, args.amount, pid=handle.pid)
    return 0


def cmd_raise(args) -> int:
    handle, _, _ = _current(require_capture=False)
    backend.raise_window(handle)
    return 0


def cmd_hotkey(args) -> int:
    if sys.platform != "darwin":
        print("error: hotkey is macOS-only", file=sys.stderr)
        return 1
    from planchette import hotkey
    if args.uninstall:
        return hotkey.uninstall()
    if args.install:
        return hotkey.install(args.combo)
    return hotkey.run(args.combo)


def cmd_agent(args) -> int:
    if sys.platform != "darwin":
        print("error: agent panel is macOS-only", file=sys.stderr)
        return 1
    from planchette.picker import pick_window
    handle = pick_window()
    if handle is None:
        print("No window selected.", file=sys.stderr)
        return 1
    session.save_session(handle)
    backend.raise_window(handle)
    from planchette.agent_panel import run_panel
    return run_panel(handle, args.agent)


def cmd_mcp(args) -> int:
    from planchette.mcp_server import mcp  # lazy: only this command needs it
    mcp.run()  # stdio transport; blocks until the client disconnects
    return 0


def cmd_status(args) -> int:
    try:
        handle, img_w, img_h = session.load_session(require_capture=False)
    except RuntimeError:
        print("none")
        return 0
    dims = f"{img_w}x{img_h}" if img_w else "no capture yet"
    print(f"{handle.owner} — {handle.title}  "
          f"({int(handle.width)}x{int(handle.height)} pts, last shot {dims})")
    return 0


def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(prog="planchette", description="Point at a macOS window and control it.")
    sub = p.add_subparsers(dest="command", required=True)

    c = sub.add_parser("pick", help="select a window (overlay, or --name/--list)")
    c.add_argument("--list", action="store_true", help="print candidate windows and exit")
    c.add_argument("--name", help="select frontmost window whose app/title contains this")
    c.set_defaults(func=cmd_pick)

    c = sub.add_parser("capture", help="screenshot the current window to PNG")
    c.add_argument("--out", help="output path (default ~/.planchette/shot.png)")
    c.add_argument("--crop", nargs=4, type=float, metavar=("X", "Y", "W", "H"),
                   help="save a native-res zoom of this region (last-capture pixels); "
                        "click coords stay in full-capture space")
    c.set_defaults(func=cmd_capture)

    c = sub.add_parser("click", help="left-click at image-pixel X Y")
    c.add_argument("x", type=float)
    c.add_argument("y", type=float)
    c.add_argument("--double", action="store_true", help="double-click")
    c.add_argument("--right", action="store_true", help="right-click (context menu)")
    c.set_defaults(func=cmd_click)

    c = sub.add_parser("drag", help="left-drag from image-pixel X1 Y1 to X2 Y2")
    c.add_argument("x1", type=float)
    c.add_argument("y1", type=float)
    c.add_argument("x2", type=float)
    c.add_argument("y2", type=float)
    c.set_defaults(func=cmd_drag)

    c = sub.add_parser("move", help="move the mouse to image-pixel X Y")
    c.add_argument("x", type=float)
    c.add_argument("y", type=float)
    c.set_defaults(func=cmd_move)

    c = sub.add_parser("type", help="type text into the focused field")
    c.add_argument("text")
    c.set_defaults(func=cmd_type)

    c = sub.add_parser("key", help="press a key combo, e.g. cmd+t")
    c.add_argument("combo")
    c.add_argument("--repeat", type=int, default=1, metavar="N",
                   help="press the combo N times")
    c.set_defaults(func=cmd_key)

    c = sub.add_parser("scroll", help="scroll at image-pixel X Y")
    c.add_argument("x", type=float)
    c.add_argument("y", type=float)
    c.add_argument("direction", choices=["up", "down"])
    c.add_argument("amount", type=int, nargs="?", default=3, help="lines (default 3)")
    c.set_defaults(func=cmd_scroll)

    c = sub.add_parser("hotkey", help="global hotkey that opens the picker (macOS)")
    c.add_argument("--combo", default="ctrl+cmd+p", help="key combo (default: ctrl+cmd+p)")
    c.add_argument("--install", action="store_true",
                   help="install a login LaunchAgent that runs this hotkey")
    c.add_argument("--uninstall", action="store_true", help="remove the LaunchAgent")
    c.set_defaults(func=cmd_hotkey)

    c = sub.add_parser(
        "agent",
        help="pick a window, then drive it from a floating agent panel (macOS)")
    c.add_argument("--agent", choices=["claude", "gemini"],
                   help="which agent CLI drives the window (default: first found)")
    c.set_defaults(func=cmd_agent)

    sub.add_parser("mcp", help="serve window control over MCP (stdio)"
                   ).set_defaults(func=cmd_mcp)
    sub.add_parser("raise", help="re-raise the current window").set_defaults(func=cmd_raise)
    sub.add_parser("status", help="show the current session").set_defaults(func=cmd_status)
    return p


def main(argv: list[str] | None = None) -> int:
    argv = sys.argv[1:] if argv is None else argv
    if not argv:
        from planchette import banner
        banner.print_banner()
        print()
        build_parser().print_help()
        return 0
    args = build_parser().parse_args(argv)
    try:
        return args.func(args)
    except Exception as exc:  # surface a clean message the driver can read and adapt to
        print(f"error: {exc}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main())
