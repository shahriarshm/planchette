"""Floating agent panel: type a goal, a headless agent CLI drives the picked window."""

import json
import os
import shutil
import subprocess
import threading
from dataclasses import dataclass
from typing import Callable

from planchette import session
from planchette.windows import WindowHandle

MAX_LINE = 100  # tool one-liners: whitespace-collapsed, truncated to this


def _one_line(text: str) -> str:
    text = " ".join(text.split())
    return text[: MAX_LINE - 1] + "…" if len(text) > MAX_LINE else text


def render_event(obj: dict) -> str | None:
    """One display string per stream-json event; None = show nothing."""
    if obj.get("type") == "assistant":
        parts = []
        for block in obj.get("message", {}).get("content", []):
            kind = block.get("type")
            if kind == "text" and block.get("text", "").strip():
                parts.append(block["text"].strip())
            elif kind == "tool_use":
                name = block.get("name", "?")
                inp = block.get("input", {})
                if name == "Bash":
                    parts.append("→ " + _one_line(inp.get("command", "")))
                elif name == "Read":
                    parts.append("→ read "
                                 + os.path.basename(inp.get("file_path", "?")))
                else:
                    parts.append(f"→ {name}")
        return "\n".join(parts) or None
    if obj.get("type") == "result":
        if obj.get("is_error"):
            return "✗ " + _one_line(str(obj.get("result")
                                        or obj.get("subtype", "error")))
        return "— done"
    return None  # system/init, user (tool results), stream noise


EXTRA_BIN_DIRS = (
    os.path.expanduser("~/.local/bin"),  # uv tool / claude native install
    "/opt/homebrew/bin",                 # brew (incl. node/npm shims)
    "/usr/local/bin",
)
ALLOWED_TOOLS = ("Bash(planchette:*)", "Read")


def build_env() -> dict:
    """os.environ with common install dirs appended to PATH (LaunchAgents get a bare one)."""
    env = dict(os.environ)
    parts = env.get("PATH", "").split(":")
    parts += [d for d in EXTRA_BIN_DIRS if d not in parts]
    env["PATH"] = ":".join(parts)
    return env


@dataclass(frozen=True)
class AgentAdapter:
    name: str
    bins: tuple[str, ...]
    models: tuple[str, ...]  # model-picker choices; first entry is the default
    build_argv: Callable[[str, str, str, str | None], list[str]]
    make_parser: Callable[[], Callable[[dict], tuple[str | None, str | None]]]
    setup: Callable[[], None] | None
    hint: str
    env_extra: dict | None = None  # merged into the spawn environment


def find_bin(adapter: AgentAdapter, env: dict | None = None) -> str | None:
    path = (env or build_env())["PATH"]
    for b in adapter.bins:
        hit = shutil.which(b, path=path)
        if hit:
            return hit
    return None


def available_agents(env: dict | None = None) -> list[tuple[AgentAdapter, str]]:
    """(adapter, binary path) for each registered agent found on PATH,
    in registry order."""
    env = env or build_env()
    out = []
    for adapter in AGENTS.values():
        bin_ = find_bin(adapter, env)
        if bin_:
            out.append((adapter, bin_))
    return out


def build_prompt(handle: WindowHandle, goal: str) -> str:
    return (
        f'You are driving the macOS window "{handle.owner} — {handle.title}" '
        "through the `planchette` CLI. The window is already picked — "
        "do NOT run `planchette pick`. Loop until the goal is done: run "
        "`planchette capture`, view the PNG at the path it prints, then run ONE action "
        "— `planchette click X Y` (add --double to double-click), "
        '`planchette move X Y`, `planchette type "text"` (click the field '
        'first), `planchette key "cmd+t"`, or `planchette scroll X Y up|down '
        "[lines]` — where X Y are pixels in that image, origin top-left. "
        "Re-capture after every action; never act on a stale screenshot. "
        "Stop and report instead of guessing or doing anything destructive.\n\n"
        "Goal: " + goal
    )


def build_argv(claude_bin: str, prompt: str, model: str,
               resume: str | None = None) -> list[str]:
    argv = [claude_bin, "-p", prompt,
            "--output-format", "stream-json", "--verbose",
            "--model", model]
    if resume:
        argv += ["--resume", resume]
    return argv + ["--allowedTools", *ALLOWED_TOOLS]  # variadic: keep last


def _make_claude_parser():
    def parse(obj: dict) -> tuple[str | None, str | None]:
        return obj.get("session_id"), render_event(obj)
    return parse


CLAUDE_ADAPTER = AgentAdapter(
    name="claude",
    bins=("claude",),
    # ponytail: hardcoded list — the claude CLI has no headless "list models";
    # aliases/ids verified against `claude --help` 2026-07-06
    models=("claude-sonnet-5", "claude-opus-4-8",
            "claude-haiku-4-5", "claude-fable-5"),
    build_argv=build_argv,
    make_parser=_make_claude_parser,
    setup=None,
    hint=("claude CLI not found — install Claude Code "
          "(https://claude.com/claude-code) so `claude` is on PATH, "
          "then press the hotkey again."),
)

AGENTS = {"claude": CLAUDE_ADAPTER}


GEMINI_SETTINGS = {"tools": {
    "core": ["run_shell_command(planchette)", "read_file"],
    "allowed": ["run_shell_command(planchette)", "read_file"],
}}


def _setup_gemini() -> None:
    # Workspace settings in the spawn cwd cap gemini's toolset to planchette
    # + file reads, which is what makes --approval-mode=yolo safe here.
    # Validated by the 2026-07-06 smoke test (gemini-smoke-results.md).
    d = session.SESSION_DIR / ".gemini"
    d.mkdir(parents=True, exist_ok=True)
    (d / "settings.json").write_text(json.dumps(GEMINI_SETTINGS))


def _build_gemini_argv(bin: str, prompt: str, model: str,
                       resume: str | None = None) -> list[str]:
    argv = [bin, "-p", prompt,
            "--output-format", "stream-json", "--approval-mode=yolo",
            "-m", model]
    if resume:
        argv += ["-r", resume]
    return argv


def _make_gemini_parser():
    buf: list[str] = []

    def flush() -> str:
        text, buf[:] = "".join(buf).strip(), []
        return text

    def parse(obj: dict) -> tuple[str | None, str | None]:
        t = obj.get("type")
        sid = obj.get("session_id") if t == "init" else None
        if t == "message" and obj.get("role") == "assistant":
            buf.append(obj.get("content") or "")
            return sid, None
        pending = flush()
        if t == "tool_use":
            cmd = (obj.get("parameters") or {}).get("command")
            line = "→ " + _one_line(cmd) if cmd else f"→ {obj.get('tool_name', '?')}"
            return sid, (pending + "\n" + line if pending else line)
        if t == "result":
            if obj.get("status") == "error":
                msg = (obj.get("error") or {}).get("message") or "error"
                tail = "✗ " + _one_line(str(msg))
            else:
                tail = "— done"
            return sid, (pending + "\n" + tail if pending else tail)
        return sid, (pending or None)

    return parse


AGENTS["gemini"] = AgentAdapter(
    name="gemini",
    bins=("gemini",),
    # ponytail: hardcoded list — ids grepped from the installed CLI bundle
    # (gemini-cli 0.49.0, DEFAULT_GEMINI_MODEL = gemini-2.5-pro)
    models=("gemini-2.5-pro", "gemini-2.5-flash",
            "gemini-3-pro-preview", "gemini-3-flash-preview"),
    build_argv=_build_gemini_argv,
    make_parser=_make_gemini_parser,
    setup=_setup_gemini,
    hint=("gemini CLI not found — install Gemini CLI "
          "(https://github.com/google-gemini/gemini-cli) so `gemini` is on "
          "PATH, then press the hotkey again."),
    env_extra={"GEMINI_CLI_TRUST_WORKSPACE": "true"},
)


def run_panel(handle: WindowHandle, agent: str | None = None) -> int:
    """Floating prompt+log panel; blocks until closed (Esc or close button)."""
    import objc
    from AppKit import (
        NSApplication, NSBackingStoreBuffered, NSBezelStyleRounded, NSButton,
        NSColor, NSFloatingWindowLevel,
        NSFont, NSFontManager, NSFontWeightRegular, NSItalicFontMask,
        NSObject, NSPanel, NSScreen,
        NSPopUpButton, NSScrollView, NSTextField, NSTextFieldRoundedBezel, NSTextView,
        NSTimer, NSView, NSViewHeightSizable, NSViewWidthSizable, NSWindow,
        NSWindowStyleMaskClosable, NSWindowStyleMaskNonactivatingPanel,
        NSWindowStyleMaskTitled, NSWindowStyleMaskUtilityWindow,
        NSFontAttributeName, NSForegroundColorAttributeName,
        NSUnderlineStyleAttributeName,
    )
    from Foundation import (
        NSAttributedString, NSAttributedStringMarkdownParsingOptions,
        NSMakeRange, NSMakeRect,
    )

    from planchette import backend
    from planchette.picker import draw_seance

    W, H = 640, 320
    GLOW_PAD = 7.0  # room around the window so the stroke isn't clipped
    env = build_env()
    avail = available_agents(env)               # [(adapter, bin), ...]
    agents_by_name = {a.name: (a, b) for a, b in avail}
    forced_missing = agent is not None and agent not in agents_by_name
    default_name = (agent if agent and not forced_missing
                    else (avail[0][0].name if avail else None))
    # Séance palette, lifted from the picker overlay (picker.py) so the log
    # reads as the same ritual. Fixed dark background = one contrast story,
    # no light/dark-mode fork.
    rgba = NSColor.colorWithCalibratedRed_green_blue_alpha_
    INK = rgba(0.07, 0.04, 0.02, 1.0)        # candlelit room
    PARCHMENT = rgba(0.95, 0.91, 0.79, 1.0)  # agent prose
    AMBER = rgba(1.0, 0.72, 0.30, 1.0)       # user messages, links
    DIM = rgba(0.95, 0.91, 0.79, 0.55)       # tool/status chatter
    TEXT_SIZES = (("Small", 12), ("Medium", 14), ("Large", 17))
    state = {}  # fonts; rebuilt when the text-size setting changes

    def set_fonts(size):
        state["size"] = size
        state["body"] = NSFont.systemFontOfSize_(size)
        state["bold"] = NSFont.boldSystemFontOfSize_(size)
        state["mono"] = NSFont.monospacedSystemFontOfSize_weight_(
            size - 1.0, NSFontWeightRegular)
        state["newline"] = NSAttributedString.alloc().initWithString_attributes_(
            "\n", {NSFontAttributeName: state["body"]})

    set_fonts(float(session.load_settings().get("text_size", 14)))
    md_opts = NSAttributedStringMarkdownParsingOptions.alloc().init()
    md_opts.setInterpretedSyntax_(2)  # inline-only, keep newlines; block
    #                                   syntax (#, -, >) stays literal text
    PLAIN_PREFIXES = ("› ", "→ ", "✗ ", "— ")  # goal echo / tool / error / status

    def render_line(line, plain):
        """One attributed log line: markdown for agent prose, verbatim mono
        for status/command lines (markdown would eat their * _ ` chars)."""
        if line.strip() and not (set(line) - set("█▄▀ ")):  # icon art (banner.MINI)
            out = NSAttributedString.alloc().initWithString_(line).mutableCopy()
            full = NSMakeRange(0, out.length())
            out.addAttribute_value_range_(NSFontAttributeName, state["mono"], full)
            out.addAttribute_value_range_(NSForegroundColorAttributeName, AMBER, full)
            return out
        parsed = None
        if not plain:
            parsed, _ = (NSAttributedString.alloc()
                         .initWithMarkdownString_options_baseURL_error_(
                             line, md_opts, None, None))
        if parsed is None:  # plain line, or markdown parse failure
            parsed = NSAttributedString.alloc().initWithString_(line)
        out = parsed.mutableCopy()
        full = NSMakeRange(0, out.length())
        out.addAttribute_value_range_(
            NSFontAttributeName, state["mono"] if plain else state["body"], full)
        out.addAttribute_value_range_(
            NSForegroundColorAttributeName, PARCHMENT, full)
        if line.startswith("› "):           # user message: amber + bold
            out.addAttribute_value_range_(NSFontAttributeName, state["bold"], full)
            out.addAttribute_value_range_(
                NSForegroundColorAttributeName, AMBER, full)
        elif line.startswith(("→ ", "— ")):  # tool/status chatter: dimmed
            out.addAttribute_value_range_(
                NSForegroundColorAttributeName, DIM, full)

        def style(intent, rng, stop):
            if not intent:
                return
            v = int(intent)  # bitmask: 1 italic, 2 bold, 4 code
            f = (state["mono"] if v & 4 else state["bold"] if v & 2
                 else state["body"])
            if v & 1:
                f = (NSFontManager.sharedFontManager()
                     .convertFont_toHaveTrait_(f, NSItalicFontMask))
            out.addAttribute_value_range_(NSFontAttributeName, f, rng)

        out.enumerateAttribute_inRange_options_usingBlock_(
            "NSInlinePresentationIntent", full, 0, style)
        return out

    screen_h = NSScreen.mainScreen().frame().size.height

    class _GlowView(NSView):
        phase = 0

        def drawRect_(self, rect):
            b = self.bounds()
            draw_seance(NSMakeRect(b.origin.x + GLOW_PAD, b.origin.y + GLOW_PAD,
                                   b.size.width - 2 * GLOW_PAD,
                                   b.size.height - 2 * GLOW_PAD), self.phase)

    # Séance glow around the target while claude works — pure vibe, no input.
    glow = NSWindow.alloc().initWithContentRect_styleMask_backing_defer_(
        NSMakeRect(0, 0, 100, 100), 0, NSBackingStoreBuffered, False)
    glow.setOpaque_(False)
    glow.setBackgroundColor_(NSColor.clearColor())
    glow.setIgnoresMouseEvents_(True)
    glow.setLevel_(NSFloatingWindowLevel)
    glow_view = _GlowView.alloc().initWithFrame_(NSMakeRect(0, 0, 100, 100))
    glow.setContentView_(glow_view)

    # Defined in-function (AppKit import is lazy); fine — run_panel runs once
    # per process, so the objc class is registered exactly once.
    class _Controller(NSObject):
        def initWithPanel_log_field_name_(self, panel, log, field, name):
            self = objc.super(_Controller, self).init()
            self.panel, self.log, self.field = panel, log, field
            self.agent_name = name
            self.proc = None
            self.session_id = None
            self.glow_timer = None
            self.chunks = []  # raw log text, re-rendered on size change
            return self

        def submit_(self, sender):
            goal = str(self.field.stringValue()).strip()
            if not goal or self.proc is not None:
                return
            adapter, agent_bin = agents_by_name[self.agent_name]
            model = str(model_popup.titleOfSelectedItem())
            sep = "\n" if self.log.textStorage().length() else ""
            self.appendLine_(sep + "› " + goal)  # blank line splits turns
            self.field.setStringValue_("")
            self.field.setEnabled_(False)
            popup.setEnabled_(False)
            model_popup.setEnabled_(False)
            stop.setEnabled_(True)
            prompt = (goal if self.session_id  # resumed session knows the loop
                      else build_prompt(handle, goal))
            if adapter.setup:
                adapter.setup()
            self.parse = adapter.make_parser()
            self.proc = subprocess.Popen(
                adapter.build_argv(agent_bin, prompt, model, self.session_id),
                cwd=str(session.SESSION_DIR),
                env={**env, **(adapter.env_extra or {})}, text=True,
                stdout=subprocess.PIPE, stderr=subprocess.PIPE)
            threading.Thread(target=self._pump, args=(self.proc,),
                             daemon=True).start()
            self.glow_timer = (NSTimer.
                scheduledTimerWithTimeInterval_target_selector_userInfo_repeats_(
                    1 / 30.0, self, "glowTick:", None, True))
            self.glowTick_(None)
            glow.orderFront_(None)

        def glowTick_(self, timer):
            glow_view.phase += 1
            if glow_view.phase % 5 == 1:  # re-track the window at ~6 Hz
                fresh = backend.find_window(handle.window_id)
                if fresh is None:  # window gone mid-run: drop the glow
                    glow.orderOut_(None)
                    return
                glow.setFrame_display_(NSMakeRect(
                    fresh.x - GLOW_PAD,
                    screen_h - (fresh.y + fresh.height) - GLOW_PAD,
                    fresh.width + 2 * GLOW_PAD,
                    fresh.height + 2 * GLOW_PAD), False)
            glow_view.setNeedsDisplay_(True)

        @objc.python_method
        def _stop_glow(self):
            if self.glow_timer is not None:
                self.glow_timer.invalidate()
                self.glow_timer = None
            glow.orderOut_(None)

        @objc.python_method
        def _pump(self, proc):
            sid = self.session_id
            for line in proc.stdout:
                try:
                    obj = json.loads(line)
                except ValueError:
                    continue  # malformed stream line: skip
                new_sid, text = self.parse(obj)
                sid = new_sid or sid
                if text:
                    self.performSelectorOnMainThread_withObject_waitUntilDone_(
                        "appendLine:", text, False)
            err = proc.stderr.read()
            proc.wait()
            self.session_id = sid
            if proc.returncode != 0 and err.strip():
                tail = "\n".join(err.strip().splitlines()[-3:])
                self.performSelectorOnMainThread_withObject_waitUntilDone_(
                    "appendLine:", "✗ " + tail, False)
            self.performSelectorOnMainThread_withObject_waitUntilDone_(
                "turnDone:", None, False)

        def appendLine_(self, text):
            self.chunks.append(text)
            storage = self.log.textStorage()
            err = text.startswith("✗ ")  # stderr tails: every line verbatim
            for line in text.split("\n"):
                if storage.length():
                    storage.appendAttributedString_(state["newline"])
                storage.appendAttributedString_(render_line(
                    line, err or line.startswith(PLAIN_PREFIXES)))
            self.log.scrollRangeToVisible_(NSMakeRange(storage.length(), 0))

        def textSize_(self, sender):
            set_fonts(float(sender.tag()))
            session.save_settings(text_size=state["size"])
            for item in gear.itemArray()[1:]:  # item 0 is the button face
                item.setState_(1 if item.tag() == state["size"] else 0)
            chunks, self.chunks = self.chunks, []
            self.log.textStorage().deleteCharactersInRange_(
                NSMakeRange(0, self.log.textStorage().length()))
            for c in chunks:
                self.appendLine_(c)

        def agentChanged_(self, sender):
            name = str(popup.titleOfSelectedItem())
            if name == self.agent_name:
                return
            self.agent_name = name
            model_popup.removeAllItems()
            model_popup.addItemsWithTitles_(AGENTS[name].models)
            if self.session_id is not None:
                self.session_id = None
                self.appendLine_(f"— switched to {name} (new session)")

        def stopRun_(self, sender):
            if self.proc is not None and self.proc.poll() is None:
                self.appendLine_("— stopped")
                self.proc.terminate()  # _pump sees EOF and fires turnDone:

        def turnDone_(self, _):
            self.proc = None
            self._stop_glow()
            self.field.setEnabled_(True)
            popup.setEnabled_(True)
            model_popup.setEnabled_(True)
            stop.setEnabled_(False)
            self.panel.makeFirstResponder_(self.field)

        def control_textView_doCommandBySelector_(self, control, tv, selector):
            if str(selector) == "cancelOperation:":  # Esc in the input field
                self.quit()
                return True
            return False

        def windowWillClose_(self, note):
            self.quit()

        @objc.python_method
        def quit(self):
            self._stop_glow()
            if self.proc is not None and self.proc.poll() is None:
                self.proc.terminate()
            NSApplication.sharedApplication().stop_(None)

    screen = NSScreen.mainScreen().frame()
    # NonactivatingPanel is load-bearing: launchd-spawned unbundled processes
    # are denied app activation (cooperative activation), and only this mask
    # lets the panel become key — i.e. receive typing — without it.
    panel = NSPanel.alloc().initWithContentRect_styleMask_backing_defer_(
        NSMakeRect(screen.origin.x + (screen.size.width - W) / 2.0, 80.0, W, H),
        NSWindowStyleMaskTitled | NSWindowStyleMaskClosable
        | NSWindowStyleMaskUtilityWindow | NSWindowStyleMaskNonactivatingPanel,
        NSBackingStoreBuffered, False)
    panel.setTitle_(f"{handle.owner} — {handle.title}")
    panel.setLevel_(NSFloatingWindowLevel)
    panel.setHidesOnDeactivate_(False)  # NSPanel default hides it on click-away

    content = panel.contentView()
    ch = content.frame().size.height
    # Bottom-up: full-width input at the bottom (it's the main control),
    # agent/model/gear/stop row above it, log fills the rest.
    POPUP_W, MODEL_W, GEAR_W, STOP_W = 90, 170, 44, 64
    BAR_Y = 42
    field = NSTextField.alloc().initWithFrame_(
        NSMakeRect(10, 10, W - 20, 24))
    field.setPlaceholderString_("What should I do in this window?  (Esc closes)")
    field.setBezelStyle_(NSTextFieldRoundedBezel)  # reads as an input, not a void
    field.setFont_(NSFont.systemFontOfSize_(13.0))
    field.setAutoresizingMask_(NSViewWidthSizable)
    scroll = NSScrollView.alloc().initWithFrame_(
        NSMakeRect(10, BAR_Y + 32, W - 20, ch - BAR_Y - 42))
    scroll.setHasVerticalScroller_(True)
    scroll.setAutoresizingMask_(NSViewWidthSizable | NSViewHeightSizable)
    log = NSTextView.alloc().initWithFrame_(
        NSMakeRect(0, 0, W - 20, ch - BAR_Y - 42))
    log.setEditable_(False)
    log.setBackgroundColor_(INK)
    log.setLinkTextAttributes_({
        NSForegroundColorAttributeName: AMBER,
        NSUnderlineStyleAttributeName: 1,
    })
    log.setAutoresizingMask_(NSViewWidthSizable)
    scroll.setDocumentView_(log)
    content.addSubview_(scroll)
    content.addSubview_(field)

    ctrl = _Controller.alloc().initWithPanel_log_field_name_(
        panel, log, field, default_name)
    field.setTarget_(ctrl)
    field.setAction_("submit:")
    field.setDelegate_(ctrl)
    panel.setDelegate_(ctrl)

    popup = NSPopUpButton.alloc().initWithFrame_pullsDown_(
        NSMakeRect(10, BAR_Y, POPUP_W, 26), False)
    popup.addItemsWithTitles_([a.name for a, _ in avail])
    if default_name:
        popup.selectItemWithTitle_(default_name)
    popup.setTarget_(ctrl)
    popup.setAction_("agentChanged:")
    content.addSubview_(popup)

    model_popup = NSPopUpButton.alloc().initWithFrame_pullsDown_(
        NSMakeRect(10 + POPUP_W + 6, BAR_Y, MODEL_W, 26), False)
    if default_name:
        model_popup.addItemsWithTitles_(agents_by_name[default_name][0].models)
    content.addSubview_(model_popup)

    stop = NSButton.alloc().initWithFrame_(
        NSMakeRect(W - 10 - STOP_W, BAR_Y, STOP_W, 26))
    stop.setTitle_("Stop")
    stop.setBezelStyle_(NSBezelStyleRounded)
    stop.setTarget_(ctrl)
    stop.setAction_("stopRun:")
    stop.setEnabled_(False)  # only live while an agent turn runs
    content.addSubview_(stop)

    gear = NSPopUpButton.alloc().initWithFrame_pullsDown_(
        NSMakeRect(10 + POPUP_W + 6 + MODEL_W + 6, BAR_Y, GEAR_W, 26), True)
    gear.addItemWithTitle_("⚙")  # pull-down: item 0 is the button face
    for label, size in TEXT_SIZES:
        gear.addItemWithTitle_(f"Text: {label}")
        item = gear.lastItem()
        item.setTag_(size)
        item.setTarget_(ctrl)
        item.setAction_("textSize:")
        item.setState_(1 if size == state["size"] else 0)
    content.addSubview_(gear)

    app = NSApplication.sharedApplication()
    # From the hotkey LaunchAgent the app is never active, so without this the
    # field gets no keyboard focus and typed text lands elsewhere.
    app.activateIgnoringOtherApps_(True)
    panel.makeKeyAndOrderFront_(None)
    panel.makeFirstResponder_(field)
    from planchette.banner import mini_logo
    ctrl.appendLine_(mini_logo())
    if forced_missing or not avail:
        hint_adapter = (AGENTS[agent] if forced_missing
                        else next(iter(AGENTS.values())))
        ctrl.appendLine_(hint_adapter.hint)
        field.setEnabled_(False)
        popup.setHidden_(True)
        model_popup.setHidden_(True)
        stop.setHidden_(True)
    app.run()  # blocks until _Controller.quit() calls stop_
    panel.orderOut_(None)
    return 0
