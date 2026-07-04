import time

import Quartz
from AppKit import (
    NSRunningApplication,
    NSApplicationActivateIgnoringOtherApps,
    NSWorkspace,
)
from PIL import Image
from ApplicationServices import (
    AXUIElementCreateApplication,
    AXUIElementCopyAttributeValue,
    AXUIElementPerformAction,
    AXValueGetValue,
    kAXWindowsAttribute,
    kAXTitleAttribute,
    kAXPositionAttribute,
    kAXSizeAttribute,
    kAXRaiseAction,
    kAXValueCGPointType,
    kAXValueCGSizeType,
)

from planchette.windows import WindowHandle, handle_from_cg


def raw_windows() -> list[dict]:
    """All on-screen windows as raw CG dicts, front-to-back (picker hit-testing)."""
    return list(
        Quartz.CGWindowListCopyWindowInfo(
            Quartz.kCGWindowListOptionOnScreenOnly,
            Quartz.kCGNullWindowID,
        )
    )


def list_windows() -> list[WindowHandle]:
    """Normal (layer-0), non-tiny windows, front-to-back."""
    return [
        handle_from_cg(w)
        for w in raw_windows()
        if int(w.get("kCGWindowLayer", 0)) == 0
        and w["kCGWindowBounds"]["Width"] >= 50
        and w["kCGWindowBounds"]["Height"] >= 50
    ]


def find_window(window_id: int) -> WindowHandle | None:
    """Live info for one window (even if occluded); None if closed/minimized."""
    infos = Quartz.CGWindowListCopyWindowInfo(
        Quartz.kCGWindowListOptionIncludingWindow, window_id
    )
    for win in infos or []:
        if int(win["kCGWindowNumber"]) == window_id:
            return handle_from_cg(win)
    return None


def capture(handle: WindowHandle) -> tuple[Image.Image, int, int]:
    """Screenshot just the given window. Returns (rgb_image, width_px, height_px)."""
    cg = Quartz.CGWindowListCreateImage(
        Quartz.CGRectNull,
        Quartz.kCGWindowListOptionIncludingWindow,
        handle.window_id,
        Quartz.kCGWindowImageBoundsIgnoreFraming,
    )
    if cg is None:
        raise RuntimeError(
            "capture failed (None) — grant Screen Recording permission to this app."
        )
    w = Quartz.CGImageGetWidth(cg)
    h = Quartz.CGImageGetHeight(cg)
    bpr = Quartz.CGImageGetBytesPerRow(cg)
    data = Quartz.CGDataProviderCopyData(Quartz.CGImageGetDataProvider(cg))
    img = Image.frombuffer("RGBA", (w, h), bytes(data), "raw", "BGRA", bpr, 1)
    return img.convert("RGB"), w, h


def _ax_frame(w) -> tuple[float, float, float, float] | None:
    err, pos = AXUIElementCopyAttributeValue(w, kAXPositionAttribute, None)
    if err != 0:
        return None
    err, size = AXUIElementCopyAttributeValue(w, kAXSizeAttribute, None)
    if err != 0:
        return None
    ok_p, pt = AXValueGetValue(pos, kAXValueCGPointType, None)
    ok_s, sz = AXValueGetValue(size, kAXValueCGSizeType, None)
    if not (ok_p and ok_s):
        return None
    return (pt.x, pt.y, sz.width, sz.height)


def raise_window(handle: WindowHandle) -> None:
    """Activate the owning app and raise its matching window to the front."""
    app = NSRunningApplication.runningApplicationWithProcessIdentifier_(handle.pid)
    if app is not None:
        app.activateWithOptions_(NSApplicationActivateIgnoringOtherApps)

    ax_app = AXUIElementCreateApplication(handle.pid)
    err, windows = AXUIElementCopyAttributeValue(ax_app, kAXWindowsAttribute, None)
    if err != 0 or not windows:
        return  # best-effort; app activation above may already suffice

    # Geometry beats title: titles go stale (browser tabs retitle the window),
    # while callers pass bounds freshly read from the live window.
    target = None
    for w in windows:
        f = _ax_frame(w)
        if f and all(abs(a - b) <= 3 for a, b in
                     zip(f, (handle.x, handle.y, handle.width, handle.height))):
            target = w
            break
    if target is None and handle.title:
        for w in windows:
            e, t = AXUIElementCopyAttributeValue(w, kAXTitleAttribute, None)
            if e == 0 and t == handle.title:
                target = w
                break
    AXUIElementPerformAction(target if target is not None else windows[0],
                             kAXRaiseAction)


def frontmost_pid() -> int:
    app = NSWorkspace.sharedWorkspace().frontmostApplication()
    return int(app.processIdentifier()) if app is not None else 0


def activate_pid(pid: int) -> None:
    app = NSRunningApplication.runningApplicationWithProcessIdentifier_(pid)
    if app is not None:
        app.activateWithOptions_(NSApplicationActivateIgnoringOtherApps)


# Keycodes for the keys the computer-use tool commonly emits.
# ponytail: ANSI-US keycodes; non-US layouts get wrong letters — swap to a
# layout-aware map (UCKeyTranslate) if anyone reports it.
_KEYMAP = {
    "return": 36, "enter": 36, "tab": 48, "space": 49, "delete": 51,
    "backspace": 51, "escape": 53, "esc": 53,
    "left": 123, "right": 124, "down": 125, "up": 126,
    "page_up": 116, "page_down": 121, "home": 115, "end": 119,
    "a": 0, "s": 1, "d": 2, "f": 3, "h": 4, "g": 5, "z": 6, "x": 7,
    "c": 8, "v": 9, "b": 11, "q": 12, "w": 13, "e": 14, "r": 15,
    "y": 16, "t": 17, "o": 31, "u": 32, "i": 34, "p": 35, "l": 37,
    "j": 38, "k": 40, "n": 45, "m": 46,
}
_MODMAP = {
    "cmd": Quartz.kCGEventFlagMaskCommand, "command": Quartz.kCGEventFlagMaskCommand,
    "super": Quartz.kCGEventFlagMaskCommand,
    "ctrl": Quartz.kCGEventFlagMaskControl, "control": Quartz.kCGEventFlagMaskControl,
    "alt": Quartz.kCGEventFlagMaskAlternate, "option": Quartz.kCGEventFlagMaskAlternate,
    "shift": Quartz.kCGEventFlagMaskShift,
}


def _post(event, pid: int) -> None:
    # pid-targeted delivery (CGEventPostToPid) looked ideal — no focus steal —
    # but Chromium never routes pid-posted events to web content, even when
    # frontmost: browser UI reacts, the page silently drops them. So: global
    # tap for everything; cli._front raises the target first so events land
    # on the right window. pid is kept for interface parity and unused.
    Quartz.CGEventPost(Quartz.kCGHIDEventTap, event)


def move(sx: float, sy: float, pid: int = 0) -> None:
    _post(Quartz.CGEventCreateMouseEvent(None, Quartz.kCGEventMouseMoved, (sx, sy), 0),
          pid)


_BUTTONS = {
    "left": (Quartz.kCGEventLeftMouseDown, Quartz.kCGEventLeftMouseUp,
             Quartz.kCGMouseButtonLeft),
    "right": (Quartz.kCGEventRightMouseDown, Quartz.kCGEventRightMouseUp,
              Quartz.kCGMouseButtonRight),
}


def click(sx: float, sy: float, count: int = 1, pid: int = 0, button: str = "left") -> None:
    down, up, btn = _BUTTONS[button]
    move(sx, sy, pid)
    for n in range(1, count + 1):  # macOS needs clickState=2 on the second pair
        for etype in (down, up):
            e = Quartz.CGEventCreateMouseEvent(None, etype, (sx, sy), btn)
            Quartz.CGEventSetIntegerValueField(e, Quartz.kCGMouseEventClickState, n)
            _post(e, pid)
            if etype is down:
                time.sleep(0.04)  # zero-length presses get dropped by some UIs


def drag(sx1: float, sy1: float, sx2: float, sy2: float, pid: int = 0) -> None:
    move(sx1, sy1, pid)
    _post(Quartz.CGEventCreateMouseEvent(
        None, Quartz.kCGEventLeftMouseDown, (sx1, sy1), Quartz.kCGMouseButtonLeft), pid)
    steps = 12  # apps sample drag position; intermediate points make the drag register
    for i in range(1, steps + 1):
        x = sx1 + (sx2 - sx1) * i / steps
        y = sy1 + (sy2 - sy1) * i / steps
        _post(Quartz.CGEventCreateMouseEvent(
            None, Quartz.kCGEventLeftMouseDragged, (x, y), Quartz.kCGMouseButtonLeft), pid)
        time.sleep(0.02)
    _post(Quartz.CGEventCreateMouseEvent(
        None, Quartz.kCGEventLeftMouseUp, (sx2, sy2), Quartz.kCGMouseButtonLeft), pid)


def type_text(text: str, pid: int = 0) -> None:
    n = len(text.encode("utf-16-le")) // 2  # UTF-16 units, not code points (emoji)
    down = Quartz.CGEventCreateKeyboardEvent(None, 0, True)
    Quartz.CGEventKeyboardSetUnicodeString(down, n, text)
    _post(down, pid)
    up = Quartz.CGEventCreateKeyboardEvent(None, 0, False)
    Quartz.CGEventKeyboardSetUnicodeString(up, n, text)
    _post(up, pid)


def key(combo: str, pid: int = 0) -> None:
    parts = combo.replace(" ", "").split("+")
    *mods, base = parts
    flags = 0
    for m in mods:
        flags |= _MODMAP.get(m.lower(), 0)
    keycode = _KEYMAP.get(base.lower())
    if keycode is None:
        raise KeyError(f"unmapped key: {combo!r}")
    down = Quartz.CGEventCreateKeyboardEvent(None, keycode, True)
    Quartz.CGEventSetFlags(down, flags)
    up = Quartz.CGEventCreateKeyboardEvent(None, keycode, False)
    Quartz.CGEventSetFlags(up, flags)
    # The CLI fronts the target around every input (cli._front): menu shortcuts
    # only dispatch in the active app, and Chromium drops ALL input posted to a
    # background pid — so no per-combo focus dance here anymore.
    _post(down, pid)
    _post(up, pid)


def scroll(sx: float, sy: float, direction: str, amount: int = 3, pid: int = 0) -> None:
    # Scroll events don't route to a window when delivered per-process, but
    # macOS scrolls the window under the cursor without activating it — so hop
    # the real cursor there, scroll through the global tap, and put it back.
    cur = Quartz.CGEventGetLocation(Quartz.CGEventCreate(None))
    move(sx, sy)
    time.sleep(0.15)  # routing samples the cursor async; let the move land first
    dy = amount if direction == "up" else -amount
    _post(Quartz.CGEventCreateScrollWheelEvent(None, Quartz.kCGScrollEventUnitLine, 1, dy), 0)
    if pid:  # only restore when driving a background target
        time.sleep(0.15)
        move(cur.x, cur.y)
