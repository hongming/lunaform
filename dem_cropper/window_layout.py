"""Safe initial window placement that stays above the macOS Dock."""

from __future__ import annotations


def safe_window_geometry(
    screen_width: int,
    screen_height: int,
    *,
    desired_width: int = 1450,
    desired_height: int = 980,
) -> tuple[int, int, int, int]:
    """Return width, height, x, y with conservative menu/Dock clearances."""
    if screen_width <= 0 or screen_height <= 0:
        return desired_width, desired_height, 20, 32
    side_margin = 24
    top_margin = 32
    bottom_margin = 90
    width = max(900, min(desired_width, screen_width - side_margin * 2))
    height = max(650, min(desired_height, screen_height - top_margin - bottom_margin))
    # On exceptionally small displays, never force the bottom below the screen.
    height = min(height, max(400, screen_height - top_margin - bottom_margin))
    x = max(side_margin, (screen_width - width) // 2)
    y = top_margin
    return width, height, x, y
