from planchette.windows import WindowHandle
from planchette.mapping import image_point_to_screen, clamp_to_window


def _h():
    # Window at screen origin (100, 200), 400x300 points.
    return WindowHandle(1, 1, 100, 200, 400, 300, "App", "t")


def test_center_of_retina_image_maps_to_window_center():
    # 2x image (800x600). Click at image center (400, 300) -> window center.
    sx, sy = image_point_to_screen(_h(), 400, 300, 800, 600)
    assert (sx, sy) == (300, 350)  # (100+200, 200+150)


def test_origin_maps_to_window_origin():
    assert image_point_to_screen(_h(), 0, 0, 800, 600) == (100, 200)


def test_no_scaling_when_image_equals_points():
    # 1x image (400x300): coordinates pass through plus origin.
    assert image_point_to_screen(_h(), 40, 30, 400, 300) == (140, 230)


def test_clamp_keeps_point_inside_window():
    assert clamp_to_window(_h(), 50, 50) == (100, 200)        # below-left -> origin
    assert clamp_to_window(_h(), 9999, 9999) == (500, 500)    # far -> bottom-right corner
    assert clamp_to_window(_h(), 250, 350) == (250, 350)      # inside -> unchanged
