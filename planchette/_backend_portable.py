"""Windows / X11-Linux backend: pywinctl (windows), mss (capture), pynput (input).

ponytail: not yet exercised on real Windows/Linux hardware — interface-checked
by tests, field-verified when someone runs it there. Wayland is unsupported by
design (no synthetic input or capture without portals).
"""
import time

import mss
import pywinctl
from PIL import Image
from pynput.keyboard import Controller as _KeyboardController, Key
from pynput.mouse import Button, Controller as _MouseController

from planchette.windows import WindowHandle

_mouse = _MouseController()
_keyboard = _KeyboardController()


def _to_handle(w) -> WindowHandle:
    return WindowHandle(
        window_id=int(w.getHandle()),
        pid=0,  # pywinctl exposes no portable pid; nothing off-macOS needs it
        x=float(w.left), y=float(w.top),
        width=float(w.width), height=float(w.height),
        owner=w.getAppName() or "",
        title=w.title or "",
    )


def list_windows() -> list[WindowHandle]:
    return [_to_handle(w) for w in pywinctl.getAllWindows() if w.title]


def _find_raw(window_id: int):
    for w in pywinctl.getAllWindows():
        if int(w.getHandle()) == window_id:
            return w
    return None


def find_window(window_id: int) -> WindowHandle | None:
    w = _find_raw(window_id)
    return _to_handle(w) if w is not None else None


def raise_window(handle: WindowHandle) -> None:
    w = _find_raw(handle.window_id)
    if w is not None:
        w.activate()


def frontmost_pid() -> int:
    return 0  # unknown here; 0 tells the CLI "nothing to hand focus back to"


def activate_pid(pid: int) -> None:
    pass  # input follows real focus on these platforms; raise_window did the work


def capture(handle: WindowHandle) -> tuple[Image.Image, int, int]:
    # Front-and-control: the window is raised before capture, so grabbing its
    # screen region is equivalent to per-window capture.
    raise_window(handle)
    region = {"left": int(handle.x), "top": int(handle.y),
              "width": int(handle.width), "height": int(handle.height)}
    with mss.mss() as sct:
        shot = sct.grab(region)
    img = Image.frombytes("RGB", shot.size, shot.rgb)
    return img, img.width, img.height


# pid is accepted for interface parity with the macOS backend and ignored:
# pynput has no per-process posting, so input follows real focus here.


def move(sx: float, sy: float, pid: int = 0) -> None:
    _mouse.position = (sx, sy)


def click(sx: float, sy: float, count: int = 1, pid: int = 0, button: str = "left") -> None:
    _mouse.position = (sx, sy)
    _mouse.click(Button.right if button == "right" else Button.left, count)


def drag(sx1: float, sy1: float, sx2: float, sy2: float, pid: int = 0) -> None:
    _mouse.position = (sx1, sy1)
    _mouse.press(Button.left)
    steps = 12  # apps sample drag position; intermediate points make the drag register
    for i in range(1, steps + 1):
        _mouse.position = (sx1 + (sx2 - sx1) * i / steps, sy1 + (sy2 - sy1) * i / steps)
        time.sleep(0.02)
    _mouse.release(Button.left)


def type_text(text: str, pid: int = 0) -> None:
    _keyboard.type(text)


_KEYS = {
    "cmd": Key.cmd, "command": Key.cmd, "super": Key.cmd,
    "ctrl": Key.ctrl, "control": Key.ctrl,
    "alt": Key.alt, "option": Key.alt, "shift": Key.shift,
    "return": Key.enter, "enter": Key.enter, "tab": Key.tab, "space": Key.space,
    "delete": Key.backspace, "backspace": Key.backspace,
    "escape": Key.esc, "esc": Key.esc,
    "left": Key.left, "right": Key.right, "up": Key.up, "down": Key.down,
    "page_up": Key.page_up, "page_down": Key.page_down,
    "home": Key.home, "end": Key.end,
}


def key(combo: str, pid: int = 0) -> None:
    parts = combo.replace(" ", "").split("+")
    *mods, base = parts
    mod_keys = [_KEYS[m.lower()] for m in mods if m.lower() in _KEYS]
    base_key = _KEYS.get(base.lower(), base if len(base) == 1 else None)
    if base_key is None:
        raise KeyError(f"unmapped key: {combo!r}")
    with _keyboard.pressed(*mod_keys):
        _keyboard.press(base_key)
        _keyboard.release(base_key)


def scroll(sx: float, sy: float, direction: str, amount: int = 3, pid: int = 0) -> None:
    _mouse.position = (sx, sy)
    _mouse.scroll(0, amount if direction == "up" else -amount)
