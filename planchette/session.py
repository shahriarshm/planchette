import json
from pathlib import Path

from planchette.windows import WindowHandle

SESSION_DIR = Path.home() / ".planchette"

_HANDLE_FIELDS = ("window_id", "pid", "x", "y", "width", "height", "owner", "title")


def _session_file() -> Path:
    return SESSION_DIR / "session.json"


def default_shot() -> Path:
    return SESSION_DIR / "shot.png"


def save_session(handle: WindowHandle, img_w: int | None = None, img_h: int | None = None) -> None:
    SESSION_DIR.mkdir(parents=True, exist_ok=True)
    data = {f: getattr(handle, f) for f in _HANDLE_FIELDS}
    data["img_w"] = img_w
    data["img_h"] = img_h
    _session_file().write_text(json.dumps(data))


def load_session(require_capture: bool = True) -> tuple[WindowHandle, int | None, int | None]:
    path = _session_file()
    if not path.exists():
        raise RuntimeError("no window selected — run `planchette pick` first")
    data = json.loads(path.read_text())
    handle = WindowHandle(**{f: data[f] for f in _HANDLE_FIELDS})
    img_w, img_h = data.get("img_w"), data.get("img_h")
    if require_capture and (img_w is None or img_h is None):
        raise RuntimeError("no capture yet — run `planchette capture` first")
    return handle, img_w, img_h


def update_capture_dims(img_w: int, img_h: int) -> None:
    handle, _, _ = load_session(require_capture=False)
    save_session(handle, img_w, img_h)


def clear_session() -> None:
    _session_file().unlink(missing_ok=True)


def _settings_file() -> Path:
    return SESSION_DIR / "settings.json"


def load_settings() -> dict:
    try:
        return json.loads(_settings_file().read_text())
    except (OSError, ValueError):
        return {}


def save_settings(**kv) -> None:
    SESSION_DIR.mkdir(parents=True, exist_ok=True)
    _settings_file().write_text(json.dumps({**load_settings(), **kv}))
