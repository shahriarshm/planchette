import pytest

from planchette import session
from planchette.windows import WindowHandle


@pytest.fixture(autouse=True)
def _tmp_session_dir(tmp_path, monkeypatch):
    monkeypatch.setattr(session, "SESSION_DIR", tmp_path)


def _handle():
    return WindowHandle(
        window_id=42, pid=99, x=0.0, y=33.0,
        width=1512.0, height=949.0, owner="Telegram", title="Saved Messages",
    )


def test_load_without_session_raises():
    with pytest.raises(RuntimeError, match="no window selected"):
        session.load_session()


def test_save_then_load_round_trips():
    session.save_session(_handle(), img_w=800, img_h=500)
    handle, w, h = session.load_session()
    assert handle == _handle()
    assert (w, h) == (800, 500)


def test_load_requires_capture_when_dims_missing():
    session.save_session(_handle())  # no dims yet
    with pytest.raises(RuntimeError, match="no capture yet"):
        session.load_session()
    # but callers that don't need a capture can still load the handle
    handle, w, h = session.load_session(require_capture=False)
    assert handle == _handle() and w is None and h is None


def test_update_capture_dims_preserves_handle():
    session.save_session(_handle())
    session.update_capture_dims(640, 400)
    handle, w, h = session.load_session()
    assert handle == _handle() and (w, h) == (640, 400)


def test_clear_session_removes_it():
    session.save_session(_handle())
    session.clear_session()
    with pytest.raises(RuntimeError, match="no window selected"):
        session.load_session()
    session.clear_session()  # idempotent, no error


def test_settings_roundtrip_and_merge():
    assert session.load_settings() == {}  # missing file -> empty
    session.save_settings(text_size=17)
    session.save_settings(agent="claude")  # merges, doesn't clobber
    assert session.load_settings() == {"text_size": 17, "agent": "claude"}
