import pytest

from planchette import session
from planchette.windows import WindowHandle


@pytest.fixture(autouse=True)
def _tmp_session_dir(tmp_path, monkeypatch):
    monkeypatch.setattr(session, "SESSION_DIR", tmp_path)


def _handle(x=0.0, y=0.0):
    return WindowHandle(window_id=1, pid=2, x=x, y=y, width=800.0,
                        height=600.0, owner="Notes", title="Doc")


def test_list_windows_lines(monkeypatch):
    from planchette import mcp_server
    monkeypatch.setattr(mcp_server.backend, "list_windows",
                        lambda: [_handle(), WindowHandle(window_id=9, pid=3,
                                 x=0, y=0, width=1.0, height=1.0,
                                 owner="Telegram", title="Chats")])
    assert mcp_server.list_windows() == "Notes — Doc\nTelegram — Chats"


def test_status_none_without_session():
    from planchette import mcp_server
    assert mcp_server.status() == "none"


def test_status_shows_session():
    from planchette import mcp_server
    session.save_session(_handle(), img_w=400, img_h=300)
    out = mcp_server.status()
    assert "Notes — Doc" in out and "400x300" in out


def _fake_png(tmp_path):
    from PIL import Image as PILImage
    p = tmp_path / "shot.png"
    PILImage.new("RGB", (4, 3), "red").save(p)
    return str(p)


def test_capture_returns_text_and_image(monkeypatch, tmp_path):
    from mcp.server.fastmcp import Image
    from planchette import cli, mcp_server
    p = _fake_png(tmp_path)
    monkeypatch.setattr(cli, "do_capture", lambda crop=None, out=None: (p, 4, 3))
    text, image = mcp_server.capture()
    assert text == f"{p}  4x3"
    assert isinstance(image, Image)


@pytest.mark.anyio
async def test_capture_over_mcp_wire(monkeypatch, tmp_path):
    from mcp.shared.memory import (
        create_connected_server_and_client_session as connect)
    from planchette import cli, mcp_server
    p = _fake_png(tmp_path)
    monkeypatch.setattr(cli, "do_capture", lambda crop=None, out=None: (p, 4, 3))
    async with connect(mcp_server.mcp._mcp_server) as client:
        result = await client.call_tool("capture", {})
        assert [c.type for c in result.content] == ["text", "image"]
        assert result.content[0].text == f"{p}  4x3"
        assert result.content[1].mimeType == "image/png"


@pytest.mark.anyio
async def test_error_string_passes_through():
    from mcp.shared.memory import (
        create_connected_server_and_client_session as connect)
    from planchette import mcp_server
    async with connect(mcp_server.mcp._mcp_server) as client:
        result = await client.call_tool("status", {})   # no session -> "none"
        assert result.content[0].text == "none"
        result = await client.call_tool("capture", {})  # no session -> RuntimeError
        assert result.isError
        assert "no window selected" in result.content[0].text


def _live_session(monkeypatch):
    from planchette import cli
    session.save_session(_handle(x=100.0, y=50.0), img_w=400, img_h=300)
    monkeypatch.setattr(cli.backend, "find_window",
                        lambda wid: _handle(x=100.0, y=50.0))


def test_click_maps_image_to_screen(monkeypatch):
    from planchette import cli, mcp_server
    _live_session(monkeypatch)
    clicks = []
    monkeypatch.setattr(cli.backend, "click",
                        lambda x, y, count=1, pid=0, button="left":
                        clicks.append((x, y, count, button)))
    assert mcp_server.click(200, 150) == "clicked"
    assert clicks == [(500.0, 350.0, 1, "left")]  # same mapping test_cli pins


def test_click_double_right(monkeypatch):
    from planchette import cli, mcp_server
    _live_session(monkeypatch)
    clicks = []
    monkeypatch.setattr(cli.backend, "click",
                        lambda x, y, count=1, pid=0, button="left":
                        clicks.append((count, button)))
    mcp_server.click(1, 1, double=True, right=True)
    assert clicks == [(2, "right")]


def test_press_key_repeats(monkeypatch):
    from planchette import cli, mcp_server
    _live_session(monkeypatch)
    presses = []
    monkeypatch.setattr(cli.backend, "key", lambda combo, pid=0: presses.append(combo))
    assert mcp_server.press_key("down", repeat=3) == "pressed down x3"
    assert presses == ["down"] * 3


def test_pick_window_by_name(monkeypatch):
    from planchette import mcp_server
    raised = []
    monkeypatch.setattr(mcp_server.backend, "list_windows", lambda: [_handle()])
    monkeypatch.setattr(mcp_server.backend, "raise_window", lambda h: raised.append(h))
    out = mcp_server.pick_window(name="notes")
    assert out == "Selected: Notes — Doc" and len(raised) == 1
    handle, _, _ = session.load_session(require_capture=False)
    assert handle.owner == "Notes"


def test_pick_window_no_match(monkeypatch):
    from planchette import mcp_server
    monkeypatch.setattr(mcp_server.backend, "list_windows", lambda: [_handle()])
    with pytest.raises(RuntimeError, match="no window matching"):
        mcp_server.pick_window(name="nope")


def test_scroll_and_type_and_raise(monkeypatch):
    from planchette import cli, mcp_server
    _live_session(monkeypatch)
    calls = []
    monkeypatch.setattr(cli.backend, "scroll",
                        lambda x, y, d, n, pid=0: calls.append(("scroll", d, n)))
    monkeypatch.setattr(cli.backend, "type_text",
                        lambda t, pid=0: calls.append(("type", t)))
    monkeypatch.setattr(cli.backend, "raise_window",
                        lambda h: calls.append(("raise",)))
    mcp_server.scroll(10, 10, "down", lines=5)
    mcp_server.type_text("hi")
    mcp_server.raise_window()
    assert [c[0] for c in calls] == ["scroll", "type", "raise"]
    assert calls[0][1:] == ("down", 5) and calls[1][1] == "hi"
