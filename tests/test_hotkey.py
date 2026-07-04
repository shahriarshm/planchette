import sys

import pytest

if sys.platform != "darwin":
    pytest.skip("hotkey is macOS-only", allow_module_level=True)

import plistlib

import Quartz

from planchette import hotkey


def test_parse_combo():
    keycode, mods = hotkey.parse_combo("ctrl+cmd+p")
    assert keycode == 35
    assert mods == Quartz.kCGEventFlagMaskControl | Quartz.kCGEventFlagMaskCommand


@pytest.mark.parametrize("bad", ["p", "hyper+p", "cmd+nosuchkey"])
def test_parse_combo_rejects(bad):
    with pytest.raises(ValueError):
        hotkey.parse_combo(bad)


def test_install_writes_launch_agent(tmp_path, monkeypatch):
    monkeypatch.setattr(hotkey, "PLIST", tmp_path / "agent.plist")
    monkeypatch.setattr(hotkey, "SESSION_DIR", tmp_path)
    calls = []
    monkeypatch.setattr(hotkey.subprocess, "run",
                        lambda cmd, **kw: calls.append(cmd))
    assert hotkey.install("ctrl+cmd+p") == 0
    plist = plistlib.loads(hotkey.PLIST.read_bytes())
    assert plist["ProgramArguments"][-3:] == ["hotkey", "--combo", "ctrl+cmd+p"]
    assert plist["RunAtLoad"] and plist["KeepAlive"]
    assert calls[-1][:2] == ["launchctl", "bootstrap"]
