import sys

import pytest

from planchette import cli, session
from planchette.windows import WindowHandle


@pytest.fixture(autouse=True)
def _tmp_session_dir(tmp_path, monkeypatch):
    monkeypatch.setattr(session, "SESSION_DIR", tmp_path)
    # Keep the focus dance out of unit tests: no real window to front.
    monkeypatch.setattr(cli.backend, "frontmost_pid", lambda: 0)
    monkeypatch.setattr(cli.backend, "raise_window", lambda h: None)
    monkeypatch.setattr(cli.backend, "activate_pid", lambda pid: None)


def _handle(x=0.0, y=0.0):
    return WindowHandle(window_id=1, pid=2, x=x, y=y, width=800.0,
                        height=600.0, owner="Notes", title="Doc")


def test_click_uses_refreshed_bounds(monkeypatch):
    # Window picked at (0,0) but has since moved to (100,50): clicks must follow it.
    session.save_session(_handle(x=0.0, y=0.0), img_w=400, img_h=300)
    monkeypatch.setattr(cli.backend, "find_window", lambda wid: _handle(x=100.0, y=50.0))
    clicks = []
    monkeypatch.setattr(cli.backend, "click",
                        lambda x, y, count=1, pid=0, button="left": clicks.append((x, y, count, pid)))
    assert cli.main(["click", "200", "150"]) == 0
    assert clicks == [(500.0, 350.0, 1, 2)]  # 100 + 200*(800/400), 50 + 150*(600/300)


def test_right_click_passes_button(monkeypatch):
    session.save_session(_handle(), img_w=400, img_h=300)
    monkeypatch.setattr(cli.backend, "find_window", lambda wid: _handle())
    clicks = []
    monkeypatch.setattr(cli.backend, "click",
                        lambda x, y, count=1, pid=0, button="left": clicks.append(button))
    assert cli.main(["click", "10", "10", "--right"]) == 0
    assert clicks == ["right"]


def test_drag_maps_both_endpoints(monkeypatch):
    session.save_session(_handle(x=100.0, y=50.0), img_w=400, img_h=300)
    monkeypatch.setattr(cli.backend, "find_window", lambda wid: _handle(x=100.0, y=50.0))
    drags = []
    monkeypatch.setattr(cli.backend, "drag",
                        lambda x1, y1, x2, y2, pid=0: drags.append((x1, y1, x2, y2, pid)))
    assert cli.main(["drag", "0", "0", "200", "150"]) == 0
    assert drags == [(100.0, 50.0, 500.0, 350.0, 2)]


def test_key_repeat_presses_n_times(monkeypatch):
    session.save_session(_handle(), img_w=400, img_h=300)
    monkeypatch.setattr(cli.backend, "find_window", lambda wid: _handle())
    presses = []
    monkeypatch.setattr(cli.backend, "key", lambda combo, pid=0: presses.append(combo))
    assert cli.main(["key", "down", "--repeat", "3"]) == 0
    assert presses == ["down"] * 3


def test_capture_crop_zooms_native_without_touching_dims(monkeypatch, tmp_path):
    from PIL import Image
    session.save_session(_handle(), img_w=400, img_h=300)
    monkeypatch.setattr(cli.backend, "find_window", lambda wid: _handle())
    native = Image.new("RGB", (800, 600))  # 2x the last capture's pixel space
    monkeypatch.setattr(cli.backend, "capture", lambda h: (native, 800, 600))
    out = tmp_path / "crop.png"
    assert cli.main(["capture", "--crop", "100", "75", "200", "150",
                     "--out", str(out)]) == 0
    with Image.open(out) as img:
        assert img.size == (400, 300)  # 200x150 capture-space px -> 400x300 native
    _, img_w, img_h = session.load_session(require_capture=False)
    assert (img_w, img_h) == (400, 300)  # click space untouched


def test_capture_crop_outside_image_errors(monkeypatch, capsys):
    from PIL import Image
    session.save_session(_handle(), img_w=400, img_h=300)
    monkeypatch.setattr(cli.backend, "find_window", lambda wid: _handle())
    monkeypatch.setattr(cli.backend, "capture",
                        lambda h: (Image.new("RGB", (800, 600)), 800, 600))
    assert cli.main(["capture", "--crop", "500", "0", "50", "50"]) == 1
    assert "outside the capture" in capsys.readouterr().err


def test_type_targets_session_pid(monkeypatch):
    # Keystrokes must go to the selected window's process, not whatever is focused.
    session.save_session(_handle(), img_w=400, img_h=300)
    monkeypatch.setattr(cli.backend, "find_window", lambda wid: _handle())
    typed = []
    monkeypatch.setattr(cli.backend, "type_text",
                        lambda text, pid=0: typed.append((text, pid)))
    assert cli.main(["type", "hi"]) == 0
    assert typed == [("hi", 2)]


def test_command_errors_when_window_gone(monkeypatch, capsys):
    session.save_session(_handle(), img_w=400, img_h=300)
    monkeypatch.setattr(cli.backend, "find_window", lambda wid: None)
    assert cli.main(["click", "1", "1"]) == 1
    assert "window is gone" in capsys.readouterr().err


def test_pick_list_prints_windows(monkeypatch, capsys):
    monkeypatch.setattr(cli.backend, "list_windows", lambda: [_handle()])
    assert cli.main(["pick", "--list"]) == 0
    assert "Notes — Doc" in capsys.readouterr().out


def test_pick_name_selects_frontmost_match(monkeypatch, capsys):
    monkeypatch.setattr(cli.backend, "list_windows", lambda: [_handle()])
    raised = []
    monkeypatch.setattr(cli.backend, "raise_window", raised.append)
    assert cli.main(["pick", "--name", "notes"]) == 0
    assert "Selected: Notes — Doc" in capsys.readouterr().out
    assert len(raised) == 1
    handle, _, _ = session.load_session(require_capture=False)
    assert handle.owner == "Notes"


def test_pick_name_no_match_errors(monkeypatch, capsys):
    monkeypatch.setattr(cli.backend, "list_windows", lambda: [])
    assert cli.main(["pick", "--name", "nope"]) == 1
    assert "no window matching" in capsys.readouterr().err


def test_status_with_no_session_prints_none(capsys):
    assert cli.main(["status"]) == 0
    assert capsys.readouterr().out.strip() == "none"


def test_click_without_session_errors(capsys):
    # load_session raises before any backend call — the mouse never moves
    assert cli.main(["click", "10", "20"]) == 1
    assert "no window selected" in capsys.readouterr().err


def test_type_without_session_errors(capsys):
    assert cli.main(["type", "hello"]) == 1
    assert "no window selected" in capsys.readouterr().err


def test_status_reports_selected_window(capsys):
    session.save_session(
        WindowHandle(window_id=1, pid=2, x=0.0, y=0.0, width=800.0,
                     height=600.0, owner="Notes", title="Doc"),
        img_w=400, img_h=300,
    )
    assert cli.main(["status"]) == 0
    out = capsys.readouterr().out
    assert "Notes" in out and "400x300" in out


def test_agent_picks_saves_and_runs_panel(monkeypatch):
    if sys.platform != "darwin":
        pytest.skip("agent panel is macOS-only")
    import planchette.agent_panel as agent_panel
    import planchette.picker as picker
    monkeypatch.setattr(picker, "pick_window", lambda: _handle())
    ran, raised = [], []
    monkeypatch.setattr(agent_panel, "run_panel",
                        lambda h, agent=None: (ran.append((h, agent)), 0)[1])
    monkeypatch.setattr(cli.backend, "raise_window", raised.append)
    assert cli.main(["agent"]) == 0
    assert len(ran) == 1 and len(raised) == 1
    assert ran[0][1] is None  # no --agent: panel resolves the default
    handle, _, _ = session.load_session(require_capture=False)
    assert handle.owner == "Notes"


def test_agent_cancelled_pick_errors(monkeypatch, capsys):
    if sys.platform != "darwin":
        pytest.skip("agent panel is macOS-only")
    import planchette.picker as picker
    monkeypatch.setattr(picker, "pick_window", lambda: None)
    assert cli.main(["agent"]) == 1
    assert "No window selected" in capsys.readouterr().err


def test_scroll_parses_optional_amount():
    args = cli.build_parser().parse_args(["scroll", "1", "2", "down", "5"])
    assert (args.x, args.y, args.direction, args.amount) == (1.0, 2.0, "down", 5)
    args = cli.build_parser().parse_args(["scroll", "1", "2", "up"])
    assert args.amount == 3


def test_do_capture_returns_path_and_dims(monkeypatch, tmp_path):
    from PIL import Image
    session.save_session(_handle())
    monkeypatch.setattr(cli.backend, "find_window", lambda wid: _handle())
    monkeypatch.setattr(cli.backend, "capture",
                        lambda h: (Image.new("RGB", (400, 300)), 400, 300))
    out, w, h = cli.do_capture(out=str(tmp_path / "s.png"))
    assert (w, h) == (400, 300) and out.endswith("s.png")
    _, img_w, img_h = session.load_session(require_capture=False)
    assert (img_w, img_h) == (400, 300)
