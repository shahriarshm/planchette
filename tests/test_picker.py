import pytest

pytest.importorskip("AppKit")  # picker imports AppKit at module level (macOS only)

from planchette.picker import flicker, wisp_pos


def test_flicker_stays_in_brightness_range():
    vals = [flicker(p) for p in range(2000)]
    assert all(0.5 <= v <= 1.0 for v in vals)
    assert max(vals) - min(vals) > 0.3  # actually flickers


def test_flicker_is_uneven_not_a_plain_sine():
    # Candle flicker: local maxima are NOT evenly spaced like a single sine's.
    vals = [flicker(p * 0.5) for p in range(4000)]
    peaks = [i for i in range(1, len(vals) - 1)
             if vals[i - 1] < vals[i] > vals[i + 1]]
    gaps = {b - a for a, b in zip(peaks, peaks[1:])}
    assert len(gaps) > 1


def test_wisp_position_is_monotonic():
    vals = [wisp_pos(p) for p in range(2000)]
    assert all(b > a for a, b in zip(vals, vals[1:]))
