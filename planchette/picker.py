import math

import objc
import Quartz
from AppKit import (
    NSApplication, NSColor, NSWindow, NSView, NSBezierPath,
    NSBackingStoreBuffered, NSScreen, NSFont, NSAttributedString,
    NSFontAttributeName, NSForegroundColorAttributeName,
    NSGradient, NSGraphicsContext, NSShadow, NSShadowAttributeName,
    NSFontWeightMedium, NSCompositingOperationCopy, NSEvenOddWindingRule,
)
from Foundation import NSMakeRect, NSTimer

from planchette.windows import window_at_point, handle_from_cg, WindowHandle
from planchette._backend_macos import raw_windows

OVERLAY_OWNER = "planchette"  # excluded from hit-testing

CORNER_R = 12.0


def _rounded(r):
    return NSBezierPath.bezierPathWithRoundedRect_xRadius_yRadius_(
        r, CORNER_R, CORNER_R)


def flicker(phase: float) -> float:
    """Candle flicker: uneven brightness in [0.5, 1.0], deterministic.

    Three sines at incommensurate frequencies so the waver never settles
    into a visible repeating pulse.
    """
    w = (math.sin(phase * 0.13) + math.sin(phase * 0.31)
         + math.sin(phase * 0.53)) / 3.0
    return 0.75 + 0.25 * w


def wisp_pos(phase: float) -> float:
    """Wisp travel distance: monotonic, speed wavers ±60% around 22 px/tick.

    d/dphase = 22 + 13.2*cos(0.05*phase) > 0 always, so the wisp meanders
    (hurries, hesitates) but never slides backward.
    """
    return 22.0 * phase + 264.0 * math.sin(phase * 0.05)


def draw_seance(hl, phase):
    """Candle-flicker amber border with a ghost-white wisp wandering it.

    `hl` is an NSRect in the current view's coords; `phase` an animation tick.
    Shared by the picker overlay and the agent panel's working glow.
    """
    glow = flicker(phase)
    border = _rounded(hl)
    for width, alpha in ((10.0, 0.10), (6.0, 0.22), (2.5, 0.9)):  # glow layers
        NSColor.colorWithCalibratedRed_green_blue_alpha_(
            1.0, 0.72, 0.30, alpha * glow).set()
        border.setLineWidth_(width)
        border.stroke()
    # Wisp = one dash + one huge gap; advancing the dash phase moves it.
    # wisp_pos wavers the speed so it meanders instead of orbiting evenly.
    perim = (2.0 * (hl.size.width + hl.size.height)
             - (8.0 - 2.0 * math.pi) * CORNER_R)
    wisp = max(80.0, perim * 0.12)
    dash_phase = wisp_pos(phase) % perim
    for width, (r, g, b), alpha in ((9.0, (1.0, 0.85, 0.55), 0.35),
                                    (5.0, (1.0, 0.85, 0.55), 0.6),
                                    (2.5, (1.0, 0.97, 0.91), 1.0)):
        NSColor.colorWithCalibratedRed_green_blue_alpha_(r, g, b, alpha).set()
        p = _rounded(hl)
        p.setLineWidth_(width)
        p.setLineDash_count_phase_([wisp, perim - wisp], 2, dash_phase)
        p.stroke()


def draw_mark(x, y, size, alpha=0.9):
    """The icon (sparkle-cut planchette), same curves as assets/icon.svg.

    (x, y) is the bottom-left of a size×size box in the view's coords.
    """
    s = size / 100.0
    def pt(px, py):  # SVG y-down -> AppKit y-up
        return (x + px * s, y + (100.0 - py) * s)
    p = NSBezierPath.bezierPath()
    p.moveToPoint_(pt(50, 96))
    for c1, c2, end in (((22, 75), (7, 53), (9, 32)),
                        ((11, 11), (30, 4), (50, 4)),
                        ((70, 4), (89, 11), (91, 32)),
                        ((93, 53), (78, 75), (50, 96))):
        p.curveToPoint_controlPoint1_controlPoint2_(pt(*end), pt(*c1), pt(*c2))
    p.closePath()
    p.moveToPoint_(pt(50, 13))
    for c1, c2, end in (((52.3, 28.1), (61.9, 37.7), (77, 40)),
                        ((61.9, 42.3), (52.3, 51.9), (50, 67)),
                        ((47.7, 51.9), (38.1, 42.3), (23, 40)),
                        ((38.1, 37.7), (47.7, 28.1), (50, 13))):
        p.curveToPoint_controlPoint1_controlPoint2_(pt(*end), pt(*c1), pt(*c2))
    p.closePath()
    p.setWindingRule_(NSEvenOddWindingRule)  # punch the sparkle out
    NSColor.colorWithCalibratedRed_green_blue_alpha_(0.95, 0.91, 0.79, alpha).set()
    p.fill()


def _mouse_quartz() -> tuple[float, float]:
    """Cursor position in Quartz top-left coords (same space as window bounds)."""
    loc = Quartz.CGEventGetLocation(Quartz.CGEventCreate(None))
    return (loc.x, loc.y)


class _OverlayView(NSView):
    def initWithFrame_screenHeight_(self, frame, screen_height):
        self = objc.super(_OverlayView, self).initWithFrame_(frame)
        if self is None:
            return None
        self._screen_height = screen_height
        self._hl = None          # highlight rect in Quartz top-left coords
        self._hover_name = None  # "Owner — Title" of the hovered window
        self.selected = None     # chosen WindowHandle
        self._phase = 0          # animation tick counter
        self._timer = NSTimer.scheduledTimerWithTimeInterval_target_selector_userInfo_repeats_(
            1 / 30.0, self, "tick:", None, True)
        return self

    def tick_(self, timer):
        self._phase += 1
        if self._hl is not None:  # nothing animates until a window is hovered
            self.setNeedsDisplay_(True)

    # --- cmd+shift+5-style floating panel -----------------------------------

    PANEL_W, PANEL_H = 520, 54  # wide enough that the centered title clears the mark

    def _panel_rect(self):
        return NSMakeRect((self.bounds().size.width - self.PANEL_W) / 2.0,
                          48.0, self.PANEL_W, self.PANEL_H)

    def _in_panel(self, qx, qy) -> bool:
        p = self._panel_rect()
        ay = self._screen_height - qy  # Quartz top-left -> AppKit bottom-left
        return (p.origin.x <= qx <= p.origin.x + p.size.width
                and p.origin.y <= ay <= p.origin.y + p.size.height)

    def _draw_text(self, text, size, alpha, dy):
        glow = NSShadow.alloc().init()
        glow.setShadowColor_(NSColor.colorWithCalibratedRed_green_blue_alpha_(
            1.0, 0.72, 0.30, 0.9))
        glow.setShadowBlurRadius_(6.0)
        glow.setShadowOffset_((0.0, 0.0))
        attrs = {
            NSFontAttributeName:
                NSFont.monospacedSystemFontOfSize_weight_(size, NSFontWeightMedium),
            NSForegroundColorAttributeName:
                NSColor.colorWithCalibratedRed_green_blue_alpha_(
                    0.95, 0.91, 0.79, alpha),
            NSShadowAttributeName: glow,
        }
        s = NSAttributedString.alloc().initWithString_attributes_(text, attrs)
        p = self._panel_rect()
        # Fixed x, clear of the mark on the left — never slides under it.
        s.drawAtPoint_((p.origin.x + 58.0, p.origin.y + dy))

    def acceptsFirstResponder(self):
        return True

    def _update_highlight(self):
        x, y = _mouse_quartz()
        self._hl = None
        self._hover_name = None
        if not self._in_panel(x, y):  # the panel isn't a window to pick
            win = window_at_point(raw_windows(), x, y, exclude_owner=OVERLAY_OWNER)
            if win is not None:
                b = win["kCGWindowBounds"]
                self._hl = (b["X"], b["Y"], b["Width"], b["Height"])
                owner = win.get("kCGWindowOwnerName", "")
                title = win.get("kCGWindowName", "")  # blank w/o Screen Recording
                self._hover_name = f"{owner} — {title}" if title else owner
        self.setNeedsDisplay_(True)

    def mouseMoved_(self, event):
        self._update_highlight()

    def mouseDown_(self, event):
        x, y = _mouse_quartz()
        if self._in_panel(x, y):  # click on the panel = cancel, not pick-through
            self.selected = None
            NSApplication.sharedApplication().stop_(None)
            return
        win = window_at_point(raw_windows(), x, y, exclude_owner=OVERLAY_OWNER)
        if win is not None:
            self.selected = handle_from_cg(win)
        NSApplication.sharedApplication().stop_(None)

    def keyDown_(self, event):
        if event.keyCode() == 53:  # Escape
            self.selected = None
            NSApplication.sharedApplication().stop_(None)

    # --- séance highlight ----------------------------------------------------

    def _draw_mist(self, hl):
        """Faint warm mist drifting slowly up the hovered window."""
        band = max(120.0, hl.size.height * 0.35)
        y = hl.origin.y - band + (self._phase * 3.0) % (hl.size.height + 2 * band)
        gold = NSColor.colorWithCalibratedRed_green_blue_alpha_
        grad = NSGradient.alloc().initWithColors_(
            [gold(1.0, 0.80, 0.45, 0.0),
             gold(1.0, 0.80, 0.45, 0.10),
             gold(1.0, 0.80, 0.45, 0.0)])
        NSGraphicsContext.saveGraphicsState()
        _rounded(hl).addClip()
        grad.drawFromPoint_toPoint_options_(
            (hl.origin.x, y), (hl.origin.x, y + band), 0)
        NSGraphicsContext.restoreGraphicsState()

    def drawRect_(self, rect):
        # Dim the whole screen, warm brown-black like a candlelit room.
        NSColor.colorWithCalibratedRed_green_blue_alpha_(
            0.07, 0.04, 0.02, 0.35).set()
        NSBezierPath.fillRect_(self.bounds())
        if self._hl is not None:
            # Convert Quartz top-left rect -> AppKit bottom-left view rect.
            qx, qy, qw, qh = self._hl
            view_y = self._screen_height - (qy + qh)
            hl = NSMakeRect(qx, view_y, qw, qh)
            # Punch the dim out of the highlighted window, then light the candles.
            NSGraphicsContext.saveGraphicsState()
            NSGraphicsContext.currentContext().setCompositingOperation_(
                NSCompositingOperationCopy)
            NSColor.clearColor().set()
            _rounded(hl).fill()
            NSGraphicsContext.restoreGraphicsState()
            self._draw_mist(hl)
            draw_seance(hl, self._phase)
        # Floating control bar, bottom-center (like the screenshot tool's).
        pr = self._panel_rect()
        NSColor.colorWithCalibratedWhite_alpha_(0.13, 0.95).set()
        NSBezierPath.bezierPathWithRoundedRect_xRadius_yRadius_(
            pr, 12.0, 12.0).fill()
        draw_mark(pr.origin.x + 11, pr.origin.y + 9, 36)
        name = self._hover_name or "Point the planchette at a window"
        if len(name) > 56:  # 520 wide - 58 text x - 12 pad ≈ 56 mono-13 chars
            name = name[:55] + "…"
        self._draw_text(name, 13, 1.0, 29)
        self._draw_text("click to summon   ·   esc to banish", 11, 0.55, 10)


def pick_window() -> WindowHandle | None:
    app = NSApplication.sharedApplication()
    screen = NSScreen.mainScreen()
    frame = screen.frame()
    screen_height = frame.size.height

    window = NSWindow.alloc().initWithContentRect_styleMask_backing_defer_(
        frame, 0, NSBackingStoreBuffered, False
    )
    window.setOpaque_(False)
    window.setBackgroundColor_(NSColor.clearColor())
    window.setLevel_(Quartz.kCGScreenSaverWindowLevel)
    window.setIgnoresMouseEvents_(False)
    window.setAcceptsMouseMovedEvents_(True)

    view = _OverlayView.alloc().initWithFrame_screenHeight_(frame, screen_height)
    window.setContentView_(view)
    window.makeKeyAndOrderFront_(None)
    window.makeFirstResponder_(view)
    app.activateIgnoringOtherApps_(True)
    view._update_highlight()

    app.run()  # blocks until stop_() is called in mouseDown_/keyDown_
    view._timer.invalidate()
    window.orderOut_(None)
    return view.selected
