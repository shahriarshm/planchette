import inspect
import sys

import pytest

pytestmark = pytest.mark.skipif(
    sys.platform == "darwin", reason="portable backend deps are non-darwin only"
)


def test_provides_full_backend_interface():
    from planchette import _backend_portable as b
    for fn in ("list_windows", "find_window", "capture", "raise_window",
               "move", "click", "drag", "type_text", "key", "scroll"):
        assert callable(getattr(b, fn))
    for fn in ("move", "click", "drag", "type_text", "key", "scroll"):  # parity with macOS pid arg
        assert "pid" in inspect.signature(getattr(b, fn)).parameters


def test_keymap_covers_documented_keys():
    from planchette import _backend_portable as b
    for k in ("return", "enter", "tab", "escape", "space", "backspace",
              "cmd", "ctrl", "alt", "shift", "left", "right", "up", "down"):
        assert k in b._KEYS
