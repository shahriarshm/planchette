from dataclasses import dataclass


@dataclass
class WindowHandle:
    window_id: int
    pid: int
    x: float
    y: float
    width: float
    height: float
    owner: str
    title: str


def handle_from_cg(win: dict) -> WindowHandle:
    b = win["kCGWindowBounds"]
    return WindowHandle(
        window_id=int(win["kCGWindowNumber"]),
        pid=int(win.get("kCGWindowOwnerPID", 0)),
        x=float(b["X"]),
        y=float(b["Y"]),
        width=float(b["Width"]),
        height=float(b["Height"]),
        owner=str(win.get("kCGWindowOwnerName", "")),
        title=str(win.get("kCGWindowName", "")),
    )


def match_windows(windows: list[WindowHandle], pattern: str) -> list[WindowHandle]:
    """Windows whose owner or title contains pattern (case-insensitive), front-to-back."""
    p = pattern.lower()
    return [w for w in windows if p in w.owner.lower() or p in w.title.lower()]


def window_at_point(
    windows: list[dict], x: float, y: float, exclude_owner: str | None = None
) -> dict | None:
    """Topmost normal window whose bounds contain (x, y), in Quartz top-left coords.

    `windows` is front-to-back ordered (as returned by raw_windows), so the
    first match is the frontmost. Non-zero layers (menu bar, dock, our overlay)
    are skipped.
    """
    for win in windows:
        if int(win.get("kCGWindowLayer", 0)) != 0:
            continue
        if exclude_owner and win.get("kCGWindowOwnerName") == exclude_owner:
            continue
        b = win["kCGWindowBounds"]
        if b["X"] <= x <= b["X"] + b["Width"] and b["Y"] <= y <= b["Y"] + b["Height"]:
            return win
    return None
