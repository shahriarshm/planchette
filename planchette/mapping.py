from planchette.windows import WindowHandle


def image_point_to_screen(
    handle: WindowHandle, cx: float, cy: float, img_w: int, img_h: int
) -> tuple[float, float]:
    """Map a point in the sent image's pixel space to an absolute screen point.

    Derives the scale from image size vs the window's point size, so it is
    correct whether or not the image was downscaled (Retina or otherwise).
    """
    sx = handle.x + cx * (handle.width / img_w)
    sy = handle.y + cy * (handle.height / img_h)
    return (sx, sy)


def clamp_to_window(handle: WindowHandle, sx: float, sy: float) -> tuple[float, float]:
    cx = min(max(sx, handle.x), handle.x + handle.width)
    cy = min(max(sy, handle.y), handle.y + handle.height)
    return (cx, cy)
