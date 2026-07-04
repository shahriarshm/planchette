import sys

if sys.platform == "darwin":
    from planchette import _backend_macos as _impl
else:
    from planchette import _backend_portable as _impl

list_windows = _impl.list_windows
find_window = _impl.find_window
capture = _impl.capture
raise_window = _impl.raise_window
frontmost_pid = _impl.frontmost_pid
activate_pid = _impl.activate_pid
move = _impl.move
click = _impl.click
drag = _impl.drag
type_text = _impl.type_text
key = _impl.key
scroll = _impl.scroll
