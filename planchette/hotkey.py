"""Global hotkey daemon (macOS): press a combo anywhere -> `planchette agent`."""

import os
import plistlib
import subprocess
import sys
from pathlib import Path

import Quartz

from planchette._backend_macos import _KEYMAP, _MODMAP
from planchette.session import SESSION_DIR

LABEL = "com.planchette.hotkey"
PLIST = Path.home() / "Library" / "LaunchAgents" / f"{LABEL}.plist"
_MOD_BITS = (
    Quartz.kCGEventFlagMaskCommand | Quartz.kCGEventFlagMaskControl
    | Quartz.kCGEventFlagMaskAlternate | Quartz.kCGEventFlagMaskShift
)


def parse_combo(combo: str) -> tuple[int, int]:
    """'ctrl+cmd+p' -> (keycode, modifier flags). At least one modifier required."""
    *mods, base = combo.replace(" ", "").lower().split("+")
    if not mods:
        raise ValueError(f"hotkey needs a modifier, e.g. ctrl+cmd+p (got {combo!r})")
    flags = 0
    for m in mods:
        if m not in _MODMAP:
            raise ValueError(f"unknown modifier {m!r} in {combo!r}")
        flags |= _MODMAP[m]
    if base not in _KEYMAP:
        raise ValueError(f"unknown key {base!r} in {combo!r}")
    return _KEYMAP[base], flags


def run(combo: str) -> int:
    keycode, mods = parse_combo(combo)
    picker: subprocess.Popen | None = None

    def on_key(proxy, etype, event, refcon):
        nonlocal picker
        if etype != Quartz.kCGEventKeyDown:  # tap disabled by timeout/user input
            Quartz.CGEventTapEnable(tap, True)
            return event
        if (Quartz.CGEventGetIntegerValueField(event, Quartz.kCGKeyboardEventKeycode)
                == keycode and (Quartz.CGEventGetFlags(event) & _MOD_BITS) == mods):
            if picker is None or picker.poll() is not None:  # one overlay at a time
                picker = subprocess.Popen(
                    [sys.executable, "-m", "planchette.cli", "agent"])
            return None  # swallow the hotkey press
        return event

    tap = Quartz.CGEventTapCreate(
        Quartz.kCGSessionEventTap, Quartz.kCGHeadInsertEventTap,
        Quartz.kCGEventTapOptionDefault,
        Quartz.CGEventMaskBit(Quartz.kCGEventKeyDown), on_key, None)
    if tap is None:
        raise RuntimeError(
            "could not tap the keyboard — grant Accessibility (and Input "
            "Monitoring, if listed) to this Python in System Settings > "
            "Privacy & Security, then retry")
    src = Quartz.CFMachPortCreateRunLoopSource(None, tap, 0)
    Quartz.CFRunLoopAddSource(Quartz.CFRunLoopGetCurrent(), src,
                              Quartz.kCFRunLoopCommonModes)
    Quartz.CGEventTapEnable(tap, True)
    print(f"{combo} -> planchette agent  (ctrl-c to quit)", flush=True)
    try:
        Quartz.CFRunLoopRun()
    except KeyboardInterrupt:
        pass
    return 0


def install(combo: str) -> int:
    parse_combo(combo)  # validate before persisting
    SESSION_DIR.mkdir(parents=True, exist_ok=True)
    log = SESSION_DIR / "hotkey.log"
    PLIST.parent.mkdir(parents=True, exist_ok=True)
    PLIST.write_bytes(plistlib.dumps({
        "Label": LABEL,
        "ProgramArguments": [sys.executable, "-m", "planchette.cli",
                             "hotkey", "--combo", combo],
        "RunAtLoad": True,
        # Respawn on exit: also self-heals once the permission below is granted.
        "KeepAlive": True,
        "StandardOutPath": str(log),
        "StandardErrorPath": str(log),
    }))
    gui = f"gui/{os.getuid()}"
    subprocess.run(["launchctl", "bootout", gui, str(PLIST)],
                   capture_output=True)  # reinstall: drop any loaded copy first
    subprocess.run(["launchctl", "bootstrap", gui, str(PLIST)], check=True)
    print(f"installed: {combo} opens the agent panel (runs at login; log: {log})")
    print("If the hotkey does nothing: grant Accessibility to this Python in "
          "System Settings > Privacy & Security — the daemon retries on its own.")
    return 0


def uninstall() -> int:
    subprocess.run(["launchctl", "bootout", f"gui/{os.getuid()}", str(PLIST)],
                   capture_output=True)
    PLIST.unlink(missing_ok=True)
    print("uninstalled")
    return 0
