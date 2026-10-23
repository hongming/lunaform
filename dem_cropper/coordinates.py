"""Pure coordinate transforms for the zoomable DEM preview canvas."""

from __future__ import annotations

import math
from dataclasses import dataclass, replace

from .models import CropWindow


@dataclass(frozen=True)
class ImageSelection:
    left: float
    top: float
    right: float
    bottom: float

    @property
    def width(self) -> float:
        return self.right - self.left

    @property
    def height(self) -> float:
        return self.bottom - self.top


HANDLE_NAMES = ("nw", "n", "ne", "e", "se", "s", "sw", "w")


def selection_handles(selection: ImageSelection) -> dict[str, tuple[float, float]]:
    center_x = (selection.left + selection.right) / 2.0
    center_y = (selection.top + selection.bottom) / 2.0
    return {
        "nw": (selection.left, selection.top),
        "n": (center_x, selection.top),
        "ne": (selection.right, selection.top),
        "e": (selection.right, center_y),
        "se": (selection.right, selection.bottom),
        "s": (center_x, selection.bottom),
        "sw": (selection.left, selection.bottom),
        "w": (selection.left, center_y),
    }


def move_selection(
    selection: ImageSelection,
    dx: float,
    dy: float,
    image_width: int,
    image_height: int,
) -> ImageSelection:
    dx = min(max(dx, -selection.left), image_width - selection.right)
    dy = min(max(dy, -selection.top), image_height - selection.bottom)
    return ImageSelection(
        selection.left + dx,
        selection.top + dy,
        selection.right + dx,
        selection.bottom + dy,
    )


def resize_selection(
    selection: ImageSelection,
    handle: str,
    image_x: float,
    image_y: float,
    image_width: int,
    image_height: int,
    *,
    square: bool = False,
    minimum_size: float = 1.0,
) -> ImageSelection:
    if handle not in HANDLE_NAMES:
        raise ValueError(f"Unknown selection handle: {handle}")
    image_x = min(max(image_x, 0.0), float(image_width))
    image_y = min(max(image_y, 0.0), float(image_height))
    left, top, right, bottom = (
        selection.left,
        selection.top,
        selection.right,
        selection.bottom,
    )
    if "w" in handle:
        left = min(image_x, right - minimum_size)
    if "e" in handle:
        right = max(image_x, left + minimum_size)
    if "n" in handle:
        top = min(image_y, bottom - minimum_size)
    if "s" in handle:
        bottom = max(image_y, top + minimum_size)
    left = max(0.0, left)
    top = max(0.0, top)
    right = min(float(image_width), right)
    bottom = min(float(image_height), bottom)

    if square and len(handle) == 2:
        anchor_x = selection.right if "w" in handle else selection.left
        anchor_y = selection.bottom if "n" in handle else selection.top
        requested = max(abs(image_x - anchor_x), abs(image_y - anchor_y), minimum_size)
        available_x = anchor_x if "w" in handle else image_width - anchor_x
        available_y = anchor_y if "n" in handle else image_height - anchor_y
        side = min(requested, available_x, available_y)
        moving_x = anchor_x - side if "w" in handle else anchor_x + side
        moving_y = anchor_y - side if "n" in handle else anchor_y + side
        left, right = sorted((anchor_x, moving_x))
        top, bottom = sorted((anchor_y, moving_y))

    return ImageSelection(left, top, right, bottom)


@dataclass(frozen=True)
class Viewport:
    image_width: int
    image_height: int
    canvas_width: int
    canvas_height: int
    scale: float
    offset_x: float
    offset_y: float
    minimum_scale: float
    maximum_scale: float

    @classmethod
    def fitted(
        cls,
        image_width: int,
        image_height: int,
        canvas_width: int,
        canvas_height: int,
        *,
        maximum_zoom: float = 32.0,
    ) -> "Viewport":
        if min(image_width, image_height, canvas_width, canvas_height) <= 0:
            raise ValueError("Image and canvas dimensions must be positive")
        fit = min(canvas_width / image_width, canvas_height / image_height)
        width = image_width * fit
        height = image_height * fit
        return cls(
            image_width=image_width,
            image_height=image_height,
            canvas_width=canvas_width,
            canvas_height=canvas_height,
            scale=fit,
            offset_x=(canvas_width - width) / 2.0,
            offset_y=(canvas_height - height) / 2.0,
            minimum_scale=fit,
            maximum_scale=max(fit, fit * maximum_zoom),
        )

    def image_to_screen(self, x: float, y: float) -> tuple[float, float]:
        return self.offset_x + x * self.scale, self.offset_y + y * self.scale

    def screen_to_image(
        self, x: float, y: float, *, clamp: bool = False
    ) -> tuple[float, float]:
        image_x = (x - self.offset_x) / self.scale
        image_y = (y - self.offset_y) / self.scale
        if clamp:
            image_x = min(max(image_x, 0.0), float(self.image_width))
            image_y = min(max(image_y, 0.0), float(self.image_height))
        return image_x, image_y

    def zoom_at(self, screen_x: float, screen_y: float, factor: float) -> "Viewport":
        if factor <= 0:
            raise ValueError("Zoom factor must be positive")
        anchor_x, anchor_y = self.screen_to_image(screen_x, screen_y)
        new_scale = min(
            self.maximum_scale,
            max(self.minimum_scale, self.scale * factor),
        )
        updated = replace(
            self,
            scale=new_scale,
            offset_x=screen_x - anchor_x * new_scale,
            offset_y=screen_y - anchor_y * new_scale,
        )
        return updated.constrained()

    def pan(self, dx: float, dy: float) -> "Viewport":
        return replace(
            self,
            offset_x=self.offset_x + dx,
            offset_y=self.offset_y + dy,
        ).constrained()

    def constrained(self) -> "Viewport":
        display_width = self.image_width * self.scale
        display_height = self.image_height * self.scale
        if display_width <= self.canvas_width:
            offset_x = (self.canvas_width - display_width) / 2.0
        else:
            offset_x = min(0.0, max(self.canvas_width - display_width, self.offset_x))
        if display_height <= self.canvas_height:
            offset_y = (self.canvas_height - display_height) / 2.0
        else:
            offset_y = min(0.0, max(self.canvas_height - display_height, self.offset_y))
        return replace(self, offset_x=offset_x, offset_y=offset_y)


def selection_from_screen(
    viewport: Viewport,
    start_x: float,
    start_y: float,
    end_x: float,
    end_y: float,
    *,
    square: bool = False,
) -> ImageSelection | None:
    start = viewport.screen_to_image(start_x, start_y, clamp=True)
    end = viewport.screen_to_image(end_x, end_y, clamp=True)
    dx = end[0] - start[0]
    dy = end[1] - start[1]
    if square:
        side = min(abs(dx), abs(dy))
        dx = math.copysign(side, dx) if dx else 0.0
        dy = math.copysign(side, dy) if dy else 0.0
        end = (start[0] + dx, start[1] + dy)
    left, right = sorted((start[0], end[0]))
    top, bottom = sorted((start[1], end[1]))
    if right - left < 1e-9 or bottom - top < 1e-9:
        return None
    return ImageSelection(left, top, right, bottom)


def selection_to_source_window(
    selection: ImageSelection,
    preview_width: int,
    preview_height: int,
    source_width: int,
    source_height: int,
) -> CropWindow:
    if min(preview_width, preview_height, source_width, source_height) <= 0:
        raise ValueError("Preview and source dimensions must be positive")
    scale_x = source_width / preview_width
    scale_y = source_height / preview_height
    left = max(0, math.floor(selection.left * scale_x))
    top = max(0, math.floor(selection.top * scale_y))
    right = min(source_width, math.ceil(selection.right * scale_x))
    bottom = min(source_height, math.ceil(selection.bottom * scale_y))
    if right <= left or bottom <= top:
        raise ValueError("Selection maps to an empty source window")
    return CropWindow(left, top, right - left, bottom - top)


def constrain_real_square(
    selection: ImageSelection,
    image_width: int,
    image_height: int,
) -> ImageSelection:
    """Make a global equirectangular selection represent a true lunar square."""
    center_x = (selection.left + selection.right) / 2.0
    center_y = (selection.top + selection.bottom) / 2.0
    latitude = 90.0 - center_y / image_height * 180.0
    cosine = max(0.02, math.cos(math.radians(latitude)))
    desired_width = selection.height / cosine
    half_width = desired_width / 2.0
    if half_width > min(center_x, image_width - center_x):
        half_width = min(center_x, image_width - center_x)
        half_height = half_width * cosine
    else:
        half_height = selection.height / 2.0
    return ImageSelection(
        center_x - half_width,
        center_y - half_height,
        center_x + half_width,
        center_y + half_height,
    )
