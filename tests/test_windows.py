from planchette.windows import WindowHandle, window_at_point, handle_from_cg, match_windows


def _win(num, x, y, w, h, layer=0, owner="App", title="t", pid=1):
    return {
        "kCGWindowNumber": num,
        "kCGWindowOwnerPID": pid,
        "kCGWindowOwnerName": owner,
        "kCGWindowName": title,
        "kCGWindowLayer": layer,
        "kCGWindowBounds": {"X": x, "Y": y, "Width": w, "Height": h},
    }


def test_returns_window_containing_point():
    wins = [_win(1, 0, 0, 100, 100)]
    assert window_at_point(wins, 50, 50)["kCGWindowNumber"] == 1


def test_returns_none_when_point_outside_all():
    wins = [_win(1, 0, 0, 100, 100)]
    assert window_at_point(wins, 500, 500) is None


def test_topmost_wins_when_overlapping():
    # List is front-to-back; the first match is topmost.
    wins = [_win(2, 0, 0, 200, 200), _win(1, 0, 0, 200, 200)]
    assert window_at_point(wins, 10, 10)["kCGWindowNumber"] == 2


def test_skips_non_normal_layers():
    # Menu bar / dock / our overlay live at non-zero layers and must be skipped.
    wins = [_win(9, 0, 0, 200, 200, layer=25), _win(1, 0, 0, 200, 200, layer=0)]
    assert window_at_point(wins, 10, 10)["kCGWindowNumber"] == 1


def test_excludes_owner():
    wins = [_win(9, 0, 0, 200, 200, owner="planchette"), _win(1, 0, 0, 200, 200)]
    assert window_at_point(wins, 10, 10, exclude_owner="planchette")["kCGWindowNumber"] == 1


def _wh(owner, title, wid=1):
    return WindowHandle(wid, 1, 0, 0, 100, 100, owner, title)


def test_match_windows_matches_owner_or_title_case_insensitive():
    wins = [_wh("Telegram", "Saved Messages"), _wh("Safari", "telegram web")]
    assert match_windows(wins, "TELEGRAM") == wins  # both, order preserved
    assert match_windows(wins, "saved") == [wins[0]]
    assert match_windows(wins, "nope") == []


def test_handle_from_cg_maps_fields():
    h = handle_from_cg(_win(7, 5, 6, 30, 40, owner="Safari", title="Home", pid=99))
    assert (h.window_id, h.pid, h.x, h.y, h.width, h.height, h.owner, h.title) == (
        7, 99, 5, 6, 30, 40, "Safari", "Home",
    )
