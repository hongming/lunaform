"""Tk Canvas widget for efficient zoom, pan and DEM rectangle selection."""

from __future__ import annotations

import tkinter as tk
from tkinter import font as tkfont
import queue
import threading
from collections import OrderedDict
from dataclasses import replace

from .lunar_labels import (
    CLASS_COLORS,
    DEFAULT_CLASSES,
    DEFAULT_DENSITY,
    FEATURE_CLASSES,
    class_label,
    estimate_text_width,
    feature_class,
    feature_full_name,
    format_coordinates,
    layout_labels,
    load_catalogue,
    normalise_density,
    project_features,
    project_outlines,
)
from .terrain_basemap import detail_request, read_detail
from collections.abc import Callable
from pathlib import Path
import math

from PIL import Image, ImageTk

from .coordinates import (
    ImageSelection,
    Viewport,
    move_selection,
    resize_selection,
    selection_from_screen,
    selection_handles,
    constrain_real_square,
)

SelectionCallback = Callable[[ImageSelection | None], None]


class DemCanvas(tk.Canvas):
    def __init__(
        self,
        master: tk.Misc,
        *,
        selection_changed: SelectionCallback | None = None,
        background: str = "#17181A",
        **kwargs: object,
    ) -> None:
        super().__init__(master, background=background, highlightthickness=0, **kwargs)
        self.selection_changed = selection_changed
        self.source_image: Image.Image | None = None
        self.viewport: Viewport | None = None
        self.selection: ImageSelection | None = None
        self.force_square = False
        self.real_square = False
        self.selection_aspect = 1.0
        self.selection_shape = "square"
        self.selection_point_mapper = None
        self.selection_point_unmapper = None
        self.selection_angle_changed = None
        self._rotate_point = None
        self.interaction_enabled = True
        self._photo: ImageTk.PhotoImage | None = None
        self._image_item: int | None = None
        self._selection_item: int | None = None
        self._handle_items: list[int] = []
        self._drag_origin: tuple[float, float] | None = None
        self._pan_origin: tuple[float, float] | None = None
        self._edit_mode: str | None = None
        self._edit_origin_selection: ImageSelection | None = None
        self._edit_origin_image: tuple[float, float] | None = None
        self._space_down = False
        self.pan_mode = False
        self._configured_once = False
        self._basemap = None
        self._style = "terrain"
        self._detail = None
        self._detail_photo = None
        self._detail_cache = OrderedDict()
        self._detail_queue = queue.Queue()
        self._detail_busy = False
        self._detail_pending = None
        self._detail_timer = None
        self._detail_poll = None
        self._detail_generation = 0
        self.detail_status_changed = None
        # Lunar landform labels (Tsukikage catalogue and calibrated centres).
        self.labels_enabled = True
        self.label_language = "zh"
        self.label_density = DEFAULT_DENSITY
        self.label_classes: set[str] = set(DEFAULT_CLASSES)
        self.label_satellites = True
        self.label_satellite_short = False
        self._lunar_projection = []
        self._lunar_projection_key = None
        self._outline_projection = {}
        self._outline_projection_key = None
        self._lunar_fonts = None
        self._feature_placements = []
        self.search_target = None
        self._tooltip_feature = None
        self._tooltip_anchor = None
        self.bind("<Destroy>", self._dispose_detail, add="+")
        self.bind("<Leave>", self._on_pointer_leave)

        self.bind("<Configure>", self._on_configure)
        self.bind("<ButtonPress-1>", self._on_left_press)
        self.bind("<B1-Motion>", self._on_left_motion)
        self.bind("<ButtonRelease-1>", self._on_left_release)
        self.bind("<ButtonPress-2>", self._on_middle_press)
        self.bind("<B2-Motion>", self._on_middle_motion)
        self.bind("<ButtonRelease-2>", self._on_pan_release)
        self.bind("<MouseWheel>", self._on_mousewheel)
        self.bind("<Motion>", self._on_pointer_motion)
        self.bind("<Button-4>", lambda event: self._zoom_event(event, 1.12))
        self.bind("<Button-5>", lambda event: self._zoom_event(event, 1 / 1.12))
        self.bind("<KeyPress-space>", self._on_space_press)
        self.bind("<KeyRelease-space>", self._on_space_release)
        self.bind("<FocusOut>", self._on_focus_out)
        self.bind("<Escape>", self._cancel_drag)

    def _dispose_detail(self, event=None):
        if event is not None and event.widget is not self:
            return
        for timer in (self._detail_timer, self._detail_poll):
            if timer is not None:
                self.after_cancel(timer)
        self._detail_timer = self._detail_poll = None
        self._detail_generation += 1
        self._detail_pending = None

    def clear_basemap(self):
        self._detail_generation += 1
        self._basemap = None
        self._detail = None
        self._detail_pending = None
        self._detail_cache.clear()
        self._lunar_projection = []
        self._lunar_projection_key = None
        self._outline_projection = {}
        self._outline_projection_key = None
        self._feature_placements = []
        self.delete("dem-detail")
        for tag in ("feature-label", "feature-outline", "feature-marker", "feature-tooltip"):
            self.delete(tag)
        self._tooltip_feature = None
        self._tooltip_anchor = None

    def set_image(self, path: str | Path) -> None:
        self.clear_basemap()
        with Image.open(path) as image:
            self.source_image = image.convert("L")
        self.selection = None
        self.fit_to_window()

    def set_basemap(self, preview, style="terrain"):
        self.set_image(preview.terrain_path if style == "terrain" and preview.terrain_path else preview.image_path)
        self._basemap = preview
        self._style = style
        self._lunar_projection = []
        self._lunar_projection_key = None
        self._outline_projection = {}
        self._outline_projection_key = None
        self.fit_to_window()

    def set_labels_enabled(self, enabled: bool) -> None:
        enabled = bool(enabled)
        if self.labels_enabled == enabled:
            return
        self.labels_enabled = enabled
        self._render(request_detail=False)

    def set_label_language(self, language: str) -> None:
        if language == self.label_language:
            return
        self.label_language = language
        self._render(request_detail=False)

    def set_label_density(self, density: str) -> None:
        density = normalise_density(density)
        if density == self.label_density:
            return
        self.label_density = density
        self._render(request_detail=False)

    def set_label_classes(self, classes) -> None:
        wanted = {str(item) for item in classes if str(item) in FEATURE_CLASSES}
        if wanted == self.label_classes:
            return
        self.label_classes = wanted
        self._render(request_detail=False)

    def set_label_satellites(self, enabled: bool) -> None:
        enabled = bool(enabled)
        if enabled == self.label_satellites:
            return
        self.label_satellites = enabled
        self._render(request_detail=False)

    def set_label_satellite_short(self, short: bool) -> None:
        short = bool(short)
        if short == self.label_satellite_short:
            return
        self.label_satellite_short = short
        self._render(request_detail=False)

    def set_search_target(self, feature) -> None:
        if (feature is None and self.search_target is None) or (
            feature is not None and self.search_target is not None
            and feature.feature_id == self.search_target.feature_id
            and feature.name_en == self.search_target.name_en
        ):
            return
        self.search_target = feature
        self._clear_tooltip()
        self._render(request_detail=False)

    def focus_feature(self, feature) -> bool:
        """Centre the viewport on *feature*, zooming enough to see it.

        Returns False when the feature's anchor lies outside the current DEM
        preview.  Never touches the user's selection.
        """
        if (
            self._basemap is None
            or self.source_image is None
            or self.viewport is None
        ):
            return False
        width, height = self._source_size()
        try:
            projected = project_features(
                [feature], self._basemap.dem, width, height)
        except Exception:
            return False
        if not projected:
            return False
        item = projected[0]
        view = self.viewport
        diameter = 2.0 * max(item.rx, item.ry)
        wanted_scale = 24.0 / max(diameter, 1e-6)
        new_scale = min(
            max(view.scale, wanted_scale, view.minimum_scale),
            view.maximum_scale,
        )
        offset_x = view.canvas_width / 2.0 - item.x * new_scale
        offset_y = view.canvas_height / 2.0 - item.y * new_scale
        self.viewport = Viewport(
            image_width=view.image_width,
            image_height=view.image_height,
            canvas_width=view.canvas_width,
            canvas_height=view.canvas_height,
            scale=new_scale,
            offset_x=offset_x,
            offset_y=offset_y,
            minimum_scale=view.minimum_scale,
            maximum_scale=view.maximum_scale,
        ).constrained()
        self._render()
        return True

    def _source_size(self):
        if self.source_image is None:
            return None
        return self.source_image.width, self.source_image.height

    def set_basemap_style(self, style):
        if self._basemap is None or style == self._style:
            return
        preview = self._basemap
        self._style = style
        self._detail_generation += 1
        self._detail = None
        self._detail_pending = None
        self.delete("dem-detail")
        with Image.open(preview.terrain_path if style == "terrain" and preview.terrain_path else preview.image_path) as image:
            self.source_image = image.convert("L")
        self._render()

    def _maximum_detail_scale(self):
        if self._basemap is None:
            return 0
        return max(self._basemap.dem.width/self._basemap.width,
                   self._basemap.dem.height/self._basemap.height) * 2

    def _schedule_detail(self):
        if self._detail_timer is not None:
            self.after_cancel(self._detail_timer)
        # Invalidate an in-flight view immediately, before the debounce expires.
        self._detail_generation += 1
        self._detail_pending = None
        self._detail_timer = self.after(180, self._request_detail)

    def _request_detail(self):
        self._detail_timer = None
        if self._basemap is None or self.viewport is None:
            return
        view = self.viewport
        bounds = (*view.screen_to_image(0, 0),
                  *view.screen_to_image(view.canvas_width, view.canvas_height))
        request = detail_request(self._basemap, bounds, (view.canvas_width, view.canvas_height))
        if request is None:
            self._detail = None
            self._render(request_detail=False)
            if self.detail_status_changed:
                self.detail_status_changed("overview")
            return
        key = (self._style, request)
        if key in self._detail_cache:
            self._detail = self._detail_cache[key]
            self._detail_cache.move_to_end(key)
            self._render(request_detail=False)
            if self.detail_status_changed:
                self.detail_status_changed("ready")
            return
        self._detail_pending = (self._detail_generation, self._basemap, self._style, request)
        if self.detail_status_changed:
            self.detail_status_changed("loading")
        self._start_detail()

    def _start_detail(self):
        if self._detail_busy or self._detail_pending is None:
            return
        token, preview, style, request = self._detail_pending
        self._detail_pending = None
        self._detail_busy = True
        results = self._detail_queue
        def work():
            try:
                result = read_detail(preview, request, style)
                results.put((token, (style, request), result, None))
            except Exception as error:
                results.put((token, (style, request), None, error))
        threading.Thread(target=work, daemon=True, name="terrain-detail").start()
        self._detail_poll = self.after(60, self._poll_detail)

    def _poll_detail(self):
        self._detail_poll = None
        try:
            token, key, result, error = self._detail_queue.get_nowait()
        except queue.Empty:
            self._detail_poll = self.after(60, self._poll_detail)
            return
        self._detail_busy = False
        if token == self._detail_generation:
            if error is None:
                self._detail = result
                self._detail_cache[key] = result
                while len(self._detail_cache) > 4:
                    self._detail_cache.popitem(last=False)
                self._render(request_detail=False)
            if self.detail_status_changed:
                self.detail_status_changed("error" if error else "ready")
        self._start_detail()

    def _draw_detail(self):
        self.delete("dem-detail")
        if self._detail is None or self.viewport is None:
            return
        image, (left, top, right, bottom) = self._detail
        view = self.viewport
        x0, y0 = view.image_to_screen(left, top)
        x1, y1 = view.image_to_screen(right, bottom)
        x, y = max(0, round(x0)), max(0, round(y0))
        end_x, end_y = min(view.canvas_width, round(x1)), min(view.canvas_height, round(y1))
        if end_x <= x or end_y <= y:
            return
        ax, ay = image.width/(x1-x0), image.height/(y1-y0)
        rendered = image.transform((end_x-x, end_y-y), Image.Transform.AFFINE,
            (ax, 0, (x-x0)*ax, 0, ay, (y-y0)*ay), resample=Image.Resampling.BILINEAR)
        self._detail_photo = ImageTk.PhotoImage(rendered)
        self.create_image(x, y, anchor="nw", image=self._detail_photo, tags=("dem-detail",))

    def fit_to_window(self) -> None:
        if self.source_image is None:
            return
        width = max(1, self.winfo_width())
        height = max(1, self.winfo_height())
        self.viewport = Viewport.fitted(
            self.source_image.width,
            self.source_image.height,
            width,
            height,
        )
        self.viewport = replace(self.viewport, maximum_scale=max(self.viewport.maximum_scale, self._maximum_detail_scale()))
        self._render()

    def clear_selection(self) -> None:
        self.selection = None
        self._draw_selection()
        self._notify_selection()

    def set_square_lock(self, enabled: bool) -> None:
        self.force_square = bool(enabled)
        if enabled:
            self.real_square = False
        self._draw_selection()

    def set_real_square(self, enabled: bool) -> None:
        self.real_square = bool(enabled)
        if enabled:
            self.force_square = False
        if self.real_square and self.selection is not None and self.viewport is not None:
            self.selection = self._constrain_selection(self.selection)
            self._draw_selection()
            self._notify_selection()

    def _constrain_selection(self, selection):
        # Metric aspect at the centre; the displayed/exported outline is projected
        # from the exact local frame by the application callbacks.
        if self._basemap is not None and self.selection_point_unmapper is not None:
            # Retain a stable logical box; exact metric width is defined by aspect.
            square = constrain_real_square(selection, self.viewport.image_width, self.viewport.image_height)
            cx = (square.left+square.right)/2
            half = min(square.width*self.selection_aspect/2, cx, self.viewport.image_width-cx)
            return ImageSelection(cx-half, square.top, cx+half, square.bottom)
        square = constrain_real_square(selection, self.viewport.image_width, self.viewport.image_height)
        cx = (square.left+square.right)/2
        half = min(square.width*self.selection_aspect/2, cx, self.viewport.image_width-cx)
        return ImageSelection(cx-half, square.top, cx+half, square.bottom)

    def _selection_handles(self):
        handles = selection_handles(self.selection)
        if self.selection_shape in {"circle", "hexagon"}:
            s = self.selection
            if self.selection_shape == "circle":
                q = (1-1/math.sqrt(2))/2
                positions = {"nw": (q,q), "ne": (1-q,q), "sw": (q,1-q), "se": (1-q,1-q)}
            else:
                positions = {"nw": (0,.25), "ne": (1,.25), "sw": (0,.75), "se": (1,.75)}
            handles.update({key:(s.left+x*s.width,s.top+y*s.height) for key,(x,y) in positions.items()})
        return handles

    def _display_points(self, points, selection=None):
        selection = selection or self.selection
        if self.selection_point_mapper is not None and selection is not None:
            try:
                return self.selection_point_mapper(selection, points)
            except (ValueError, OSError):
                pass
        return points

    def set_interaction_enabled(self, enabled: bool) -> None:
        self.interaction_enabled = bool(enabled)
        self.configure(cursor="" if enabled else "arrow")

    def _on_configure(self, event: tk.Event) -> None:
        if self.source_image is None:
            return
        if not self._configured_once or self.viewport is None:
            self._configured_once = True
            self.fit_to_window()
            return
        old = self.viewport
        center_image = old.screen_to_image(
            old.canvas_width / 2.0,
            old.canvas_height / 2.0,
        )
        if abs(old.scale - old.minimum_scale) < 1e-9:
            self.fit_to_window()
            return
        fit = Viewport.fitted(
            old.image_width,
            old.image_height,
            max(1, event.width),
            max(1, event.height),
        )
        fit = replace(fit, maximum_scale=max(fit.maximum_scale, self._maximum_detail_scale()))
        scale = min(fit.maximum_scale, max(fit.minimum_scale, old.scale))
        self.viewport = Viewport(
            image_width=old.image_width,
            image_height=old.image_height,
            canvas_width=max(1, event.width),
            canvas_height=max(1, event.height),
            scale=scale,
            offset_x=event.width / 2.0 - center_image[0] * scale,
            offset_y=event.height / 2.0 - center_image[1] * scale,
            minimum_scale=fit.minimum_scale,
            maximum_scale=fit.maximum_scale,
        ).constrained()
        self._render()

    def set_pan_mode(self, enabled: bool) -> None:
        self._cancel_drag()
        self.pan_mode = bool(enabled)
        self.configure(cursor="fleur" if self.pan_mode else "crosshair")
        self.focus_set()

    def _on_focus_out(self, _event: tk.Event) -> None:
        self._space_down = False
        self._cancel_drag()
        self.configure(cursor="fleur" if self.pan_mode else "crosshair")

    def _on_space_press(self, _event: tk.Event) -> str:
        if not self.interaction_enabled:
            return "break"
        self._space_down = True
        self.configure(cursor="fleur")
        return "break"

    def _on_space_release(self, _event: tk.Event) -> str:
        self._space_down = False
        self.configure(cursor="fleur" if self.pan_mode else "crosshair")
        return "break"

    def _on_left_press(self, event: tk.Event) -> None:
        if not self.interaction_enabled:
            return
        self.focus_set()
        if self.viewport is None:
            return
        if self._space_down or self.pan_mode:
            self._pan_origin = (event.x, event.y)
        else:
            target = self._hit_test(event.x, event.y)
            if target is not None and self.selection is not None:
                self._edit_mode = target
                self._edit_origin_selection = self.selection
                self._edit_origin_image = self.viewport.screen_to_image(
                    event.x, event.y, clamp=True
                )
                if target not in {"move", "rotate"} and self.selection_point_unmapper is not None:
                    self._edit_origin_image = self.selection_point_unmapper(self.selection, [self._edit_origin_image])[0]
                return
            self._drag_origin = (event.x, event.y)
            self._edit_mode = "create"
            self._edit_origin_selection = self.selection
            self.selection = None
            self._draw_selection()
            self._notify_selection()

    def _on_left_motion(self, event: tk.Event) -> None:
        if not self.interaction_enabled:
            return
        if self._pan_origin is not None:
            self._pan_to(event.x, event.y)
            return
        if self._edit_mode == "rotate":
            if self.selection_angle_changed is not None and self.viewport is not None:
                self.selection_angle_changed(*self.viewport.screen_to_image(event.x, event.y))
            return
        if (
            self._edit_mode not in (None, "create")
            and self._edit_origin_selection is not None
            and self._edit_origin_image is not None
            and self.viewport is not None
        ):
            current = self.viewport.screen_to_image(event.x, event.y, clamp=True)
            if self._edit_mode == "move":
                self.selection = move_selection(
                    self._edit_origin_selection,
                    current[0] - self._edit_origin_image[0],
                    current[1] - self._edit_origin_image[1],
                    self.viewport.image_width,
                    self.viewport.image_height,
                )
            else:
                if self.selection_point_unmapper is not None:
                    current = self.selection_point_unmapper(self._edit_origin_selection, [current])[0]
                if self.real_square:
                    old = self._edit_origin_selection
                    start = self._edit_origin_image
                    corner = selection_handles(old)[self._edit_mode]
                    x = corner[0] + current[0]-start[0]
                    y = corner[1] + current[1]-start[1]
                    opposite = {"nw":"se", "ne":"sw", "se":"nw", "sw":"ne"}[self._edit_mode]
                    ax, ay = selection_handles(old)[opposite]
                    ratio = old.width/max(1e-9,old.height)
                    height = max(1e-5, abs(x-ax)/ratio, abs(y-ay))
                    width = height*ratio
                    from_left, from_top = "w" in self._edit_mode, "n" in self._edit_mode
                    limit_x = ax if from_left else self.viewport.image_width-ax
                    limit_y = ay if from_top else self.viewport.image_height-ay
                    factor = min(1,limit_x/width,limit_y/height)
                    width, height = width*factor, height*factor
                    self.selection = ImageSelection(ax-width if from_left else ax, ay-height if from_top else ay,
                        ax if from_left else ax+width, ay if from_top else ay+height)
                else:
                    self.selection = resize_selection(
                        self._edit_origin_selection, self._edit_mode, current[0], current[1],
                        self.viewport.image_width, self.viewport.image_height,
                        square=self.force_square or bool(event.state & 0x0001))
                if self.real_square:
                    self.selection = self._constrain_selection(self.selection)
            self._draw_selection()
            self._notify_selection()
            return
        if self._drag_origin is None or self.viewport is None:
            return
        square = self.force_square or bool(event.state & 0x0001)
        self.selection = selection_from_screen(
            self.viewport,
            self._drag_origin[0],
            self._drag_origin[1],
            event.x,
            event.y,
            square=square,
        )
        if self.real_square and self.selection is not None:
            self.selection = self._constrain_selection(self.selection)
        self._draw_selection()
        self._notify_selection()

    def _on_left_release(self, _event: tk.Event) -> None:
        self._drag_origin = None
        self._pan_origin = None
        self._edit_mode = None
        self._edit_origin_selection = None
        self._edit_origin_image = None

    def _on_middle_press(self, event: tk.Event) -> None:
        if not self.interaction_enabled:
            return
        self.focus_set()
        self._pan_origin = (event.x, event.y)

    def _on_middle_motion(self, event: tk.Event) -> None:
        self._pan_to(event.x, event.y)

    def _on_pan_release(self, _event: tk.Event) -> None:
        self._pan_origin = None

    def _pan_to(self, x: float, y: float) -> None:
        if not self.interaction_enabled or self._pan_origin is None or self.viewport is None:
            return
        dx = x - self._pan_origin[0]
        dy = y - self._pan_origin[1]
        self._pan_origin = (x, y)
        self.viewport = self.viewport.pan(dx, dy)
        self._render()

    def _on_mousewheel(self, event: tk.Event) -> str:
        if not self.interaction_enabled:
            return "break"
        delta = float(event.delta)
        if delta == 0:
            return "break"
        steps = delta / 120.0 if abs(delta) >= 120 else delta
        factor = 1.12**steps
        return self._zoom_event(event, factor)

    def _zoom_event(self, event: tk.Event, factor: float) -> str:
        if self.interaction_enabled and self.viewport is not None:
            self.viewport = self.viewport.zoom_at(event.x, event.y, factor)
            self._render()
        return "break"

    def _cancel_drag(self, _event: tk.Event | None = None) -> str:
        if self._edit_mode is not None:
            self.selection = self._edit_origin_selection
            self._draw_selection()
            self._notify_selection()
        self._drag_origin = None
        self._pan_origin = None
        self._edit_mode = None
        self._edit_origin_selection = None
        self._edit_origin_image = None
        return "break"

    def _clear_tooltip(self, event=None) -> None:
        self.delete("feature-tooltip")
        self._tooltip_feature = None
        self._tooltip_anchor = None

    def _on_pointer_leave(self, event=None) -> None:
        self._clear_tooltip()

    def _feature_at(self, x: float, y: float):
        for item in reversed(self._feature_placements):
            box = item.box
            if box[0] - 2 <= x <= box[2] + 2 and box[1] - 2 <= y <= box[3] + 2:
                return item
            reach = max(item.rx, item.ry, 8.0)
            if (x - item.x) ** 2 + (y - item.y) ** 2 <= reach * reach:
                return item
        return None

    def _update_feature_tooltip(self, x: float, y: float) -> None:
        if not self.labels_enabled or not self._feature_placements:
            self._clear_tooltip()
            return
        item = self._feature_at(x, y)
        if item is None:
            self._clear_tooltip()
            return
        feature = item.feature
        if self._tooltip_feature is feature and self._tooltip_anchor == item.box:
            return
        view = self.viewport
        if view is None:
            return
        self.delete("feature-tooltip")
        fonts = self._lunar_label_fonts()
        title = feature_full_name(feature, self.label_language)
        detail = (
            f"{class_label(feature, self.label_language)} · "
            f"{feature.diameter_km:.4g} km · "
            f"{format_coordinates(feature.lon, feature.lat)}"
        )
        title_font = fonts[(11, True)]
        detail_font = fonts[(10, False)]
        box_w = max(
            estimate_text_width(title, 11),
            estimate_text_width(detail, 10),
        ) + 14.0
        box_h = 38.0
        box = item.box
        x0 = box[2] + 6.0
        if x0 + box_w > view.canvas_width - 4:
            x0 = box[0] - 6.0 - box_w
        x0 = min(max(4.0, x0), max(4.0, view.canvas_width - box_w - 4.0))
        y0 = box[3] + 4.0
        if y0 + box_h > view.canvas_height - 4:
            y0 = box[1] - 4.0 - box_h
        y0 = min(max(4.0, y0), max(4.0, view.canvas_height - box_h - 4.0))
        self.create_rectangle(
            x0, y0, x0 + box_w, y0 + box_h,
            fill="#11161f", outline="#8fbfff", width=1,
            tags=("feature-tooltip",),
        )
        self.create_text(
            x0 + 7, y0 + 5, text=title, anchor="nw",
            fill="#fff2a8", font=title_font, tags=("feature-tooltip",),
        )
        self.create_text(
            x0 + 7, y0 + 20, text=detail, anchor="nw",
            fill="#d9e6f5", font=detail_font, tags=("feature-tooltip",),
        )
        self.tag_raise("feature-tooltip")
        self._tooltip_feature = feature
        self._tooltip_anchor = box

    def _on_pointer_motion(self, event: tk.Event) -> None:
        if not self.interaction_enabled:
            return
        if self._space_down or self.pan_mode:
            self.configure(cursor="fleur")
            self._clear_tooltip()
            return
        target = self._hit_test(event.x, event.y)
        cursors = {
            "rotate": "crosshair",
            "move": "fleur",
            "n": "sb_v_double_arrow",
            "s": "sb_v_double_arrow",
            "e": "sb_h_double_arrow",
            "w": "sb_h_double_arrow",
            "nw": "crosshair",
            "ne": "crosshair",
            "se": "crosshair",
            "sw": "crosshair",
        }
        self.configure(cursor=cursors.get(target, "crosshair"))
        if target is not None or self._edit_mode is not None:
            self._clear_tooltip()
            return
        self._update_feature_tooltip(event.x, event.y)

    def _hit_test(self, screen_x: float, screen_y: float) -> str | None:
        if self.selection is None or self.viewport is None:
            return None
        tolerance = 9.0
        if self._rotate_point is not None and math.hypot(screen_x-self._rotate_point[0], screen_y-self._rotate_point[1]) <= 11:
            return "rotate"
        handles = self._selection_handles()
        handle_names = (
            ("nw", "ne", "se", "sw")
            if self.force_square or self.real_square
            else tuple(handles)
        )
        for name in handle_names:
            mapped = self._display_points([handles[name]])[0]
            x, y = self.viewport.image_to_screen(*mapped)
            if abs(screen_x - x) <= tolerance and abs(screen_y - y) <= tolerance:
                return name
        point = self.viewport.screen_to_image(screen_x, screen_y)
        if self.selection_point_unmapper is not None:
            point = self.selection_point_unmapper(self.selection, [point])[0]
        if self.selection.left < point[0] < self.selection.right and self.selection.top < point[1] < self.selection.bottom:
            from .selection_shapes import inside
            if inside(self.selection_shape, point[0]-self.selection.left, self.selection.bottom-point[1],
                      self.selection.width, self.selection.height):
                return "move"
        return None

    def _render(self, *, request_detail=True) -> None:
        if self.source_image is None or self.viewport is None:
            return
        view = self.viewport
        ix0, iy0 = view.screen_to_image(0, 0)
        ix1, iy1 = view.screen_to_image(view.canvas_width, view.canvas_height)
        left = max(0, int(ix0))
        top = max(0, int(iy0))
        right = min(self.source_image.width, int(ix1) + 1)
        bottom = min(self.source_image.height, int(iy1) + 1)
        if right <= left or bottom <= top:
            return
        visible = self.source_image.crop((left, top, right, bottom))
        rendered_width = max(1, round(visible.width * view.scale))
        rendered_height = max(1, round(visible.height * view.scale))
        if visible.size != (rendered_width, rendered_height):
            visible = visible.resize(
                (rendered_width, rendered_height),
                Image.Resampling.BILINEAR,
            )
        self._photo = ImageTk.PhotoImage(visible)
        screen_x, screen_y = view.image_to_screen(left, top)
        if self._image_item is None:
            self._image_item = self.create_image(
                screen_x,
                screen_y,
                anchor="nw",
                image=self._photo,
                tags=("dem-image",),
            )
        else:
            self.coords(self._image_item, screen_x, screen_y)
            self.itemconfigure(self._image_item, image=self._photo)
        self.tag_lower(self._image_item)
        self._draw_detail()
        self._draw_features()
        self._draw_selection()
        if request_detail:
            self._schedule_detail()

    def _lunar_label_fonts(self):
        if self._lunar_fonts is None:
            base = tkfont.nametofont("TkDefaultFont")
            fonts = {}
            for key, (size, weight) in {
                (11, False): (-11, "normal"),
                (11, True): (-11, "bold"),
                (10, False): (-10, "normal"),
                (12, True): (-12, "bold"),
                (15, True): (-15, "bold"),
            }.items():
                font = base.copy()
                font.configure(size=size, weight=weight)
                fonts[key] = font
            self._lunar_fonts = fonts
        return self._lunar_fonts

    def ensure_lunar_projection(self):
        """Build (once per basemap) the projected catalogue for labels/summaries."""
        if (
            self._basemap is None
            or self.source_image is None
            or self.viewport is None
        ):
            return []
        width, height = self._source_size()
        key = (id(self._basemap), width, height)
        if self._lunar_projection_key != key:
            try:
                catalogue = load_catalogue()
                self._lunar_projection = project_features(
                    catalogue, self._basemap.dem, width, height
                )
                self._outline_projection = project_outlines(
                    catalogue, self._basemap.dem, width, height
                )
            except Exception:
                self._lunar_projection = []
                self._outline_projection = {}
            self._lunar_projection_key = key
            self._outline_projection_key = key
        return self._lunar_projection

    def _draw_features(self) -> None:
        """Paint outlines, crater rims, markers and landform names over the DEM."""
        for tag in ("feature-label", "feature-outline", "feature-marker", "feature-tooltip"):
            self.delete(tag)
        self._feature_placements = []
        self._tooltip_feature = None
        self._tooltip_anchor = None
        if (
            not self.labels_enabled
            or self._basemap is None
            or self.viewport is None
            or self.source_image is None
        ):
            return
        width, height = self._source_size()
        if not self.ensure_lunar_projection():
            return
        view = self.viewport
        image_left, image_top = view.image_to_screen(0, 0)
        image_right, image_bottom = view.image_to_screen(width, height)
        image_bounds = (
            min(image_left, image_right),
            min(image_top, image_bottom),
            max(image_left, image_right),
            max(image_top, image_bottom),
        )
        forced = [self.search_target] if self.search_target is not None else None
        placements = layout_labels(
            self._lunar_projection,
            view,
            view.canvas_width,
            view.canvas_height,
            language=self.label_language,
            density=self.label_density,
            classes=self.label_classes,
            bounds=image_bounds,
            satellites=self.label_satellites,
            satellite_short=self.label_satellite_short,
            force_features=forced,
        )
        self._feature_placements = placements
        fonts = self._lunar_label_fonts()
        target = self.search_target
        target_key = None
        if target is not None:
            target_key = (target.feature_id, target.name_en)

        def screen_path(path):
            return [
                (view.offset_x + x * view.scale, view.offset_y + y * view.scale)
                for x, y in path
            ]

        def draw_outline(outline, highlight: bool) -> None:
            color = "#fff2a8" if highlight else CLASS_COLORS.get(
                feature_class(outline.feature), "#ffd27a")
            width_px = 2 if highlight else 1
            for path in outline.paths:
                coords = screen_path(path)
                if len(coords) < 2:
                    continue
                xs = [p[0] for p in coords]
                ys = [p[1] for p in coords]
                if max(xs) < 0 or min(xs) > view.canvas_width:
                    continue
                if max(ys) < 0 or min(ys) > view.canvas_height:
                    continue
                flat = [value for point in coords for value in point]
                self.create_line(
                    *flat, fill=color, width=width_px,
                    tags=("feature-outline",),
                )

        # Real outlines for maria, bays, mountains and rilles: these depend on
        # the enabled classes, not on the label density budget.
        for outline in self._outline_projection.values():
            if feature_class(outline.feature) not in self.label_classes:
                continue
            key_outline = (outline.feature.feature_id, outline.feature.name_en)
            if target_key is not None and key_outline == target_key:
                continue
            draw_outline(outline, False)
        if target_key is not None:
            for outline in self._outline_projection.values():
                if (outline.feature.feature_id, outline.feature.name_en) == target_key:
                    draw_outline(outline, True)
                    break
        if not placements:
            return

        for item in placements:
            color = CLASS_COLORS.get(feature_class(item.feature), "#ffd27a")
            if item.forced:
                color = "#fff2a8"
            radius = max(item.rx, item.ry)
            draw_rim = radius >= 2.5
            if item.feature.kind == "Basin" and radius > 90.0:
                # Mega-basins span half the globe; their approximate rings
                # would read as stray arcs across the whole map.
                draw_rim = False
            if draw_rim and item.feature.kind in ("Crater", "Basin"):
                options = {}
                if item.feature.kind == "Basin":
                    options["dash"] = (5, 5)
                self.create_oval(
                    item.x - item.rx, item.y - item.ry,
                    item.x + item.rx, item.y + item.ry,
                    outline=color, width=2 if item.forced else 1,
                    tags=("feature-outline",),
                    **options,
                )
            else:
                self.create_oval(
                    item.x - 2.0, item.y - 2.0, item.x + 2.0, item.y + 2.0,
                    fill=color, outline="#2a1c00", width=1,
                    tags=("feature-marker",),
                )
        for item in placements:
            if item.forced:
                self.create_oval(
                    item.x - 8.0, item.y - 8.0, item.x + 8.0, item.y + 8.0,
                    outline="#fff2a8", width=2, dash=(3, 2),
                    tags=("feature-marker",),
                )
        for item in placements:
            font = fonts.get((item.font_px, item.bold)) or fonts[(11, False)]
            fill = "#fff2a8" if item.forced else ("#ffe9b0" if item.bold else "#eef4ff")
            self.create_text(
                item.tx + 1, item.ty + 1, text=item.text, anchor="center",
                fill="#0b1018", font=font, tags=("feature-label",),
            )
            self.create_text(
                item.tx, item.ty, text=item.text, anchor="center",
                fill=fill, font=font, tags=("feature-label",),
            )

    def _draw_selection(self) -> None:
        self.delete("selection-outline")
        self.delete("selection-crosshair")
        self.delete("selection-rotation")
        self._rotate_point = None
        if self._selection_item is not None:
            self.delete(self._selection_item)
            self._selection_item = None
        for item in self._handle_items:
            self.delete(item)
        self._handle_items.clear()
        if self.selection is None or self.viewport is None:
            return
        left, top = self.viewport.image_to_screen(
            self.selection.left, self.selection.top
        )
        right, bottom = self.viewport.image_to_screen(
            self.selection.right, self.selection.bottom
        )
        from .selection_shapes import outline
        points = outline(self.selection_shape, self.selection.width, self.selection.height)
        points[:, 0] += self.selection.left
        points[:, 1] = self.selection.bottom - points[:, 1]
        mapped = self._display_points(points)
        screen_points = [self.viewport.image_to_screen(*point) for point in mapped]
        # Split outline at the global longitude seam instead of drawing across the map.
        for first, second in zip(screen_points, screen_points[1:]+screen_points[:1]):
            if abs(first[0]-second[0]) < self.viewport.image_width*self.viewport.scale/2:
                self.create_line(*first, *second, fill="#4DA3FF", width=2, tags="selection-outline")
        self._selection_item = None
        center_x = (left + right) / 2
        center_y = (top + bottom) / 2
        arm = min(14.0, abs(right - left) / 4, abs(bottom - top) / 4)
        # A dark halo keeps the blue center mark visible on bright terrain.
        # Screen-sized arms remain readable while zooming without obscuring
        # the target; selection hit testing continues to use its bounds.
        if arm > 0:
            for color, width in (("#17181A", 4), ("#4DA3FF", 2)):
                self.create_line(
                    center_x - arm, center_y, center_x + arm, center_y,
                    fill=color, width=width, tags=("selection-crosshair",),
                )
                self.create_line(
                    center_x, center_y - arm, center_x, center_y + arm,
                    fill=color, width=width, tags=("selection-crosshair",),
                )
        if self.selection_angle_changed is not None:
            cx = (self.selection.left+self.selection.right)/2
            cy = (self.selection.top+self.selection.bottom)/2
            mapped = self._display_points([(cx, cy), (cx, self.selection.top)])
            origin, tip = [self.viewport.image_to_screen(*point) for point in mapped]
            dx, dy = tip[0]-origin[0], tip[1]-origin[1]
            length = max(1, math.hypot(dx, dy))
            rx, ry = tip[0]+dx/length*25, tip[1]+dy/length*25
            self._rotate_point = (rx, ry)
            self.create_line(*tip, rx, ry, fill="#E3A14B", width=2, tags="selection-rotation")
            self.create_oval(rx-6, ry-6, rx+6, ry+6, fill="#E3A14B", outline="#FFF3D6", width=2, tags="selection-rotation")
        handle_size = 5.0
        handles = self._selection_handles()
        handle_names = (
            ("nw", "ne", "se", "sw")
            if self.force_square or self.real_square
            else tuple(handles)
        )
        for name in handle_names:
            mapped = self._display_points([handles[name]])[0]
            x, y = self.viewport.image_to_screen(*mapped)
            self._handle_items.append(
                self.create_rectangle(
                    x - handle_size,
                    y - handle_size,
                    x + handle_size,
                    y + handle_size,
                    fill="#F7FAFF",
                    outline="#267ED4",
                    width=2,
                    tags=("selection-handle",),
                )
            )

    def _notify_selection(self) -> None:
        if self.selection_changed is not None:
            self.selection_changed(self.selection)
