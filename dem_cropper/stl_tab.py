"""CustomTkinter STL generation tab for the integrated application."""

from __future__ import annotations

import json
import math
import queue
import subprocess
import sys
import tempfile
import threading
import uuid
from dataclasses import replace
from pathlib import Path
from tkinter import filedialog, messagebox
from typing import Callable

import customtkinter as ctk
from PIL import Image, ImageTk

from .stl_job import StlJob
from .stl_preview import (
    compose_preview, logo_position_for_anchor, logo_preview_bounds,
    logo_rotation_from_pointer, logo_width_from_pointer,
    prepare_terrain_preview, preview_variant_path,
)
from .preferences import load_preferences, save_preferences
from .i18n import tr


class StlTab(ctk.CTkFrame):
    def __init__(
        self, master: ctk.CTkBaseClass, language: str = "zh",
        event_callback: Callable[[str, object], None] | None = None,
        review_callback: Callable[[], None] | None = None,
    ) -> None:
        super().__init__(master, corner_radius=0, fg_color="transparent")
        self.language = language
        self.event_callback = event_callback
        self.review_callback = review_callback
        self.input_dem: Path | None = None
        self.logo_png: Path | None = None
        self.terrain_preview: Path | None = None
        self._photo: ImageTk.PhotoImage | None = None
        self._messages: queue.Queue[tuple[str, object]] = queue.Queue()
        self._worker_process: subprocess.Popen[str] | None = None
        self._job_file: Path | None = None
        self._generation_directory = tempfile.TemporaryDirectory(prefix="lunar-terrain-stl-")
        self.generated_stl: Path | None = None
        self.result_job: StlJob | None = None
        self.saved_path: Path | None = None
        self.generation_state = "idle"
        self._generation_id: str | None = None
        self._active_job: StlJob | None = None
        self._pending_result: dict | None = None
        self._generation_error: str | None = None
        self.before_generate: Callable[[], bool] | None = None
        self._entries = []
        self._preview_request = 0
        self.preferences = load_preferences()
        self._build_ui()
        self._restore_preferences()
        self._sync_logo_controls()
        self.after(80, self._drain_messages)

    def _build_ui(self) -> None:
        self.grid_columnconfigure(0, weight=1)
        self.grid_rowconfigure(1, weight=1)
        toolbar = ctk.CTkFrame(self, height=58, corner_radius=0)
        toolbar.grid(row=0, column=0, sticky="ew")
        toolbar.grid_columnconfigure(1, weight=1)
        title_group = ctk.CTkFrame(toolbar, fg_color="transparent")
        title_group.grid(row=0, column=0, sticky="w", padx=(18, 12), pady=8)
        ctk.CTkLabel(title_group, text=tr(self.language, "design_title"), font=ctk.CTkFont(size=16, weight="bold"), anchor="w").pack(anchor="w")
        ctk.CTkLabel(title_group, text=tr(self.language, "design_hint"), font=ctk.CTkFont(size=11), text_color=("#606872", "#AEB6C0"), anchor="w").pack(anchor="w")
        self.dem_label = ctk.CTkLabel(toolbar, text=tr(self.language, "no_cropped_dem"), anchor="e", width=1, wraplength=350, text_color=("#606872", "#AEB6C0"))
        self.dem_label.grid(row=0, column=1, sticky="e", padx=(10, 18), pady=10)

        body = ctk.CTkFrame(self, corner_radius=0, fg_color="transparent")
        body.grid(row=1, column=0, sticky="nsew")
        body.grid_propagate(False)
        body.grid_columnconfigure(0, weight=1)
        body.grid_rowconfigure(0, weight=1)
        viewport = ctk.CTkFrame(body, width=1, height=1, fg_color="transparent")
        viewport.grid(row=0, column=0, sticky="nsew")
        viewport.grid_propagate(False)
        viewport.grid_columnconfigure(0, weight=1)
        viewport.grid_rowconfigure(0, weight=1)
        viewport.bind("<Configure>", self._resize_square_preview)
        self.preview_canvas = ctk.CTkCanvas(
            viewport, width=1, height=1, background="#17181A", highlightthickness=0
        )
        self.preview_canvas.grid(row=0, column=0)
        self.preview_canvas.bind("<Configure>", lambda _e: self._render_preview())
        self.preview_canvas.bind("<ButtonPress-1>", self._start_logo_drag)
        self.preview_canvas.bind("<B1-Motion>", self._drag_logo)
        self.preview_canvas.bind("<ButtonRelease-1>", self._end_logo_drag)
        for key in ("Left", "Right", "Up", "Down"):
            self.preview_canvas.bind(f"<Key-{key}>", self._nudge_logo)
            self.preview_canvas.bind(f"<Shift-Key-{key}>", self._nudge_logo)

        inspector = ctk.CTkFrame(body, width=560, corner_radius=0)
        inspector.grid(row=0, column=1, sticky="nsew")
        inspector.grid_propagate(False)
        inspector.grid_columnconfigure(0, weight=1)
        inspector.grid_rowconfigure(0, weight=1)
        # Results can contain long paths and diagnostics after navigating back.
        # Only this content scrolls; the next-step actions always stay in view.
        panel = ctk.CTkScrollableFrame(inspector, corner_radius=0, width=520, height=1)
        panel.grid(row=0, column=0, sticky="nsew")
        self.parameter_panel = panel
        panel.grid_columnconfigure((0, 1), weight=1)
        ctk.CTkLabel(panel, text=tr(self.language, "model"), font=ctk.CTkFont(size=18, weight="bold"), anchor="w").grid(
            row=0, column=0, sticky="ew", padx=(18, 9), pady=(18, 8)
        )
        model_pair = ctk.CTkFrame(panel, fg_color="transparent")
        model_pair.grid(row=1, column=0, sticky="ew", padx=(18, 9), pady=4)
        model_pair.grid_columnconfigure((0, 1), weight=1)
        self.size_entry = self._small_entry(model_pair, 0, tr(self.language, "model_side"), "200")
        self.relief_entry = self._small_entry(model_pair, 1, tr(self.language, "relief_height"), "15")
        self.quality_var = ctk.StringVar(value=tr(self.language, "quality_balanced"))
        quality_frame = ctk.CTkFrame(panel, fg_color="transparent")
        quality_frame.grid(row=2, column=0, sticky="ew", padx=(18, 9), pady=4)
        ctk.CTkLabel(quality_frame, text=tr(self.language, "mesh_quality"), anchor="w").pack(fill="x")
        ctk.CTkSegmentedButton(
            quality_frame,
            values=[tr(self.language, "quality_balanced"), tr(self.language, "quality_fine")],
            variable=self.quality_var,
            command=lambda _value: self._schedule_parameter_preview(),
        ).pack(fill="x", pady=(3, 0))
        ctk.CTkLabel(quality_frame, text=tr(self.language, "quality_hint"),
                     wraplength=220, justify="left", anchor="w", font=ctk.CTkFont(size=11)).pack(fill="x", pady=4)
        self.model_dimensions_label = ctk.CTkLabel(quality_frame, text="", wraplength=230,
            justify="left", anchor="w", font=ctk.CTkFont(size=12))
        self.model_dimensions_label.pack(fill="x", pady=3)
        print_pair = ctk.CTkFrame(panel, fg_color="transparent")
        print_pair.grid(row=3, column=0, sticky="ew", padx=(18, 9), pady=4)
        print_pair.grid_columnconfigure((0, 1), weight=1)
        self.base_entry = self._small_entry(print_pair, 0, tr(self.language, "base_thickness"), "1.0")
        self.nozzle_entry = self._small_entry(print_pair, 1, tr(self.language, "nozzle"), "0.4")
        ctk.CTkLabel(panel, text=tr(self.language, "logo"), font=ctk.CTkFont(size=18, weight="bold"), anchor="w").grid(
            row=0, column=1, sticky="ew", padx=(9, 18), pady=(18, 8)
        )
        ctk.CTkButton(panel, text=tr(self.language, "choose_logo"), command=self.choose_logo).grid(
            row=1, column=1, sticky="ew", padx=(9, 18), pady=4
        )
        self.remove_logo_button = ctk.CTkButton(
            panel, text=tr(self.language, "remove_logo"), fg_color="transparent", border_width=1,
            command=self.remove_logo, state="disabled"
        )
        self.remove_logo_button.grid(row=2, column=1, sticky="ew", padx=(9, 18), pady=4)
        self.logo_label = ctk.CTkLabel(panel, text=tr(self.language, "no_logo"), anchor="w", width=1, wraplength=220)
        self.logo_label.grid(row=3, column=1, sticky="ew", padx=(9, 18))
        logo_size = ctk.CTkFrame(panel, fg_color="transparent")
        logo_size.grid(row=4, column=1, sticky="ew", padx=(9, 18), pady=4)
        logo_size.grid_columnconfigure(0, weight=1)
        self.logo_width_entry = self._small_entry(logo_size, 0, tr(self.language, "logo_width"), "16")
        xy = ctk.CTkFrame(panel, fg_color="transparent")
        xy.grid(row=5, column=1, sticky="ew", padx=(9, 18), pady=4)
        xy.grid_columnconfigure((0, 1), weight=1)
        self.logo_x_entry = self._small_entry(xy, 0, tr(self.language, "logo_x"), "0")
        self.logo_y_entry = self._small_entry(xy, 1, tr(self.language, "logo_y"), "0")
        effect_pair = ctk.CTkFrame(panel, fg_color="transparent")
        effect_pair.grid(row=6, column=1, sticky="ew", padx=(9, 18), pady=4)
        effect_pair.grid_columnconfigure((0, 1), weight=1)
        self.rotation_entry = self._small_entry(effect_pair, 0, tr(self.language, "rotation"), "0")
        self.raise_entry = self._small_entry(effect_pair, 1, tr(self.language, "raised"), "0.5")
        self.surface_var = ctk.StringVar(value=tr(self.language, "flat"))
        surface_control = ctk.CTkSegmentedButton(
            panel,
            values=[tr(self.language, "flat"), tr(self.language, "follow")],
            variable=self.surface_var,
            command=lambda _v: self.apply_preview(),
        )
        surface_control.grid(row=7, column=1, sticky="ew", padx=(9, 18), pady=(6, 8))
        self.modular_logo_var = ctk.BooleanVar(value=False)
        modular_control = ctk.CTkCheckBox(
            panel, text=tr(self.language, "modular_logo"),
            variable=self.modular_logo_var, command=self.apply_preview,
        )
        modular_control.grid(row=8, column=0, columnspan=2, sticky="w", padx=18, pady=(0, 8))
        self._logo_sections = [logo_size, xy, effect_pair, surface_control, modular_control]

        self.logo_position_area = ctk.CTkFrame(panel, fg_color="transparent")
        self.logo_position_area.grid(row=4, column=0, rowspan=3, sticky="new", padx=(18, 9), pady=(10, 6))
        self.logo_position_area.grid_columnconfigure((0, 1, 2), weight=1)
        for index, (label, value) in enumerate(
            (("↖", "left_top"), ("↑", "center_top"), ("↗", "right_top"),
             ("←", "left_middle"), (tr(self.language, "logo_center"), "center_middle"), ("→", "right_middle"),
             ("↙", "left_bottom"), ("↓", "center_bottom"), ("↘", "right_bottom"))
        ):
            ctk.CTkButton(
                self.logo_position_area, text=label, width=60, height=28,
                command=lambda target=value: self._position_logo(target),
            ).grid(row=index // 3, column=index % 3, sticky="ew", padx=2, pady=2)
        ctk.CTkLabel(
            self.logo_position_area, text=tr(self.language, "logo_position_hint"),
            anchor="w", justify="left", wraplength=220,
            font=ctk.CTkFont(size=11), text_color=("#606872", "#AEB6C0"),
        ).grid(row=3, column=0, columnspan=3, sticky="ew", padx=2, pady=(7, 0))
        self.logo_position_area.grid_remove()
        actions = ctk.CTkFrame(inspector, corner_radius=0, fg_color="transparent")
        actions.grid(row=1, column=0, sticky="ew", pady=(5, 10))
        actions.grid_columnconfigure((0, 1), weight=1)
        self.preview_button = ctk.CTkButton(actions, text=tr(self.language, "update_preview"), command=self.apply_preview)
        self.preview_button.grid(row=0, column=0, sticky="ew", padx=(18, 9), pady=5)
        self.review_button = ctk.CTkButton(
            actions, text=tr(self.language, "next_review"), height=40,
            command=self._open_review, state="disabled",
        )
        self.review_button._is_primary = True
        self.review_button.grid(row=0, column=1, sticky="ew", padx=(9, 18), pady=5)
        self.status = ctk.CTkLabel(
            panel,
            text=tr(self.language, "preview_prompt"),
            justify="left",
            anchor="w",
            wraplength=290,
        )
        self.status.grid(row=9, column=0, columnspan=2, sticky="ew", padx=18, pady=(6, 5))

    def _resize_square_preview(self, event) -> None:
        """Fit the square inside the actual space left beside the inspector."""
        side = max(1, min(event.height, event.width))
        self.preview_canvas.configure(width=side, height=side)

    def _open_review(self) -> None:
        if self.input_dem is not None and self.review_callback is not None:
            self.review_callback()

    def _entry(self, parent, row, label, value):
        frame = ctk.CTkFrame(parent, fg_color="transparent")
        frame.grid(row=row, column=0, sticky="ew", padx=18, pady=5)
        ctk.CTkLabel(frame, text=label, anchor="w").pack(fill="x")
        entry = ctk.CTkEntry(frame, width=80)
        entry.insert(0, value)
        entry.pack(fill="x", pady=(3, 0))
        entry._field_label = label
        entry._normal_border = entry.cget("border_color")
        entry._error_label = ctk.CTkLabel(frame, text="", wraplength=115, justify="left",
                                           text_color=("#B42318", "#FF8A80"), font=ctk.CTkFont(size=11))
        self._entries.append(entry)
        self._bind_auto_preview(entry)
        return entry

    def _small_entry(self, parent, column, label, value):
        frame = ctk.CTkFrame(parent, fg_color="transparent")
        frame.grid(row=0, column=column, sticky="ew", padx=(0, 4) if column == 0 else (4, 0))
        ctk.CTkLabel(frame, text=label, anchor="w", font=ctk.CTkFont(size=12)).pack(fill="x")
        entry = ctk.CTkEntry(frame, width=80)
        entry.insert(0, value)
        entry.pack(fill="x", pady=(3, 0))
        entry._field_label = label
        entry._normal_border = entry.cget("border_color")
        entry._error_label = ctk.CTkLabel(frame, text="", wraplength=115, justify="left",
                                           text_color=("#B42318", "#FF8A80"), font=ctk.CTkFont(size=11))
        self._entries.append(entry)
        self._bind_auto_preview(entry)
        return entry

    def _bind_auto_preview(self, entry) -> None:
        entry.bind("<Return>", self._parameter_committed)
        entry.bind("<FocusOut>", self._parameter_committed)

    def _parameter_committed(self, _event=None) -> None:
        self._schedule_parameter_preview()

    def _schedule_parameter_preview(self) -> None:
        if self.input_dem is None or self.is_generating:
            return
        pending = getattr(self, "_parameter_preview_after", None)
        if pending is not None:
            self.after_cancel(pending)
        self._parameter_preview_after = self.after(220, self.apply_preview)

    def _emit_event(self, kind: str, payload: object) -> None:
        if self.event_callback is not None:
            self.event_callback(kind, payload)

    def _set_entry(self, entry, value: object) -> None:
        entry.delete(0, "end")
        entry.insert(0, str(value))

    def _restore_preferences(self) -> None:
        mapping = (
            (self.size_entry, "model_size_mm"),
            (self.relief_entry, "relief_height_mm"),
            (self.base_entry, "base_thickness_mm"),
            (self.nozzle_entry, "nozzle_diameter_mm"),
            (self.logo_width_entry, "logo_width_mm"),
            (self.logo_x_entry, "logo_x_mm"),
            (self.logo_y_entry, "logo_y_mm"),
            (self.rotation_entry, "logo_rotation_deg"),
            (self.raise_entry, "logo_raise_height_mm"),
        )
        for entry, key in mapping:
            self._set_entry(entry, self.preferences[key])
        quality_key = "quality_fine" if self.preferences["mesh_quality"] == "fine" else "quality_balanced"
        self.quality_var.set(tr(self.language, quality_key))
        self.surface_var.set(
            tr(self.language, "follow") if self.preferences["logo_follow_terrain"] else tr(self.language, "flat")
        )
        self.modular_logo_var.set(bool(self.preferences.get("logo_modular", False)))

    def _save_preferences(self, job: StlJob | None = None, **directories: str) -> None:
        if job is not None:
            self.preferences.update(
                model_size_mm=job.model_size_mm,
                relief_height_mm=job.relief_height_mm,
                mesh_quality=job.mesh_quality,
                base_thickness_mm=job.base_thickness_mm,
                nozzle_diameter_mm=job.nozzle_diameter_mm,
                logo_width_mm=job.logo_width_mm,
                logo_x_mm=job.logo_x_mm,
                logo_y_mm=job.logo_y_mm,
                logo_rotation_deg=job.logo_rotation_deg,
                logo_raise_height_mm=job.logo_raise_height_mm,
                logo_follow_terrain=job.logo_follow_terrain,
                logo_modular=job.logo_modular,
                logo_insert_thickness_mm=job.logo_insert_thickness_mm,
                logo_insert_clearance_mm=job.logo_insert_clearance_mm,
                logo_pocket_depth_mm=job.logo_pocket_depth_mm,
                logo_magnet_holes=job.logo_magnet_holes,
            )
        self.preferences.update(directories)
        # Other windows can update language/welcome settings independently.
        latest = load_preferences()
        for key in ("language", "show_welcome"):
            self.preferences[key] = latest[key]
        try:
            save_preferences(self.preferences)
        except OSError:
            pass

    def choose_dem(self) -> None:
        chosen = filedialog.askopenfilename(
            initialdir=self.preferences.get("last_input_dir") or None,
            filetypes=[("GeoTIFF", "*.tif *.tiff")],
        )
        if chosen:
            self.load_dem(Path(chosen))

    def load_dem(self, path: Path) -> None:
        if self.is_generating:
            return
        self._preview_request += 1
        self.combined_preview = None
        self.preview_canvas.delete("all")
        self.input_dem = path.resolve()
        from .selection_shapes import source_info
        self._source_geometry = source_info(self.input_dem)
        self._source_geometry_path = self.input_dem
        self._save_preferences(last_input_dir=str(self.input_dem.parent))
        info = self._source_geometry
        self.dem_label.configure(text=f"{self.input_dem.name}\n{tr(self.language, 'shape_'+info['shape'])} · {info['rotation_deg']:.1f}°")
        self._reset_logo_position()
        self._center_logo_for_shape()
        self.apply_preview(rebuild_terrain=True)

    def choose_logo(self) -> None:
        if self.is_generating:
            return
        chosen = filedialog.askopenfilename(
            initialdir=self.preferences.get("last_logo_dir") or None,
            filetypes=[("PNG image", "*.png")],
        )
        if chosen:
            self.logo_png = Path(chosen).resolve()
            self.logo_label.configure(text=self.logo_png.name)
            self.remove_logo_button.configure(state="normal")
            self._sync_logo_controls()
            self._save_preferences(last_logo_dir=str(self.logo_png.parent))
            self._center_logo_for_shape()
            self.apply_preview()

    def remove_logo(self) -> None:
        if self.is_generating:
            return
        self.logo_png = None
        self.logo_label.configure(text=tr(self.language, "no_logo"))
        self.remove_logo_button.configure(state="disabled")
        self._sync_logo_controls()
        self.apply_preview()

    def _number(self, entry, name):
        try:
            value = float(entry.get())
            if not math.isfinite(value):
                raise ValueError()
            return value
        except ValueError as error:
            message = tr(self.language, "finite_number")
            self._field_error(entry, message)
            raise ValueError(f"{entry._field_label}: {message}") from error

    def current_job(self, output: Path | None = None) -> StlJob:
        if self.input_dem is None:
            raise ValueError(tr(self.language, "input_missing"))
        size = self._number(self.size_entry, "Model side")
        from .selection_shapes import source_info
        if getattr(self, "_source_geometry_path", None) != self.input_dem:
            self._source_geometry = source_info(self.input_dem)
            self._source_geometry_path = self.input_dem
        info = self._source_geometry
        return StlJob(
            input_dem=str(self.input_dem),
            output_stl=str(output or self.input_dem.with_suffix(".stl")),
            model_size_mm=size,
            model_height_mm=size/info["aspect"],
            footprint=info["shape"],
            selection_rotation_deg=info["rotation_deg"],
            center_longitude=float(info["center_longitude"]) if info["center_longitude"] is not None else None,
            center_latitude=float(info["center_latitude"]) if info["center_latitude"] is not None else None,
            relief_height_mm=self._number(self.relief_entry, "Relief height"),
            mesh_quality="fine" if self.quality_var.get() == tr(self.language, "quality_fine") else "balanced",
            base_thickness_mm=self._number(self.base_entry, "Base thickness"),
            nozzle_diameter_mm=self._number(self.nozzle_entry, "Nozzle diameter"),
            logo_png=str(self.logo_png) if self.logo_png else None,
            logo_width_mm=(self._number(self.logo_width_entry, "Logo width") if self.logo_png else 16),
            logo_x_mm=(self._number(self.logo_x_entry, "Logo X") if self.logo_png else 0),
            logo_y_mm=(self._number(self.logo_y_entry, "Logo Y") if self.logo_png else 0),
            logo_rotation_deg=(self._number(self.rotation_entry, "Rotation") if self.logo_png else 0),
            logo_raise_height_mm=(self._number(self.raise_entry, "Raised height") if self.logo_png else 0.5),
            logo_follow_terrain=self.surface_var.get() == tr(self.language, "follow"),
            logo_modular=bool(self.modular_logo_var.get()),
            logo_pocket_depth_mm=2.5,
        )

    def apply_preview(self, _value=None, *, rebuild_terrain=False) -> None:
        self._parameter_preview_after = None
        self._drag_preview_after = None
        if self.input_dem is None or self.is_generating:
            return
        self._preview_request += 1
        self._emit_event("design_changed", None)
        try:
            job = self.validated_job()
        except Exception as error:
            self.status.configure(text=str(error))
            return
        self.model_dimensions_label.configure(text=f"{job.model_size_mm:g} × {job.height_mm:g} mm · {tr(self.language, 'shape_'+job.footprint)} · {job.selection_rotation_deg:.1f}°")
        self.status.configure(text=f"{job.model_size_mm:g} × {job.height_mm:g} mm · {tr(self.language, 'shape_'+job.footprint)}\n" + tr(self.language, "preparing_stl_preview"))
        self._save_preferences(job)
        request_id = self._preview_request
        threading.Thread(
            target=self._preview_worker,
            args=(job, rebuild_terrain, request_id),
            daemon=True,
        ).start()

    def _preview_worker(self, job: StlJob, rebuild: bool, request_id: int) -> None:
        try:
            cache = Path(job.input_dem).parent / ".stl_preview_cache"
            terrain = prepare_terrain_preview(job, cache)
            combined = preview_variant_path(job, terrain)
            compose_preview(job, terrain, combined)
            self._messages.put(("preview", (request_id, terrain, combined)))
        except Exception as error:
            self._messages.put(("preview_error", (request_id, str(error))))

    def _render_preview(self, path: Path | None = None) -> None:
        path = path or getattr(self, "combined_preview", None)
        if path is None or not Path(path).is_file():
            return
        with Image.open(path) as source:
            image = source.convert("RGB")
            source_size = source.size
        width = max(1, self.preview_canvas.winfo_width())
        height = max(1, self.preview_canvas.winfo_height())
        image.thumbnail((width, height), Image.Resampling.LANCZOS)
        self._photo = ImageTk.PhotoImage(image)
        left = (width - image.width) / 2
        top = (height - image.height) / 2
        self._preview_display = (left, top, image.width, image.height)
        self.preview_canvas.delete("all")
        self.preview_canvas.create_image(width / 2, height / 2, image=self._photo)
        self._draw_logo_overlay(source_size)

    def _draw_logo_overlay(self, source_size: tuple[int, int]) -> None:
        if self.logo_png is None or self.input_dem is None:
            self._logo_canvas_bounds = None
            return
        try:
            job = self.current_job()
            x0, y0, x1, y1 = logo_preview_bounds(job, source_size)
        except Exception:
            self._logo_canvas_bounds = None
            return
        left, top, display_width, display_height = self._preview_display
        sx = display_width / source_size[0]
        sy = display_height / source_size[1]
        bounds = (left + x0 * sx, top + y0 * sy, left + x1 * sx, top + y1 * sy)
        self._logo_canvas_bounds = bounds
        outside = x0 < 0 or y0 < 0 or x1 > source_size[0] or y1 > source_size[1]
        color = "#E05A61" if outside else "#E3A14B"
        self.preview_canvas.create_rectangle(*bounds, outline=color, width=2, tags="logo-overlay")
        if job.logo_modular:
            clearance_px = source_size[0] * 0.2 / job.model_size_mm
            diameter = max(x1 - x0, y1 - y0) + 2 * clearance_px
            center_x_source = (x0 + x1) / 2
            center_y_source = (y0 + y1) / 2
            circle = (
                left + (center_x_source - diameter / 2) * sx,
                top + (center_y_source - diameter / 2) * sy,
                left + (center_x_source + diameter / 2) * sx,
                top + (center_y_source + diameter / 2) * sy,
            )
            self.preview_canvas.create_oval(
                *circle, outline="#E3A14B", width=2, dash=(7, 4), tags="logo-overlay"
            )
        handle_radius = 5
        handles = {
            "nw": (bounds[0], bounds[1]), "ne": (bounds[2], bounds[1]),
            "sw": (bounds[0], bounds[3]), "se": (bounds[2], bounds[3]),
        }
        self._logo_handle_points = handles
        for point_x, point_y in handles.values():
            self.preview_canvas.create_oval(
                point_x - handle_radius, point_y - handle_radius,
                point_x + handle_radius, point_y + handle_radius,
                fill="#EAF5FF", outline="#2683D7", width=2, tags="logo-overlay",
            )
        center_x = (bounds[0] + bounds[2]) / 2
        rotate_y = bounds[1] - 28
        self._logo_rotate_point = (center_x, rotate_y)
        self.preview_canvas.create_line(center_x, bounds[1], center_x, rotate_y, fill=color, width=2, tags="logo-overlay")
        self.preview_canvas.create_oval(
            center_x - handle_radius, rotate_y - handle_radius,
            center_x + handle_radius, rotate_y + handle_radius,
            fill="#E3A14B", outline="#FFF3D6", width=2, tags="logo-overlay",
        )
        width_mm = (x1 - x0) / source_size[0] * job.model_size_mm
        height_mm = (y1 - y0) / source_size[1] * job.height_mm
        label = f"X {job.logo_x_mm:.1f}  Y {job.logo_y_mm:.1f} mm · {width_mm:.1f} × {height_mm:.1f} mm"
        text_y = max(top + 10, bounds[1] - 10)
        self.preview_canvas.create_text(
            bounds[0], text_y, text=label, anchor="sw", fill=color,
            font=("Helvetica Neue", 12, "bold"), tags="logo-overlay",
        )

    def _start_logo_drag(self, event) -> None:
        if self.is_generating:
            return
        self.preview_canvas.focus_set()
        bounds = getattr(self, "_logo_canvas_bounds", None)
        self._logo_interaction = None
        rotate = getattr(self, "_logo_rotate_point", None)
        if rotate and math.hypot(event.x - rotate[0], event.y - rotate[1]) <= 12:
            self._logo_interaction = "rotate"
            self._logo_drag_offset = (0, 0)
        else:
            for name, point in getattr(self, "_logo_handle_points", {}).items():
                if math.hypot(event.x - point[0], event.y - point[1]) <= 12:
                    self._logo_interaction = f"resize:{name}"
                    opposite = {"nw": "se", "ne": "sw", "sw": "ne", "se": "nw"}[name]
                    self._logo_resize_anchor = getattr(self, "_logo_handle_points", {})[opposite]
                    self._logo_drag_offset = (0, 0)
                    break
        if self._logo_interaction is None and bounds and bounds[0] <= event.x <= bounds[2] and bounds[1] <= event.y <= bounds[3]:
            self._logo_interaction = "move"
            self._logo_drag_offset = (event.x - bounds[0], event.y - bounds[1])
        elif self._logo_interaction is None:
            self._logo_drag_offset = None

    def _end_logo_drag(self, _event) -> None:
        self._logo_drag_offset = None
        self._logo_interaction = None

    def _drag_logo(self, event) -> None:
        if self.is_generating:
            return
        if self.input_dem is None or self.logo_png is None or self._logo_drag_offset is None:
            return
        size = self._number(self.size_entry, "Model side")
        left, top, width, height = getattr(
            self,
            "_preview_display",
            (0, 0, max(1, self.preview_canvas.winfo_width()), max(1, self.preview_canvas.winfo_height())),
        )
        interaction = getattr(self, "_logo_interaction", "move")
        if interaction == "rotate":
            bounds = self._logo_canvas_bounds
            center_x = (bounds[0] + bounds[2]) / 2
            center_y = (bounds[1] + bounds[3]) / 2
            angle = logo_rotation_from_pointer(event.x, event.y, center_x, center_y)
            self._set_entry(self.rotation_entry, f"{angle:.1f}")
            self._schedule_drag_preview()
            return
        if interaction.startswith("resize:"):
            anchor_x, _anchor_y = self._logo_resize_anchor
            logo_width = logo_width_from_pointer(event.x, anchor_x, width, size)
            self._set_entry(self.logo_width_entry, f"{min(logo_width, size):.2f}")
            self._schedule_drag_preview()
            return
        logo_left = event.x - self._logo_drag_offset[0]
        logo_top = event.y - self._logo_drag_offset[1]
        model_x = min(max((logo_left - left) / width * size, 0), size)
        model_height = self.current_job().height_mm
        model_y = min(max((logo_top - top) / height * model_height, 0), model_height)
        for entry, value in ((self.logo_x_entry, model_x), (self.logo_y_entry, model_y)):
            entry.delete(0, "end")
            entry.insert(0, f"{value:.2f}")
        self._schedule_drag_preview()

    def _schedule_drag_preview(self) -> None:
        pending = getattr(self, "_drag_preview_after", None)
        if pending is not None:
            self.after_cancel(pending)
        self._drag_preview_after = self.after(160, self.apply_preview)

    def _nudge_logo(self, event) -> str:
        if self.is_generating:
            return "break"
        if self.logo_png is None:
            return "break"
        step = 0.1 if event.state & 0x0001 else 1.0
        dx = step if event.keysym == "Right" else -step if event.keysym == "Left" else 0
        dy = step if event.keysym == "Down" else -step if event.keysym == "Up" else 0
        size = self._number(self.size_entry, "Model side")
        x = min(max((self._number(self.logo_x_entry, "Logo X") if self.logo_png else 0) + dx, 0), size)
        y = min(max((self._number(self.logo_y_entry, "Logo Y") if self.logo_png else 0) + dy, 0), self.current_job().height_mm)
        self._set_entry(self.logo_x_entry, f"{x:.2f}")
        self._set_entry(self.logo_y_entry, f"{y:.2f}")
        self.apply_preview()
        return "break"

    def _position_logo(self, target: str) -> None:
        if self.logo_png is None or self.input_dem is None:
            return
        try:
            job = self.current_job()
            terrain_path = getattr(self, "terrain_preview", None)
            if terrain_path is None:
                return
            with Image.open(terrain_path) as terrain:
                x0, y0, x1, y1 = logo_preview_bounds(job, terrain.size)
            logo_width_mm = (x1 - x0) / terrain.width * job.model_size_mm
            logo_height_mm = (y1 - y0) / terrain.height * job.height_mm
            x, y = logo_position_for_anchor(
                job.model_size_mm, (logo_width_mm, logo_height_mm), target, job.height_mm
            )
            self._set_entry(self.logo_x_entry, f"{max(0, x):.2f}")
            self._set_entry(self.logo_y_entry, f"{max(0, y):.2f}")
            from .stl_preview import validate_logo_footprint
            for _ in range(30):
                try:
                    validate_logo_footprint(self.current_job())
                    break
                except ValueError:
                    x = x*.85 + (job.model_size_mm-logo_width_mm)/2*.15
                    y = y*.85 + (job.height_mm-logo_height_mm)/2*.15
                    self._set_entry(self.logo_x_entry, f"{max(0, x):.2f}")
                    self._set_entry(self.logo_y_entry, f"{max(0, y):.2f}")
            self.apply_preview()
        except Exception as error:
            self.status.configure(text=str(error))

    def _center_logo_for_shape(self):
        if self.logo_png is None or self.input_dem is None:
            return
        try:
            job = self.current_job()
            if job.footprint not in {"circle", "hexagon"}:
                return
            from .stl_preview import prepared_logo_for_preview
            dims = (2000, max(2, round(2000*job.height_mm/job.model_size_mm)))
            logo = prepared_logo_for_preview(job, dims)
            self._set_entry(self.logo_x_entry, f"{max(0, (job.model_size_mm-logo.width/dims[0]*job.model_size_mm)/2):.3f}")
            self._set_entry(self.logo_y_entry, f"{max(0, (job.height_mm-logo.height/dims[1]*job.height_mm)/2):.3f}")
        except (ValueError, OSError):
            pass

    def _reset_logo_position(self) -> None:
        for entry in (self.logo_x_entry, self.logo_y_entry):
            entry.delete(0, "end")
            entry.insert(0, "0")

    @property
    def is_generating(self) -> bool:
        return self.generation_state in ("generating", "cancelling")

    @property
    def has_unsaved_result(self) -> bool:
        return self.generated_stl is not None and self.saved_path is None

    @property
    def result_is_current(self) -> bool:
        if self.result_job is None:
            return False
        try:
            return replace(self.current_job(), output_stl="") == replace(self.result_job, output_stl="")
        except (ValueError, OSError):
            return False

    def _sync_logo_controls(self) -> None:
        for section in self._logo_sections + [self.logo_position_area]:
            section.grid() if self.logo_png else section.grid_remove()
        self.remove_logo_button.configure(state="normal" if self.logo_png and not self.is_generating else "disabled")

    def _lock_parameters(self, locked: bool) -> None:
        def visit(widget):
            if isinstance(widget, (ctk.CTkEntry, ctk.CTkButton, ctk.CTkSegmentedButton, ctk.CTkCheckBox)):
                widget.configure(state="disabled" if locked else "normal")
                return
            for child in widget.winfo_children():
                visit(child)
        visit(self.parameter_panel)
        self.preview_button.configure(state="disabled" if locked else "normal")
        self.review_button.configure(state="disabled" if locked else "normal")
        self._sync_logo_controls()

    def _field_error(self, entry, message: str) -> None:
        entry.configure(border_color=("#B42318", "#FF8A80") if message else entry._normal_border)
        entry._error_label.configure(text=message)
        if message:
            entry._error_label.pack(fill="x")
        else:
            entry._error_label.pack_forget()

    def validated_job(self, output: Path | None = None) -> StlJob:
        for entry in self._entries:
            self._field_error(entry, "")
        job = self.current_job(output)
        checks = [
            (self.size_entry, job.model_size_mm > 0, "positive_number"),
            (self.relief_entry, job.relief_height_mm > 0, "positive_number"),
            (self.base_entry, job.base_thickness_mm > 0, "positive_number"),
            (self.nozzle_entry, 0.1 <= job.nozzle_diameter_mm <= 2, "nozzle_range"),
        ]
        if self.logo_png:
            checks += [
                (self.logo_width_entry, job.logo_width_mm > 0, "positive_number"),
                (self.raise_entry, job.logo_raise_height_mm > 0, "positive_number"),
                (self.logo_x_entry, 0 <= job.logo_x_mm <= job.model_size_mm, "position_range"),
                (self.logo_y_entry, 0 <= job.logo_y_mm <= job.height_mm, "position_range"),
            ]
        errors = []
        for entry, valid, key in checks:
            if not valid:
                message = tr(self.language, key)
                self._field_error(entry, message)
                errors.append(f"{entry._field_label}: {message}")
        if errors:
            raise ValueError("\n".join(errors))
        if not Path(job.input_dem).is_file():
            raise ValueError(tr(self.language, "input_missing"))
        if job.logo_png and not Path(job.logo_png).is_file():
            raise ValueError(tr(self.language, "logo_missing"))
        job.validate()
        return job

    def generate_stl(self) -> None:
        # UI state is advisory; the command itself must reject a second task.
        if self.is_generating or self.input_dem is None:
            return
        try:
            job = self.validated_job()
        except Exception as error:
            self.status.configure(text=str(error))
            self._emit_event("validation_error", str(error))
            return
        if self.before_generate is not None and not self.before_generate():
            return
        if job.logo_png and job.logo_raise_height_mm > 5 and not messagebox.askyesno(
            tr(self.language, "invalid_settings"),
            tr(self.language, "logo_height_warning").format(value=job.logo_raise_height_mm), icon="warning",
        ):
            return
        task_id = uuid.uuid4().hex
        directory = Path(self._generation_directory.name) / task_id
        directory.mkdir()
        job = replace(job, output_stl=str(directory / f"{self.input_dem.stem}.stl"))
        self._save_preferences(job)
        job_file = directory / "job.json"
        job_file.write_text(json.dumps(job.to_json()), encoding="utf-8")
        command = [sys.executable]
        if not getattr(sys, "frozen", False):
            command.append(str(Path(__file__).parents[1] / "run_dem_cropper.py"))
        command += ["--stl-worker", str(job_file)]
        self._generation_id = task_id
        self._active_job = job
        self._pending_result = None
        self._generation_error = None
        self.generation_state = "generating"
        self._preview_request += 1
        self._lock_parameters(True)
        try:
            process = subprocess.Popen(command, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True, bufsize=1)
        except OSError as error:
            job_file.unlink(missing_ok=True)
            self._finish_generation(1, str(error))
            return
        self._worker_process = process
        self._job_file = job_file
        self.status.configure(text=tr(self.language, "generating_stl"))
        self._emit_event("generation_progress", {"value": 0.02, "message": tr(self.language, "generating_stl")})
        threading.Thread(target=self._read_worker, args=(process, task_id, job_file), daemon=True).start()

    def _read_worker(self, process, task_id: str, job_file: Path) -> None:
        # Capture references: another task must never change what this reader waits on.
        try:
            assert process.stdout is not None
            for line in process.stdout:
                try:
                    self._messages.put(("stl", (task_id, json.loads(line))))
                except json.JSONDecodeError:
                    continue
            code = process.wait()
        except Exception as error:
            self._messages.put(("stl", (task_id, {"type": "error", "message": str(error)})))
            code = 1
        finally:
            job_file.unlink(missing_ok=True)
        self._messages.put(("stl_exit", (task_id, code)))

    def cancel_generation(self) -> None:
        if self.generation_state != "generating":
            return
        self.generation_state = "cancelling"
        if self._worker_process and self._worker_process.poll() is None:
            self._worker_process.terminate()
            self.after(3000, lambda process=self._worker_process: self._kill_if_running(process))
        self._emit_event("generation_cancelling", tr(self.language, "cancelling"))

    @staticmethod
    def _kill_if_running(process) -> None:
        if process.poll() is None:
            process.kill()

    def _finish_generation(self, code: int, error: str | None = None) -> None:
        cancelled = self.generation_state == "cancelling"
        result = self._pending_result
        self._worker_process = None
        self._job_file = None
        self._generation_id = None
        if cancelled:
            self.generation_state = "cancelled"
            kind, payload = "generation_cancelled", tr(self.language, "generation_cancelled")
        elif code == 0 and result is not None and not (error or self._generation_error) and Path(result["output"]).is_file():
            self.generation_state = "succeeded"
            self.generated_stl = Path(result["output"]).resolve()
            self.result_job = self._active_job
            self.saved_path = None
            kind, payload = "generation_result", result
        else:
            self.generation_state = "failed"
            kind = "generation_error"
            payload = error or self._generation_error or (
                tr(self.language, "failed_exit").format(code=code) if code else tr(self.language, "worker_no_result")
            )
        self._pending_result = None
        self._lock_parameters(False)
        self.status.configure(text=tr(self.language, "result_unsaved") if kind == "generation_result" else str(payload))
        self._emit_event(kind, payload)

    def _drain_messages(self) -> None:
        try:
            while True:
                kind, payload = self._messages.get_nowait()
                if kind == "preview":
                    request_id, terrain, combined = payload
                    if request_id != self._preview_request:
                        continue
                    self.terrain_preview, self.combined_preview = terrain, combined
                    self._render_preview(self.combined_preview)
                    self.preview_canvas.configure(highlightthickness=0)
                    self.status.configure(text=tr(self.language, "stl_preview_updated"))
                    self.review_button.configure(state="normal" if not self.is_generating else "disabled")
                elif kind == "preview_error":
                    request_id, error = payload
                    if request_id != self._preview_request:
                        continue
                    self.status.configure(text=error)
                    if "outside" in error.lower():
                        self.preview_canvas.configure(highlightthickness=3, highlightbackground="#D94B4B")
                elif kind in ("stl", "stl_exit"):
                    task_id, message = payload
                    if task_id != self._generation_id or not self.is_generating:
                        continue
                    if kind == "stl_exit":
                        self._finish_generation(message)
                    elif message.get("type") == "progress" and self.generation_state != "cancelling":
                        keys = {"Preparing terrain": "preparing_terrain", "Validating STL": "validating_stl", "Finalizing STL": "finalizing_stl"}
                        raw = str(message.get("message", ""))
                        translated = tr(self.language, keys[raw]) if raw in keys else raw
                        self._emit_event("generation_progress", {"value": float(message.get("value", 0)), "message": translated})
                    elif message.get("type") == "result":
                        # Publish only after a successful process exit.
                        self._pending_result = message
                    elif message.get("type") == "error":
                        self._generation_error = str(message.get("message", ""))
                        if message.get("diagnostic"):
                            self._generation_error += f"\n{tr(self.language, 'diagnostic')}: {message['diagnostic']}"
        except queue.Empty:
            pass
        if self.winfo_exists():
            self.after(80, self._drain_messages)
