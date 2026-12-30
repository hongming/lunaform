"""Complete CustomTkinter application for previewing and cropping lunar DEMs."""

from __future__ import annotations

import queue
import math
import shutil
import subprocess
import sys
import threading
from pathlib import Path
from tkinter import filedialog, messagebox
from typing import Any

import customtkinter as ctk
from PIL import Image, ImageTk

from .selection_shapes import SHAPES, shape_aspect, region_from_selection, map_points, unmap_points
from .canvas_view import DemCanvas
from .coordinates import ImageSelection
from .models import LocalSquareSpec, LocalRegionSpec, PreviewResult
from .presentation import SelectionSummary, summarize_selection
from .raster_service import (
    OperationCancelled,
    create_or_load_preview,
    export_local_square,
    export_local_region,
)
from .stl_tab import StlTab
from .themes import apply_theme
from .cache_manager import cache_paths_for_sources, clear_caches, format_bytes, summarize_caches
from .about import show_about
from .window_layout import safe_window_geometry
from .preferences import load_preferences, save_preferences
from .i18n import tr
from .lunar_labels import (
    CLASS_COLORS,
    DEFAULT_CLASSES,
    DEFAULT_DENSITY,
    FEATURE_CLASSES,
    class_label,
    feature_full_name,
    features_in_selection,
    format_coordinates,
    label_text,
    normalise_classes,
    normalise_density,
    search_catalogue,
)
from .workflow import show_global_progress
from .stl_viewer import StlViewer
from .welcome import WelcomeWindow
from .print_guidance import find_bambu_studio, guidance_for

DEFAULT_DEM = "Lunar_LRO_LOLA_Global_LDEM_118m_Mar2014.tif"


class LunarDemCropperApp(ctk.CTk):
    def __init__(self, initial_source: Path | None = None) -> None:
        super().__init__()
        ctk.set_appearance_mode("system")
        ctk.set_default_color_theme("blue")
        self.preferences = load_preferences()
        self.language = str(self.preferences.get("language", "zh"))
        self._labels_enabled = bool(self.preferences.get("lunar_labels_enabled", True))
        self._label_density = normalise_density(
            self.preferences.get("lunar_label_density", DEFAULT_DENSITY))
        self._label_classes = normalise_classes(
            self.preferences.get("lunar_label_classes"))
        self._label_satellites = bool(
            self.preferences.get("lunar_label_satellites", True))
        self._label_satellite_short = bool(
            self.preferences.get("lunar_label_satellite_short", False))
        self._search_after_id = None
        self._label_search_matches: list = []
        self._label_search_last = ""
        self.title(tr(self.language, "app_name"))
        self.update_idletasks()
        width, height, x, y = safe_window_geometry(
            self.winfo_screenwidth(), self.winfo_screenheight()
        )
        self.geometry(f"{width}x{height}+{x}+{y}")
        self.minsize(min(1000, width), min(650, height))

        self.source_path: Path | None = None
        self.preview: PreviewResult | None = None
        self.selection_summary: SelectionSummary | None = None
        self._messages: queue.Queue[tuple[str, Any]] = queue.Queue()
        self._worker: threading.Thread | None = None
        self._cancel_event = threading.Event()
        self._closing = False
        self._viewer_loaded_path = None
        self._busy_kind: str | None = None
        self._welcome_window: WelcomeWindow | None = None

        self._build_ui()
        self._bind_shortcuts()
        self.after(250, self._poll_label_search)
        self.protocol("WM_DELETE_WINDOW", self._on_close)
        if sys.platform == "darwin":
            self.createcommand("::tk::mac::Quit", self._on_close)
        self.after(60, self._drain_messages)

        source = initial_source or Path.cwd() / DEFAULT_DEM
        if source.is_file():
            self.after(120, lambda: self.load_dem(source))
        else:
            self._set_status(tr(self.language, "select_dem_status"))
        self.canvas.set_real_square(True)
        if bool(self.preferences.get("show_welcome", True)):
            self.after(280, self.show_welcome)

    def _build_ui(self) -> None:
        self.grid_columnconfigure(0, weight=1)
        self.grid_rowconfigure(1, weight=1)

        self.workflow_header = ctk.CTkFrame(self, height=64, corner_radius=0)
        self.workflow_header.grid(row=0, column=0, sticky="ew")
        self.workflow_header.grid_columnconfigure(0, weight=1)
        title_group = ctk.CTkFrame(self.workflow_header, fg_color="transparent")
        title_group.grid(row=0, column=0, sticky="w", padx=20, pady=9)
        ctk.CTkLabel(
            title_group, text=tr(self.language, "app_name"),
            font=ctk.CTkFont(size=16, weight="bold"), anchor="w", width=140, wraplength=140,
        ).pack(side="left")
        self.home_button = ctk.CTkButton(
            title_group, text=tr(self.language, "home"), width=104, height=28,
            fg_color="transparent", border_width=1, command=lambda: self._show_step(0),
        )
        self.home_button.pack(side="left", padx=(14, 0))
        self.home_button.pack_forget()
        self._build_step_indicator()

        self.tabs = ctk.CTkTabview(self, corner_radius=0)
        self.tabs.grid(row=1, column=0, sticky="nsew", padx=0, pady=0)
        self.crop_page = self.tabs.add(tr(self.language, "crop_tab"))
        self.stl_page = self.tabs.add(tr(self.language, "stl_tab"))
        self.review_page = self.tabs.add(tr(self.language, "step_print"))
        self.viewer_page = self.tabs.add(tr(self.language, "step_preview"))
        self.tabs._segmented_button.grid_remove()
        self.crop_page.grid_columnconfigure(0, weight=1)
        self.crop_page.grid_rowconfigure(1, weight=1)
        self.stl_tab = StlTab(
            self.stl_page, language=self.language, event_callback=self._stl_event,
            review_callback=lambda: self._show_step(2),
        )
        self.stl_tab.before_generate = self._confirm_generate
        self.stl_tab.pack(fill="both", expand=True)
        self._build_review_page()
        self._build_viewer_page()

        self.workflow_footer = ctk.CTkFrame(self, height=68, corner_radius=0)
        self.workflow_footer.grid(row=2, column=0, sticky="ew")
        self.workflow_footer.grid_columnconfigure(1, weight=1)
        self.back_button = ctk.CTkButton(
            self.workflow_footer, text=tr(self.language, "back"), fg_color="transparent",
            border_width=1, command=self._go_back,
        )
        self.back_button.grid(row=0, column=0, padx=18, pady=12)
        self.flow_status = ctk.CTkLabel(self.workflow_footer, text="", anchor="w", width=1, wraplength=450)
        self.flow_status.grid(row=0, column=1, sticky="ew", padx=10)
        self.progress = ctk.CTkProgressBar(self.workflow_footer, width=190, height=7)
        self.progress.set(0)
        self.progress.grid(row=0, column=2, padx=(8, 18), pady=12)
        self.progress.grid_remove()
        copyright_box = ctk.CTkFrame(
            self.workflow_footer, height=30, fg_color="transparent", corner_radius=0,
        )
        copyright_box.grid(row=0, column=3, padx=(8, 30), pady=(8, 12), sticky="e")
        copyright_box.grid_propagate(False)
        self.copyright_label = ctk.CTkLabel(
            copyright_box, text=tr(self.language, "copyright"), width=250, height=26,
            font=ctk.CTkFont(size=11), text_color=("#707780", "#858D97"), anchor="e",
        )
        self.copyright_label.pack(fill="both", expand=True, padx=0, pady=(0, 4))
        self.current_step = 0
        self._show_step(0)

        toolbar = ctk.CTkFrame(self.crop_page, height=48, corner_radius=0)
        toolbar.grid(row=0, column=0, sticky="ew")
        toolbar.grid_columnconfigure(2, weight=1)
        self.open_button = ctk.CTkButton(
            toolbar,
            text=tr(self.language, "open_dem"),
            width=104,
            command=self.open_dem_dialog,
        )
        self.open_button._is_primary = True
        self.open_button.grid(row=0, column=0, padx=(16, 10), pady=8)
        self.cache_button = ctk.CTkButton(
            toolbar,
            text=tr(self.language, "cache"),
            width=112,
            fg_color="transparent",
            border_width=1,
            command=self.show_cache_manager,
        )
        self.cache_button.grid(row=0, column=3, padx=(8, 10), pady=8)
        self.about_button = ctk.CTkButton(
            toolbar, text=tr(self.language, "about"), width=72, fg_color="transparent", border_width=1,
            command=lambda: show_about(self, self.language, self.show_welcome),
        )
        self.about_button.grid(row=0, column=4, padx=(0, 10), pady=8)
        self.language_var = ctk.StringVar(value=tr(self.language, "chinese") if self.language == "zh" else "English")
        self.language_switch = ctk.CTkSegmentedButton(
            toolbar, values=["中文", "English"], variable=self.language_var,
            command=self._change_language, width=150,
        )
        self.language_switch.grid(row=0, column=5, padx=(0, 16), pady=8)
        self.file_label = ctk.CTkLabel(
            toolbar,
            text=tr(self.language, "no_file"),
            anchor="w", width=1, wraplength=280,
            text_color=("#62666D", "#AEB3BA"),
        )
        self.file_label.grid(row=0, column=2, sticky="ew", padx=(4, 10), pady=8)

        content = ctk.CTkFrame(self.crop_page, corner_radius=0, fg_color="transparent")
        content.grid(row=1, column=0, sticky="nsew")
        content.grid_columnconfigure(0, weight=1)
        content.grid_rowconfigure(0, weight=1)

        self.canvas = DemCanvas(
            content,
            selection_changed=self._selection_changed,
        )
        self.canvas.grid(row=0, column=0, sticky="nsew")

        inspector = ctk.CTkFrame(content, width=320, corner_radius=0)
        inspector.grid(row=0, column=1, sticky="nsew")
        inspector.grid_propagate(False)
        inspector.grid_columnconfigure(0, weight=1)
        inspector.grid_rowconfigure(0, weight=1)
        sidebar = ctk.CTkScrollableFrame(inspector, width=290, height=1, corner_radius=0)
        self._sidebar = sidebar
        sidebar.grid(row=0, column=0, sticky="nsew")
        sidebar.grid_columnconfigure(0, weight=1)
        actions = ctk.CTkFrame(inspector, corner_radius=0, fg_color="transparent")
        actions.grid(row=1, column=0, sticky="ew", pady=(6, 8))
        actions.grid_columnconfigure(0, weight=1)

        map_controls = ctk.CTkFrame(sidebar, fg_color="transparent")
        map_controls.grid(row=0, column=0, sticky="ew", padx=14, pady=(12, 6))
        map_controls.grid_columnconfigure(0, weight=1)
        self.basemap_switch = ctk.CTkSegmentedButton(
            map_controls, values=[tr(self.language, "basemap_terrain"), tr(self.language, "basemap_gray")],
            command=lambda value: self.canvas.set_basemap_style(
                "terrain" if value == tr(self.language, "basemap_terrain") else "gray"))
        self.basemap_switch.set(tr(self.language, "basemap_terrain"))
        self.basemap_switch.grid(row=0, column=0, sticky="ew")
        self.basemap_status = ctk.CTkLabel(map_controls, text=tr(self.language, "basemap_hint"),
            anchor="w", justify="left", wraplength=260, font=ctk.CTkFont(size=12))
        self.basemap_status.grid(row=1, column=0, sticky="ew", pady=(6, 0))
        self.canvas.detail_status_changed = lambda status: self.basemap_status.configure(
            text=tr(self.language, "basemap_" + status))
        self.map_tool_switch = ctk.CTkSegmentedButton(
            map_controls, values=[tr(self.language, "map_select"), tr(self.language, "map_pan")],
            command=lambda value: self.canvas.set_pan_mode(value == tr(self.language, "map_pan")))
        self.map_tool_switch.set(tr(self.language, "map_select"))
        self.map_tool_switch.grid(row=2, column=0, sticky="ew", pady=(8, 0))
        ctk.CTkLabel(
            map_controls, text=tr(self.language, "map_controls_hint"), anchor="w",
            justify="left", wraplength=272, text_color=("#4F6478", "#91B8DA"),
            font=ctk.CTkFont(size=12),
        ).grid(row=3, column=0, sticky="ew", pady=(6, 0))
        self._selection_settings_valid = True
        self._shape = "square"
        self._selection_angle = 0.0
        self._rectangle_ratio = 1.5
        shape_controls = ctk.CTkFrame(map_controls, fg_color="transparent")
        shape_controls.grid(row=4, column=0, sticky="ew", pady=(10, 0))
        shape_controls.grid_columnconfigure((0, 1), weight=1)
        self.shape_switch = ctk.CTkOptionMenu(shape_controls,
            values=[tr(self.language, "shape_"+key) for key in SHAPES], command=self._change_selection_shape)
        self.shape_switch.set(tr(self.language, "shape_square"))
        self.shape_switch.grid(row=0, column=0, columnspan=2, sticky="ew", pady=(0, 5))
        ctk.CTkLabel(shape_controls, text=tr(self.language, "selection_ratio"), anchor="w").grid(row=1, column=0, sticky="w")
        self.ratio_entry = ctk.CTkEntry(shape_controls, width=75)
        self.ratio_entry.insert(0, "1.5")
        self.ratio_entry.grid(row=1, column=1, sticky="ew", padx=(5, 0))
        self.ratio_entry.configure(state="disabled")
        ctk.CTkLabel(shape_controls, text=tr(self.language, "selection_angle"), anchor="w").grid(row=2, column=0, sticky="w")
        self.selection_angle_entry = ctk.CTkEntry(shape_controls, width=75)
        self.selection_angle_entry.insert(0, "0")
        self.selection_angle_entry.grid(row=2, column=1, sticky="ew", padx=(5, 0), pady=5)
        for entry in (self.ratio_entry, self.selection_angle_entry):
            entry.bind("<Return>", self._apply_selection_settings)
            entry.bind("<FocusOut>", self._apply_selection_settings)
        angle_buttons = ctk.CTkFrame(shape_controls, fg_color="transparent")
        angle_buttons.grid(row=3, column=0, columnspan=2, sticky="ew")
        angle_buttons.grid_columnconfigure((0, 1, 2), weight=1)
        for column, (label, delta) in enumerate((("−90°", -90), (tr(self.language, "north_up"), None), ("+90°", 90))):
            ctk.CTkButton(angle_buttons, text=label, width=65, command=lambda value=delta: self._turn_selection(value)).grid(row=0, column=column, sticky="ew", padx=2)
        self.selection_settings_status = ctk.CTkLabel(shape_controls, text=tr(self.language, "rotation_hint"),
            wraplength=260, justify="left", anchor="w", font=ctk.CTkFont(size=11))
        self.selection_settings_status.grid(row=4, column=0, columnspan=2, sticky="ew", pady=(5, 0))
        self.labels_switch = ctk.CTkSwitch(
            map_controls, text=tr(self.language, "map_feature_labels"),
            command=self._toggle_feature_labels,
        )
        if self._labels_enabled:
            self.labels_switch.select()
        else:
            self.labels_switch.deselect()
        self.labels_switch.grid(row=5, column=0, sticky="w", pady=(10, 0))
        ctk.CTkLabel(
            map_controls, text=tr(self.language, "label_density_title"), anchor="w",
            font=ctk.CTkFont(size=12),
        ).grid(row=6, column=0, sticky="ew", pady=(8, 0))
        self._density_values = {
            tr(self.language, f"label_density_{key}"): key
            for key in ("compact", "standard", "detailed")
        }
        self.label_density_switch = ctk.CTkSegmentedButton(
            map_controls, values=list(self._density_values),
            command=self._change_label_density,
        )
        self.label_density_switch.set(
            tr(self.language, f"label_density_{self._label_density}"))
        self.label_density_switch.grid(row=7, column=0, sticky="ew", pady=(4, 0))
        self._label_classes_visible = False
        self.label_classes_button = ctk.CTkButton(
            map_controls, text=self._classes_toggle_text(False), height=28,
            fg_color="transparent", border_width=1,
            command=self._toggle_class_panel,
        )
        self.label_classes_button.grid(row=8, column=0, sticky="ew", pady=(6, 0))
        self.label_classes_panel = ctk.CTkFrame(
            map_controls, fg_color=("gray86", "gray20"), corner_radius=8)
        self.label_classes_panel.grid(row=9, column=0, sticky="ew", pady=(4, 0))
        self.label_classes_panel.grid_columnconfigure((0, 1), weight=1)
        self._label_class_vars: dict[str, Any] = {}
        for index, key in enumerate(FEATURE_CLASSES):
            row, column = divmod(index, 2)
            cell = ctk.CTkFrame(self.label_classes_panel, fg_color="transparent")
            cell.grid(row=row, column=column, sticky="w", padx=(6, 2), pady=3)
            ctk.CTkLabel(
                cell, text="●", text_color=CLASS_COLORS[key], width=12,
                font=ctk.CTkFont(size=13),
            ).pack(side="left")
            variable = ctk.BooleanVar(value=key in self._label_classes)
            ctk.CTkCheckBox(
                cell, text=tr(self.language, f"label_class_{key}"),
                variable=variable, command=self._change_label_class,
                checkbox_width=17, checkbox_height=17, width=104,
                font=ctk.CTkFont(size=12),
            ).pack(side="left", padx=(0, 2))
            self._label_class_vars[key] = variable
        class_actions = ctk.CTkFrame(self.label_classes_panel, fg_color="transparent")
        class_actions.grid(row=4, column=0, columnspan=2, sticky="ew", padx=6, pady=(4, 2))
        class_actions.grid_columnconfigure((0, 1), weight=1)
        ctk.CTkButton(
            class_actions, text=tr(self.language, "label_classes_all"), height=26,
            fg_color="transparent", border_width=1,
            command=self._select_all_label_classes,
        ).grid(row=0, column=0, sticky="ew", padx=(0, 3))
        ctk.CTkButton(
            class_actions, text=tr(self.language, "label_classes_reset"), height=26,
            fg_color="transparent", border_width=1,
            command=self._reset_label_classes,
        ).grid(row=0, column=1, sticky="ew", padx=(3, 0))
        ctk.CTkLabel(
            self.label_classes_panel, text=tr(self.language, "label_classes_hint"),
            anchor="w", justify="left", wraplength=236,
            font=ctk.CTkFont(size=10), text_color=("#4F6478", "#91B8DA"),
        ).grid(row=5, column=0, columnspan=2, sticky="ew", padx=8, pady=(0, 4))
        self._label_satellites_var = ctk.BooleanVar(value=self._label_satellites)
        ctk.CTkCheckBox(
            self.label_classes_panel, text=tr(self.language, "label_satellites"),
            variable=self._label_satellites_var,
            command=self._change_label_satellites,
            checkbox_width=17, checkbox_height=17,
            font=ctk.CTkFont(size=12),
        ).grid(row=6, column=0, columnspan=2, sticky="w", padx=8, pady=(0, 2))
        self._label_satellite_short_var = ctk.BooleanVar(
            value=self._label_satellite_short)
        ctk.CTkCheckBox(
            self.label_classes_panel, text=tr(self.language, "label_satellite_short"),
            variable=self._label_satellite_short_var,
            command=self._change_label_satellite_short,
            checkbox_width=17, checkbox_height=17,
            font=ctk.CTkFont(size=12),
        ).grid(row=7, column=0, columnspan=2, sticky="w", padx=8, pady=(0, 6))
        self.label_classes_panel.grid_remove()

        search_frame = ctk.CTkFrame(map_controls, fg_color="transparent")
        search_frame.grid(row=10, column=0, sticky="ew", pady=(8, 0))
        search_frame.grid_columnconfigure(0, weight=1)
        self.label_search_entry = ctk.CTkEntry(
            search_frame, placeholder_text=tr(self.language, "label_search_placeholder"),
            height=30,
        )
        self.label_search_entry.grid(row=0, column=0, sticky="ew")
        self.label_search_entry.bind("<KeyPress>", self._on_label_search_key)
        self.label_search_entry.bind("<KeyRelease>", self._on_label_search_key)
        self.label_search_entry.bind("<Return>", self._accept_label_search)
        self.label_search_entry.bind("<KP_Enter>", self._accept_label_search)
        self.label_search_entry.bind("<Escape>", lambda _event: self._clear_label_search())
        ctk.CTkButton(
            search_frame, text=tr(self.language, "label_search_clear"),
            width=46, height=30, fg_color="transparent", border_width=1,
            command=self._clear_label_search,
        ).grid(row=0, column=1, padx=(4, 0))
        self.label_search_results = ctk.CTkFrame(
            map_controls, fg_color=("gray86", "gray20"), corner_radius=8)
        self.label_search_results.grid(row=11, column=0, sticky="ew", pady=(4, 0))
        self.label_search_results.grid_columnconfigure(0, weight=1)
        self.label_search_results.grid_remove()
        self.label_target_bar = ctk.CTkFrame(
            map_controls, fg_color=("gray86", "gray20"), corner_radius=8)
        self.label_target_bar.grid(row=12, column=0, sticky="ew", pady=(4, 0))
        self.label_target_bar.grid_columnconfigure(0, weight=1)
        self.label_target_name = ctk.CTkLabel(
            self.label_target_bar, text="", anchor="w", justify="left", wraplength=156,
            font=ctk.CTkFont(size=12, weight="bold"),
        )
        self.label_target_name.grid(row=0, column=0, sticky="ew", padx=(8, 4), pady=(6, 0))
        self.label_target_meta = ctk.CTkLabel(
            self.label_target_bar, text="", anchor="w", justify="left", wraplength=156,
            font=ctk.CTkFont(size=10), text_color=("#4F6478", "#91B8DA"),
        )
        self.label_target_meta.grid(row=1, column=0, sticky="ew", padx=(8, 4), pady=(0, 6))
        ctk.CTkButton(
            self.label_target_bar, text=tr(self.language, "label_target_clear"),
            width=80, height=28, fg_color="transparent", border_width=1,
            command=self._clear_label_target,
        ).grid(row=0, column=1, rowspan=2, padx=(4, 6), pady=6)
        self.label_target_bar.grid_remove()
        self.canvas.labels_enabled = self._labels_enabled
        self.canvas.label_language = self.language
        self.canvas.label_density = self._label_density
        self.canvas.label_classes = set(self._label_classes)
        self.canvas.label_satellites = self._label_satellites
        self.canvas.label_satellite_short = self._label_satellite_short
        self.canvas.selection_point_mapper = self._map_selection_points
        self.canvas.selection_point_unmapper = self._unmap_selection_points
        self.canvas.selection_angle_changed = self._rotate_selection_pointer
        ctk.CTkLabel(
            sidebar,
            text=tr(self.language, "choose_surface_title"),
            anchor="w",
            font=ctk.CTkFont(size=18, weight="bold"),
        ).grid(row=1, column=0, sticky="ew", padx=22, pady=(0, 3))
        ctk.CTkLabel(
            sidebar, text=tr(self.language, "choose_surface_hint"), anchor="w",
            justify="left", wraplength=272, text_color=("#606872", "#AEB6C0"),
            font=ctk.CTkFont(size=12),
        ).grid(row=2, column=0, sticky="ew", padx=22, pady=(0, 10))

        self.size_value = self._detail_row(sidebar, 3, tr(self.language, "dimensions"))
        self.output_value = self._detail_row(sidebar, 4, tr(self.language, "local_square"))
        self.crop_details = ctk.CTkFrame(sidebar, fg_color="transparent")
        self.crop_details.grid(row=6, column=0, sticky="ew")
        self.crop_details.grid_columnconfigure(0, weight=1)
        self.pixel_value = self._detail_row(self.crop_details, 0, tr(self.language, "pixel_window"))
        self.bounds_value = self._detail_row(self.crop_details, 1, tr(self.language, "bounds"))
        ctk.CTkLabel(
            self.crop_details, text=tr(self.language, "selection_features_title"),
            anchor="w", font=ctk.CTkFont(size=12),
        ).grid(row=2, column=0, sticky="ew", padx=22, pady=(6, 0))
        self.selection_features_label = ctk.CTkLabel(
            self.crop_details, text="", anchor="w", justify="left", wraplength=260,
            font=ctk.CTkFont(size=12),
        )
        self.selection_features_label.grid(row=3, column=0, sticky="ew", padx=22, pady=(2, 8))
        self.crop_details.grid_remove()
        ctk.CTkButton(sidebar, text=tr(self.language, "details"), fg_color="transparent", border_width=1,
                      command=lambda: self._toggle_details(self.crop_details)).grid(row=5, column=0, sticky="ew", padx=22, pady=6)
        self.design_context = ctk.CTkLabel(sidebar, text="", wraplength=260, justify="left")
        self.design_context.grid(row=11, column=0, sticky="ew", padx=22, pady=8)

        ctk.CTkLabel(
            sidebar,
            text=tr(self.language, "square_hint"),
            anchor="w",
            justify="left",
            text_color=("#6A6E75", "#9DA3AA"),
            font=ctk.CTkFont(size=12),
        ).grid(row=7, column=0, sticky="ew", padx=22, pady=(10, 5))
        self.selection_checks = ctk.CTkLabel(
            sidebar,
            text=f"✓ {tr(self.language, 'projection_ready')}\n✓ {tr(self.language, 'terrain_complete')}",
            anchor="w", justify="left", text_color=("#21864F", "#45B979"),
        )
        self.selection_checks.grid(row=8, column=0, sticky="ew", padx=22, pady=(6, 3))
        self.selection_checks.grid_remove()

        self.clear_button = ctk.CTkButton(
            actions,
            text=tr(self.language, "clear_selection"),
            fg_color="transparent",
            border_width=1,
            command=self.canvas.clear_selection,
        )
        self.clear_button.grid(row=9, column=0, sticky="ew", padx=22, pady=(8, 6))
        self.export_button = ctk.CTkButton(
            actions,
            text=tr(self.language, "export"),
            height=38,
            command=self.export_dialog,
            state="disabled",
        )
        self.export_button._is_primary = True
        self.export_button.grid(row=10, column=0, sticky="ew", padx=22, pady=(0, 10))
        self.cancel_button = ctk.CTkButton(
            actions,
            text=tr(self.language, "cancel_task"),
            fg_color="#8D3941",
            hover_color="#733038",
            command=self.cancel_task,
        )
        self.cancel_button._is_destructive = True

        self.after_idle(self._apply_visual_theme)

    def _apply_visual_theme(self) -> None:
        apply_theme(self, "Lunar")
        self._update_step_indicator()

    def _build_step_indicator(self) -> None:
        container = ctk.CTkFrame(self.workflow_header, fg_color="transparent")
        container.grid(row=0, column=1, sticky="e", padx=20, pady=9)
        self.step_buttons = []
        self.step_labels = []
        labels = [tr(self.language, "step_select"), tr(self.language, "step_design"), tr(self.language, "step_print"), tr(self.language, "step_preview")]
        for index, label in enumerate(labels):
            group = ctk.CTkFrame(container, fg_color="transparent")
            group.grid(row=0, column=index * 2, padx=(0, 3), sticky="e")
            button = ctk.CTkButton(
                group, text=str(index + 1), width=25, height=25, corner_radius=13,
                font=ctk.CTkFont(size=12, weight="bold"),
                command=lambda target=index: self._step_requested_index(target),
            )
            button._is_workflow_step = True
            button.grid(row=0, column=0, rowspan=2, padx=(0, 6))
            text = ctk.CTkLabel(group, text=label, font=ctk.CTkFont(size=12), anchor="w", wraplength=95)
            text.grid(row=0, column=1, sticky="sw")
            self.step_buttons.append(button)
            self.step_labels.append(text)
            if index < 3:
                ctk.CTkLabel(
                    container, text="›", font=ctk.CTkFont(size=17),
                    text_color=("#8B929B", "#777F89"),
                ).grid(row=0, column=index * 2 + 1, padx=(4, 7))

    def _update_step_indicator(self) -> None:
        palette = {
            "current": (("#1677D2", "#4C9AFF"), ("#FFFFFF", "#111318"), ("#166DBD", "#79BAFF")),
            "completed": (("#D7E9FA", "#244F73"), ("#166DBD", "#B9DDFF"), ("#3976A9", "#8FBADC")),
            "upcoming": (("#DFE3E8", "#363B43"), ("#646B74", "#AEB6C0"), ("#646B74", "#8F98A3")),
        }
        complete = [self.stl_tab.input_dem is not None, False, self.stl_tab.result_is_current, self.stl_tab.saved_path is not None]
        try:
            self.stl_tab.current_job().validate()
            complete[1] = True
        except (ValueError, OSError):
            pass
        for index in range(4):
            state = "current" if index == self.current_step else "completed" if complete[index] else "upcoming"
            background, number, label = palette[state]
            self.step_buttons[index].configure(
                text="✓" if state == "completed" else str(index + 1),
                fg_color=background, hover_color=background, text_color=number,
            )
            self.step_labels[index].configure(
                text_color=label,
                font=ctk.CTkFont(size=12, weight="bold" if state == "current" else "normal"),
            )

    def _step_requested_index(self, target: int) -> None:
        if self.stl_tab.is_generating:
            self._show_step(2)
            return
        if target > 0 and self.stl_tab.input_dem is None:
            self.flow_status.configure(text=tr(self.language, "select_region_first"))
            return
        if target == 3 and self.stl_tab.generated_stl is None:
            self.flow_status.configure(text=tr(self.language, "viewer_waiting"))
            return
        self._show_step(target)

    def _build_review_page(self) -> None:
        self.review_page.grid_columnconfigure(0, weight=1)
        self.review_page.grid_rowconfigure(0, weight=1)
        shell = ctk.CTkFrame(self.review_page, fg_color="transparent", corner_radius=0)
        shell.grid(row=0, column=0, sticky="nsew")
        shell.grid_columnconfigure(0, weight=1)
        shell.grid_rowconfigure(0, weight=1)
        self.review_canvas = ctk.CTkCanvas(shell, background="#101216", highlightthickness=0)
        self.review_canvas.grid(row=0, column=0, sticky="nsew")
        self.review_canvas.bind("<Configure>", lambda _event: self._render_review_preview())
        inspector = ctk.CTkFrame(shell, width=430, corner_radius=0)
        inspector.grid(row=0, column=1, sticky="nsew")
        inspector.grid_propagate(False)
        inspector.grid_columnconfigure(0, weight=1)
        inspector.grid_rowconfigure(0, weight=1)
        frame = ctk.CTkScrollableFrame(inspector, corner_radius=0)
        frame.grid(row=0, column=0, sticky="nsew")
        frame.grid_columnconfigure(0, weight=1)
        frame.grid_columnconfigure(1, weight=1)
        ctk.CTkLabel(frame, text=tr(self.language, "review_title"), font=ctk.CTkFont(size=22, weight="bold"), anchor="w", wraplength=370).grid(row=0, column=0, columnspan=2, sticky="ew", padx=18, pady=(20, 2))
        ctk.CTkLabel(frame, text=tr(self.language, "review_intro"), anchor="w", justify="left", wraplength=370, text_color=("#606872", "#AEB6C0")).grid(row=1, column=0, columnspan=2, sticky="ew", padx=18, pady=(4, 12))
        self.review_values = {}
        for index, key in enumerate(("review_dem", "review_model", "review_relief", "review_base", "review_logo")):
            self.review_values[key] = self._review_row(frame, 2 + index // 2, index % 2, tr(self.language, key))
        action = ctk.CTkFrame(inspector, fg_color="transparent")
        action.grid(row=1, column=0, sticky="ew", padx=18, pady=(10, 16))
        action.grid_columnconfigure(0, weight=1)
        self.review_readiness = ctk.CTkLabel(action, text="", anchor="w", wraplength=370, justify="left", font=ctk.CTkFont(size=14, weight="bold"))
        self.review_readiness.grid(row=0, column=0, sticky="ew", pady=(0, 7))
        self.review_progress = ctk.CTkProgressBar(action, height=8)
        self.review_progress.set(0)
        self.review_progress.grid(row=1, column=0, sticky="ew", pady=(0, 7))
        self.review_log = ctk.CTkLabel(frame, text="", anchor="w", justify="left", wraplength=370)
        self.review_log.grid(row=6, column=0, columnspan=2, sticky="ew", padx=18, pady=8)
        self.review_generate = ctk.CTkButton(action, text=tr(self.language, "generate_now"), height=44, command=self.stl_tab.generate_stl)
        self.review_generate._is_primary = True
        self.review_generate.grid(row=3, column=0, sticky="ew")
        self.review_cancel = ctk.CTkButton(action, text=tr(self.language, "cancel_generation"), height=38,
                                          command=self.stl_tab.cancel_generation)
        self.review_cancel._is_destructive = True
        self.review_cancel.grid(row=4, column=0, sticky="ew", pady=(8, 0))
        self.review_cancel.grid_remove()

    def _review_row(self, parent, row: int, column: int, title: str):
        group = ctk.CTkFrame(parent, fg_color="transparent")
        group.grid(row=row, column=column, sticky="ew", padx=(18, 7) if column == 0 else (7, 18), pady=6)
        ctk.CTkLabel(group, text=title, anchor="w", font=ctk.CTkFont(size=12), text_color=("#68707A", "#AAB2BD")).pack(fill="x")
        value = ctk.CTkLabel(group, text="—", anchor="w", justify="left", wraplength=175)
        value.pack(fill="x", pady=(2, 0))
        return value

    def _build_viewer_page(self) -> None:
        self.viewer_page.grid_columnconfigure(0, weight=1)
        self.viewer_page.grid_rowconfigure(0, weight=1)
        shell = ctk.CTkFrame(self.viewer_page, fg_color="transparent", corner_radius=0)
        shell.grid(row=0, column=0, sticky="nsew")
        shell.grid_columnconfigure(0, weight=1)
        shell.grid_rowconfigure(0, weight=1)
        self.stl_viewer = StlViewer(shell, status_callback=self._viewer_render_status)
        self.stl_viewer.grid(row=0, column=0, sticky="nsew")
        inspector = ctk.CTkFrame(shell, width=330, corner_radius=0)
        inspector.grid(row=0, column=1, sticky="nsew")
        inspector.grid_propagate(False)
        inspector.grid_columnconfigure(0, weight=1)
        inspector.grid_rowconfigure(0, weight=1)
        panel = ctk.CTkScrollableFrame(inspector, corner_radius=0)
        panel.grid(row=0, column=0, sticky="nsew")
        panel.grid_columnconfigure(0, weight=1)
        ctk.CTkLabel(
            panel, text=tr(self.language, "viewer_title"),
            font=ctk.CTkFont(size=22, weight="bold"), anchor="w",
        ).grid(row=0, column=0, sticky="ew", padx=22, pady=(26, 4))
        ctk.CTkLabel(
            panel, text=tr(self.language, "viewer_intro"), anchor="w", justify="left",
            wraplength=286, text_color=("#606872", "#AEB6C0"),
        ).grid(row=1, column=0, sticky="ew", padx=22, pady=(0, 7))
        ctk.CTkLabel(
            panel, text=tr(self.language, "viewer_accuracy_notice"), anchor="w", justify="left",
            wraplength=286, text_color=("#B66A16", "#F0A34A"),
            font=ctk.CTkFont(size=12, weight="bold"),
        ).grid(row=2, column=0, sticky="ew", padx=22, pady=(0, 18))
        self.viewer_status = ctk.CTkLabel(
            panel, text=tr(self.language, "viewer_waiting"), anchor="w", justify="left",
            wraplength=286,
        )
        self.viewer_status.grid(row=3, column=0, sticky="ew", padx=22, pady=(0, 16))
        self.result_notice = ctk.CTkLabel(panel, text="", wraplength=270, justify="left", anchor="w")
        self.result_notice.grid(row=6, column=0, sticky="ew", padx=22, pady=10)
        self.result_details = ctk.CTkFrame(panel, fg_color="transparent")
        self.result_details.grid(row=8, column=0, sticky="ew", padx=22, pady=8)
        self.result_details.grid_columnconfigure(0, weight=1)
        self.result_details_text = ctk.CTkLabel(self.result_details, text="", wraplength=260, justify="left", anchor="w")
        self.result_details_text.grid(row=0, column=0, sticky="ew")
        self.result_details.grid_remove()
        ctk.CTkButton(panel, text=tr(self.language, "details"), fg_color="transparent", border_width=1,
                      command=lambda: self._toggle_details(self.result_details)).grid(row=7, column=0, sticky="ew", padx=22, pady=6)
        views = ctk.CTkFrame(panel, fg_color="transparent")
        views.grid(row=4, column=0, sticky="ew", padx=22, pady=6)
        views.grid_columnconfigure((0, 1), weight=1)
        ctk.CTkButton(
            views, text=tr(self.language, "reset_view"), fg_color="transparent",
            border_width=1, command=self.stl_viewer.reset_view,
        ).grid(row=0, column=0, sticky="ew", padx=(0, 4))
        ctk.CTkButton(
            views, text=tr(self.language, "top_view"), fg_color="transparent",
            border_width=1, command=self.stl_viewer.set_top_view,
        ).grid(row=0, column=1, sticky="ew", padx=(4, 0))
        self.true_preview_button = ctk.CTkButton(
            views, text=tr(self.language, "true_preview"),
            height=38, command=self.stl_viewer.request_full_render,
        )
        self.true_preview_button.grid(row=1, column=0, columnspan=2, sticky="ew", pady=(9, 0))
        guidance = ctk.CTkFrame(panel, corner_radius=10, fg_color=("#E9EDF1", "#292F36"))
        guidance.grid(row=5, column=0, sticky="ew", padx=22, pady=(12, 4))
        ctk.CTkLabel(
            guidance, text=tr(self.language, "print_guidance_title"),
            font=ctk.CTkFont(size=13, weight="bold"), anchor="w",
        ).pack(fill="x", padx=12, pady=(10, 3))
        self.print_guidance = ctk.CTkLabel(
            guidance, text=tr(self.language, "print_guidance_waiting"),
            anchor="w", justify="left", wraplength=260,
            text_color=("#4E5863", "#B7C0C9"),
        )
        self.print_guidance.pack(fill="x", padx=12, pady=(0, 10))
        actions = ctk.CTkFrame(inspector, fg_color="transparent")
        actions.grid(row=1, column=0, sticky="ew", padx=22, pady=(10, 12))
        actions.grid_columnconfigure(0, weight=1)
        self.save_stl_button = ctk.CTkButton(
            actions, text=tr(self.language, "save_stl"), height=44,
            state="disabled", command=self._save_generated_stl,
        )
        self.save_stl_button._is_primary = True
        self.save_stl_button.grid(row=0, column=0, sticky="ew", pady=(0, 6))
        self.open_bambu_button = ctk.CTkButton(
            actions, text=tr(self.language, "save_open_bambu"), height=44,
            state="disabled",
            command=lambda: self._save_generated_stl(open_bambu=True),
        )
        self.open_bambu_button.configure(fg_color="transparent", border_width=1)
        self.open_bambu_button.grid(row=1, column=0, sticky="ew")

    def _viewer_render_status(self, state: str) -> None:
        if state == "loading":
            self.viewer_status.configure(text=tr(self.language, "preview_loading"))
            self.true_preview_button.configure(state="disabled")
        elif state == "load_error":
            self.viewer_status.configure(text=tr(self.language, "preview_failed"))
            self.true_preview_button.configure(state="disabled")
            self._viewer_loaded_path = None
        elif state == "rendering":
            self.true_preview_button.configure(state="disabled", text=tr(self.language, "true_preview_rendering"))
            self.viewer_status.configure(text=tr(self.language, "true_preview_rendering"))
        elif state == "full":
            self.true_preview_button.configure(state="normal", text=tr(self.language, "true_preview"))
            self.viewer_status.configure(text=tr(self.language, "true_preview_ready"))
        elif state == "error":
            self.true_preview_button.configure(state="normal", text=tr(self.language, "true_preview"))
            self.viewer_status.configure(text=tr(self.language, "true_preview_error"))
        elif state == "preview":
            self.true_preview_button.configure(state="normal", text=tr(self.language, "true_preview"))
            self.viewer_status.configure(text=tr(self.language, "viewer_ready"))

    def _load_generated_stl(self) -> None:
        path = self.stl_tab.generated_stl
        if path is None or not path.is_file():
            self.viewer_status.configure(text=tr(self.language, "viewer_waiting"))
            self.open_bambu_button.configure(state="disabled")
            self.save_stl_button.configure(state="disabled")
            self.print_guidance.configure(text=tr(self.language, "print_guidance_waiting"))
            return
        try:
            preview_paths = [path]
            companion = path.with_name(f"{path.stem}_logo_insert.stl")
            if companion.is_file():
                preview_paths.append(companion)
            changed = self._viewer_loaded_path != path
            if changed:
                self._viewer_loaded_path = path
                self.stl_viewer.load(preview_paths)
            shown = " + ".join(item.name for item in preview_paths)
            if not changed:
                self.viewer_status.configure(text=f"✓ {tr(self.language, 'viewer_ready')}\n{shown}")
            self._update_result_notice()
            self.open_bambu_button.configure(state="normal")
            self.save_stl_button.configure(state="normal")
            guide = guidance_for(self.stl_tab.result_job or self.stl_tab.current_job())
            text = tr(self.language, "print_guidance_body").format(
                layer=guide.layer_height, infill=guide.infill,
                supports=tr(self.language, "supports_not_needed"),
            )
            if guide.caution:
                text += "\n" + tr(self.language, f"print_caution_{guide.caution}")
            self.print_guidance.configure(text=text)
        except Exception as error:
            self.viewer_status.configure(text=str(error))
            self.open_bambu_button.configure(state="disabled")
            self.save_stl_button.configure(state="disabled")

    def _save_generated_stl(self, open_bambu: bool = False, *, quiet: bool = False) -> bool:
        source = self.stl_tab.generated_stl
        if source is None or not source.is_file():
            return False
        chosen = filedialog.asksaveasfilename(
            title=tr(self.language, "save_stl"),
            initialdir=self.stl_tab.preferences.get("last_output_dir") or None,
            defaultextension=".stl", initialfile=source.name,
            filetypes=[("STL", "*.stl")],
        )
        if not chosen:
            return False
        target = Path(chosen).resolve()
        try:
            if source.resolve() != target:
                shutil.copy2(source, target)
            saved_paths = [target]
            # Modular Logo jobs produce a companion STL next to the temporary
            # terrain STL. Copy it beside the user-selected terrain output so
            # both printable parts are delivered together.
            companion = source.with_name(f"{source.stem}_logo_insert.stl")
            if companion.is_file():
                saved_companion = target.with_name(f"{target.stem}_logo_insert.stl")
                if companion.resolve() != saved_companion:
                    shutil.copy2(companion, saved_companion)
                saved_paths.append(saved_companion)
            report = source.with_suffix(".json")
            if report.is_file():
                if report.resolve() != target.with_suffix(".json"):
                    shutil.copy2(report, target.with_suffix(".json"))
            self.stl_tab._save_preferences(last_output_dir=str(target.parent))
            self.stl_tab.saved_path = target
        except OSError as error:
            messagebox.showerror(tr(self.language, "stl_failed_title"), str(error))
            return False
        if hasattr(self, "result_notice"):
            self._update_result_notice()
            self._update_step_indicator()
        if quiet:
            return True
        if open_bambu:
            app_path = find_bambu_studio()
            if app_path is None:
                messagebox.showwarning(
                    tr(self.language, "bambu_not_found_title"),
                    tr(self.language, "bambu_not_found_message").format(path=target),
                )
                return True
            try:
                open_targets = [str(path) for path in saved_paths]
                subprocess.Popen(["open", "-a", str(app_path), *open_targets])
            except OSError as error:
                messagebox.showerror(tr(self.language, "bambu_open_failed"), str(error))
            return True
        show_file = messagebox.askyesno(
            tr(self.language, "save_complete"),
            tr(self.language, "save_complete_message").format(
                path="\n".join(str(path) for path in saved_paths)
            ),
        )
        if show_file:
            subprocess.run(["open", "-R", str(target)], check=False)

        return True

    def _render_review_preview(self) -> None:
        path = getattr(self.stl_tab, "combined_preview", None)
        if path is None or not Path(path).is_file() or not hasattr(self, "review_canvas"):
            return
        with Image.open(path) as source:
            image = source.convert("RGB")
        width = max(1, self.review_canvas.winfo_width())
        height = max(1, self.review_canvas.winfo_height())
        image.thumbnail((max(1, width - 48), max(1, height - 48)), Image.Resampling.LANCZOS)
        self._review_photo = ImageTk.PhotoImage(image)
        self.review_canvas.delete("all")
        self.review_canvas.create_image(width / 2, height / 2, image=self._review_photo)

    def _stl_event(self, kind: str, payload: object) -> None:
        if not hasattr(self, "review_log"):
            return
        if kind == "design_changed":
            self._update_result_notice()
            if hasattr(self, "design_context") and self.stl_tab.input_dem:
                self.design_context.configure(text=tr(self.language, "current_design").format(name=self.stl_tab.input_dem.name))
            self._update_step_indicator()
            return
        if kind == "generation_progress":
            data = payload if isinstance(payload, dict) else {}
            self.review_progress.set(float(data.get("value", 0)))
            self.review_log.configure(text=str(data.get("message", "")))
            self.review_generate.configure(state="disabled")
            self.review_readiness.configure(text=tr(self.language, "busy_generation"))
            self.review_cancel.grid()
            self.review_cancel.configure(state="normal")
            self._sync_generation_navigation()
        elif kind == "generation_cancelling":
            self.review_cancel.configure(state="disabled")
            self.review_readiness.configure(text=str(payload))
        elif kind == "generation_result":
            self.review_progress.set(1)
            data = payload if isinstance(payload, dict) else {}
            validation = data.get("validation", {})
            dimensions = validation.get("dimensions_mm", [])
            summary = "\n".join([
                tr(self.language, "result_unsaved"),
                f"{tr(self.language, 'size')}: {' × '.join(str(v) for v in dimensions)} mm",
                f"{tr(self.language, 'watertight')}: {tr(self.language, 'yes' if validation.get('watertight') else 'no')}",
                f"{tr(self.language, 'triangles')}: {validation.get('triangle_count', data.get('triangle_count', '—'))}",
                str(data.get("output", "")),
            ])
            self.review_log.configure(text=summary)
            self.result_details_text.configure(text=summary)
            self.review_cancel.grid_remove()
            self._sync_generation_navigation()
            self._refresh_review()
            self._show_step(3)
        elif kind in ("generation_error", "generation_cancelled", "validation_error"):
            self.review_progress.set(0)
            self.review_log.configure(text=str(payload))
            self.review_cancel.grid_remove()
            self._sync_generation_navigation()
            self._refresh_review()

    def _sync_generation_navigation(self) -> None:
        busy = self.stl_tab.is_generating or self._closing
        state = "disabled" if busy else "normal"
        self.back_button.configure(state=state)
        self.home_button.configure(state=state)
        for button in self.step_buttons:
            button.configure(state=state)
        self.open_button.configure(state="disabled" if busy or self._busy_kind else "normal")
        self.cache_button.configure(state="disabled" if busy or self._busy_kind else "normal")
        self._update_export_state()

    def _update_result_notice(self) -> None:
        if not hasattr(self, "result_notice"):
            return
        tab = self.stl_tab
        if tab.generated_stl is None:
            self.result_notice.configure(text="")
            return
        text = tr(self.language, "result_saved").format(path=tab.saved_path) if tab.saved_path else tr(self.language, "result_unsaved")
        if not tab.result_is_current:
            text += "\n" + tr(self.language, "result_stale")
        self.result_notice.configure(text=text)

    @staticmethod
    def _toggle_details(frame) -> None:
        frame.grid_remove() if frame.winfo_manager() else frame.grid()

    def _step_requested(self, value: str) -> None:
        steps = [tr(self.language, "step_select"), tr(self.language, "step_design"), tr(self.language, "step_print"), tr(self.language, "step_preview")]
        target = steps.index(value)
        if target > 0 and self.stl_tab.input_dem is None:
            self.flow_status.configure(text=tr(self.language, "select_region_first"))
            return
        self._show_step(target)

    def _show_step(self, step: int) -> None:
        if self._busy_kind and step != 0:
            return
        if self.stl_tab.is_generating and step != 2:
            return
        self.current_step = step
        pages = [tr(self.language, "crop_tab"), tr(self.language, "stl_tab"), tr(self.language, "step_print"), tr(self.language, "step_preview")]
        # Avoid CTkTabview's delayed hide callback hiding a newly selected page
        # when users navigate rapidly. All page visibility changes are synchronous.
        self.tabs._current_name = pages[step]
        self.tabs._segmented_button.set(pages[step])
        self.tabs._grid_forget_all_tabs(exclude_name=pages[step])
        self.tabs._set_grid_current_tab()
        self._update_step_indicator()
        if step == 0:
            self.back_button.grid_remove()
            self.home_button.pack_forget()
        else:
            self.back_button.grid()
            self.back_button.configure(state="normal")
            if not self.home_button.winfo_manager():
                self.home_button.pack(side="left", padx=(14, 0))
        status_keys = ("select_dem_status", "design_hint", "review_intro", "viewer_intro")
        self.flow_status.configure(text=tr(self.language, status_keys[step]))
        self._sync_global_progress_visibility()
        if step == 2:
            self._refresh_review()
        elif step == 3:
            self._load_generated_stl()

    def _sync_global_progress_visibility(self) -> None:
        if show_global_progress(self.current_step, self._busy_kind is not None):
            self.progress.grid()
        else:
            self.progress.grid_remove()

    def _go_back(self) -> None:
        if self.current_step > 0 and not self.stl_tab.is_generating:
            self._show_step(self.current_step - 1)

    def _refresh_review(self) -> None:
        if self.stl_tab.is_generating:
            self.review_generate.configure(state="disabled")
            self.review_readiness.configure(text=tr(self.language, "cancelling" if self.stl_tab.generation_state == "cancelling" else "busy_generation"))
            return
        error_text = ""
        ready = self.stl_tab.input_dem is not None
        values = {}
        if ready:
            try:
                job = self.stl_tab.validated_job()
                values = {
                    "review_dem": Path(job.input_dem).name,
                    "review_model": f"{job.model_size_mm:g} × {job.height_mm:g} mm · {tr(self.language, 'shape_'+job.footprint)} · {job.selection_rotation_deg:.1f}°",
                    "review_relief": f"{job.relief_height_mm:g} mm",
                    "review_base": f"{job.base_thickness_mm:g} mm",
                    "review_logo": (
                        f"{Path(job.logo_png).name} · {tr(self.language, 'review_logo_module')}"
                        if job.logo_png and job.logo_modular
                        else (
                            f"{Path(job.logo_png).name} · "
                            f"{tr(self.language, 'follow' if job.logo_follow_terrain else 'flat')}"
                            if job.logo_png else tr(self.language, "no_logo")
                        )
                    ),
                }
            except Exception as error:
                ready = False
                error_text = str(error)
        for key, label in self.review_values.items():
            label.configure(text=values.get(key, "—"))
        self._render_review_preview()
        self.review_readiness.configure(text=("✓ " if ready else "") + tr(self.language, "review_ready" if ready else "review_not_ready"))
        self.review_generate.configure(state="normal" if ready and not self._closing else "disabled")
        if error_text:
            self.review_readiness.configure(text=error_text, text_color=("#B42318", "#FF8A80"))
        else:
            self.review_readiness.configure(text_color=("#1D1F23", "#F2F3F5"))

    def _store_preference(self, **updates: Any) -> None:
        self.preferences = load_preferences()
        self.preferences.update(updates)
        try:
            save_preferences(self.preferences)
        except OSError:
            pass

    def _toggle_feature_labels(self) -> None:
        enabled = bool(self.labels_switch.get())
        self._labels_enabled = enabled
        self.canvas.set_labels_enabled(enabled)
        self._store_preference(lunar_labels_enabled=enabled)

    def _change_label_density(self, value: str) -> None:
        key = self._density_values.get(value)
        if key is None or key == self._label_density:
            return
        self._label_density = key
        self.canvas.set_label_density(key)
        self._store_preference(lunar_label_density=key)

    def _classes_toggle_text(self, expanded: bool) -> str:
        return f"{tr(self.language, 'label_classes_toggle')} {'▴' if expanded else '▾'}"

    def _toggle_class_panel(self) -> None:
        self._label_classes_visible = not self._label_classes_visible
        if self._label_classes_visible:
            self.label_classes_panel.grid()
        else:
            self.label_classes_panel.grid_remove()
        self.label_classes_button.configure(
            text=self._classes_toggle_text(self._label_classes_visible))

    def _change_label_class(self) -> None:
        selected = {
            key for key, variable in self._label_class_vars.items() if variable.get()
        }
        self._apply_label_classes(selected, save=True)

    def _apply_label_classes(self, selected: set[str], *, save: bool) -> None:
        self._label_classes = set(selected)
        self.canvas.set_label_classes(self._label_classes)
        if save:
            self._store_preference(
                lunar_label_classes=[k for k in FEATURE_CLASSES if k in self._label_classes])

    def _select_all_label_classes(self) -> None:
        for variable in self._label_class_vars.values():
            variable.set(True)
        self._apply_label_classes(set(FEATURE_CLASSES), save=True)

    def _reset_label_classes(self) -> None:
        for key, variable in self._label_class_vars.items():
            variable.set(key in DEFAULT_CLASSES)
        self._apply_label_classes(set(DEFAULT_CLASSES), save=True)

    def _change_label_satellites(self) -> None:
        enabled = bool(self._label_satellites_var.get())
        self._label_satellites = enabled
        self.canvas.set_label_satellites(enabled)
        self._store_preference(lunar_label_satellites=enabled)

    def _change_label_satellite_short(self) -> None:
        short = bool(self._label_satellite_short_var.get())
        self._label_satellite_short = short
        self.canvas.set_label_satellite_short(short)
        self._store_preference(lunar_label_satellite_short=short)

    def _poll_label_search(self) -> None:
        """Catch IME/paste updates that do not deliver Tk Key events."""
        if self._closing:
            return
        try:
            current = self.label_search_entry.get()
        except Exception:
            current = self._label_search_last
        if current != self._label_search_last:
            self._label_search_last = current
            self._on_label_search_key()
        self.after(250, self._poll_label_search)

    def _on_label_search_key(self, event=None) -> None:
        if event is not None and event.keysym in ("Return", "Escape", "Up", "Down"):
            return
        if self._search_after_id is not None:
            try:
                self.after_cancel(self._search_after_id)
            except Exception:
                pass
        self._search_after_id = self.after(150, self._run_label_search)

    def _run_label_search(self) -> None:
        self._search_after_id = None
        query = self.label_search_entry.get().strip()
        if not query:
            self._label_search_matches = []
            self._hide_label_search_results()
            return
        matches = search_catalogue(query, self.language, limit=6)
        self._label_search_matches = matches
        for child in self.label_search_results.winfo_children():
            child.destroy()
        if not matches:
            ctk.CTkLabel(
                self.label_search_results,
                text=tr(self.language, "label_search_empty"),
                anchor="w", font=ctk.CTkFont(size=12),
            ).grid(row=0, column=0, sticky="ew", padx=8, pady=6)
        else:
            for row, feature in enumerate(matches):
                text = (
                    f"{feature_full_name(feature, self.language)}\n"
                    f"{class_label(feature, self.language)} · "
                    f"{feature.diameter_km:.4g} km"
                )
                ctk.CTkButton(
                    self.label_search_results, text=text, height=42, anchor="w",
                    fg_color="transparent", hover_color=("gray78", "gray28"),
                    text_color=("#1D1F23", "#F2F3F5"),
                    font=ctk.CTkFont(size=12), corner_radius=6,
                    command=lambda item=feature: self._select_search_result(item),
                ).grid(row=row, column=0, sticky="ew", padx=3, pady=1)
        self.label_search_results.grid()
        self.after_idle(lambda: self._scroll_into_view(self.label_search_results))

    def _scroll_into_view(self, widget) -> None:
        """Keep search results/target bar visible inside the scrollable sidebar."""
        try:
            canvas = self._sidebar._parent_canvas
            self.update_idletasks()
            bottom = widget.winfo_rooty() - canvas.winfo_rooty() + widget.winfo_height()
            overflow = bottom - canvas.winfo_height() + 12
            if overflow <= 0:
                return
            top, _bottom = canvas.yview()
            content_height = max(1, self._sidebar.winfo_height())
            canvas.yview_moveto(min(1.0, top + overflow / content_height))
        except Exception:
            pass

    def _hide_label_search_results(self) -> None:
        if hasattr(self, "label_search_results"):
            self.label_search_results.grid_remove()

    def _accept_label_search(self, event=None):
        if self._label_search_matches:
            self._select_search_result(self._label_search_matches[0])
        return "break"

    def _select_search_result(self, feature) -> None:
        self._hide_label_search_results()
        self._label_search_matches = []
        self.label_search_entry.delete(0, "end")
        self._label_search_last = ""
        self.canvas.set_search_target(feature)
        if not self.canvas.focus_feature(feature):
            self._set_status(tr(self.language, "label_search_not_in_dem"))
        self._show_label_target(feature)

    def _show_label_target(self, feature) -> None:
        self.label_target_name.configure(
            text=feature_full_name(feature, self.language))
        self.label_target_meta.configure(
            text=tr(self.language, "label_target_meta").format(
                klass=class_label(feature, self.language),
                diameter=f"{feature.diameter_km:.4g}",
                coordinates=format_coordinates(feature.lon, feature.lat),
            )
        )
        self.label_target_bar.grid()
        self.after_idle(lambda: self._scroll_into_view(self.label_target_bar))

    def _clear_label_target(self) -> None:
        self.canvas.set_search_target(None)
        self.label_target_bar.grid_remove()

    def _clear_label_search(self) -> None:
        if self._search_after_id is not None:
            try:
                self.after_cancel(self._search_after_id)
            except Exception:
                pass
            self._search_after_id = None
        self._label_search_matches = []
        self._label_search_last = ""
        self.label_search_entry.delete(0, "end")
        self._hide_label_search_results()
        self._clear_label_target()

    def _change_language(self, value: str) -> None:
        language = "zh" if value == "中文" else "en"
        self.preferences = load_preferences()
        if language == self.preferences.get("language"):
            return
        self.preferences["language"] = language
        try:
            save_preferences(self.preferences)
        except OSError:
            pass
        messagebox.showinfo(tr(language, "language_restart_title"), tr(language, "language_restart"))
        self.language_var.set("中文" if self.language == "zh" else "English")

    def _save_welcome_preferences(self, language: str, show_at_launch: bool) -> None:
        self.preferences = load_preferences()
        self.preferences["language"] = language
        self.preferences["show_welcome"] = show_at_launch
        try:
            save_preferences(self.preferences)
        except OSError:
            return

    def show_welcome(self) -> None:
        if self._welcome_window is not None and self._welcome_window.winfo_exists():
            self._welcome_window.lift()
            return
        icon = Path(__file__).parents[1] / "assets" / "app-icon-1024.png"
        self._welcome_window = WelcomeWindow(
            self, language=str(self.preferences.get("language", self.language)),
            icon_path=icon, show_at_launch=bool(self.preferences.get("show_welcome", True)),
            preference_callback=self._save_welcome_preferences,
            open_dem_callback=self.open_dem_dialog,
        )

    def _cache_paths(self) -> tuple[Path, ...]:
        return cache_paths_for_sources([self.source_path, self.stl_tab.input_dem])

    def show_cache_manager(self) -> None:
        paths = self._cache_paths()
        if not paths:
            messagebox.showinfo(tr(self.language, "cache"), tr(self.language, "cache_empty"))
            return
        summary = summarize_caches(paths)
        locations = "\n".join(str(path) for path in paths)
        clear = messagebox.askyesno(
            tr(self.language, "cache"),
            tr(self.language, "cache_prompt").format(count=summary.file_count, size=format_bytes(summary.size_bytes), paths=locations),
            icon="warning",
        )
        if clear:
            clear_caches(paths)
            self._set_status(tr(self.language, "cache_cleared"))
            messagebox.showinfo(tr(self.language, "cache"), tr(self.language, "cache_cleared"))

    def _detail_row(self, parent: ctk.CTkFrame, row: int, title: str) -> ctk.CTkLabel:
        frame = ctk.CTkFrame(parent, fg_color="transparent")
        frame.grid(row=row, column=0, sticky="ew", padx=22, pady=7)
        frame.grid_columnconfigure(0, weight=1)
        ctk.CTkLabel(
            frame,
            text=title,
            anchor="w",
            text_color=("#686C73", "#A2A7AE"),
            font=ctk.CTkFont(size=12),
        ).grid(row=0, column=0, sticky="ew")
        value = ctk.CTkLabel(frame, text="—", anchor="w", justify="left")
        value.grid(row=1, column=0, sticky="ew", pady=(2, 0))
        return value

    def _bind_shortcuts(self) -> None:
        self.bind("<Command-o>", lambda _event: self.open_dem_dialog())
        self.bind("<Command-e>", lambda _event: self.export_dialog())
        self.bind("<Command-s>", lambda _event: self._save_generated_stl())
        self.bind("<Command-q>", lambda _event: self._on_close())

    def open_dem_dialog(self) -> None:
        if self._busy_kind or self.stl_tab.is_generating:
            return
        chosen = filedialog.askopenfilename(
            title=tr(self.language, "open_dem"),
            initialdir=self.stl_tab.preferences.get("last_input_dir") or None,
            filetypes=[("GeoTIFF", "*.tif *.tiff"), ("All files", "*.*")],
        )
        if chosen:
            self.load_dem(Path(chosen))

    def load_dem(self, source: Path) -> None:
        if self._busy_kind or self.stl_tab.is_generating:
            return
        source = source.expanduser().resolve()
        self.source_path = source
        self.preview = None
        self.selection_summary = None
        self.canvas.clear_basemap()
        self.canvas.clear_selection()
        if hasattr(self, "label_target_bar"):
            self._clear_label_target()
            self._hide_label_search_results()
        self.basemap_status.configure(text=tr(self.language, "basemap_hint"))
        self.file_label.configure(text=source.name)
        self.selection_checks.grid_remove()
        self._show_step(0)
        self._set_busy("preview", tr(self.language, "preparing_dem_preview"))
        self._start_worker(self._preview_worker, source)

    def _preview_worker(self, source: Path) -> None:
        try:
            result = create_or_load_preview(
                source,
                progress=lambda value, message: self._messages.put(
                    ("progress", (value, message))
                ),
                cancel_check=self._cancel_event.is_set,
            )
            self._messages.put(("preview_done", result))
        except OperationCancelled:
            self._messages.put(("cancelled", tr(self.language, "preview_cancelled")))
        except Exception as error:
            self._messages.put(("error", (tr(self.language, "open_failed"), str(error))))

    def _selection_changed(self, selection: ImageSelection | None) -> None:
        if selection is None or self.preview is None:
            self.selection_summary = None
            self._clear_details()
            if hasattr(self, "selection_features_label"):
                self.selection_features_label.configure(text="")
            self._update_export_state()
            return
        try:
            summary = summarize_selection(
                selection,
                self.preview.width,
                self.preview.height,
                self.preview.dem,
            )
        except ValueError:
            self.selection_summary = None
            self._clear_details()
            if hasattr(self, "selection_features_label"):
                self.selection_features_label.configure(text="")
            self._update_export_state()
            return
        self.selection_summary = summary
        window = summary.window
        self.pixel_value.configure(text=tr(self.language, "pixel_summary").format(
            col=window.col_off, row=window.row_off, width=window.width, height=window.height))
        self.size_value.configure(text=tr(self.language, "size_summary").format(
            width=summary.true_width_km, height=summary.true_height_km))
        left, bottom, right, top = summary.projected_bounds
        self.bounds_value.configure(text=tr(self.language, "bounds_summary").format(
            left=left, bottom=bottom, right=right, top=top))
        try:
            spec = self._region_spec(selection)
            self.size_value.configure(text=tr(self.language, "size_summary").format(width=spec.width_metres/1000, height=spec.height_metres/1000))
            self.output_value.configure(text=f"{tr(self.language, 'shape_'+spec.shape)} · {spec.rotation_deg:.1f}°\n"
                f"{spec.center_latitude:.3f}° N · {spec.center_longitude:.3f}° E")
        except ValueError as error:
            self.selection_summary = None
            self.selection_settings_status.configure(text=str(error))
        if hasattr(self, "selection_features_label"):
            self._update_selection_features(selection)
        self._update_export_state()

    def _update_selection_features(self, selection) -> None:
        if selection is None or self.preview is None or self.selection_summary is None:
            self.selection_features_label.configure(text="")
            return
        projected = self.canvas.ensure_lunar_projection()
        if not projected:
            self.selection_features_label.configure(
                text=tr(self.language, "selection_features_none"))
            return
        try:
            result = features_in_selection(
                projected, selection, shape=self._shape, limit=6)
        except Exception:
            self.selection_features_label.configure(text="")
            return
        if not result.total:
            text = tr(self.language, "selection_features_none")
        else:
            lines = [
                f"• {label_text(feature, self.language)} · "
                f"{class_label(feature, self.language)} · "
                f"{feature.diameter_km:.4g} km"
                for feature in result.features
            ]
            if result.total > len(result.features):
                lines.append(tr(self.language, "selection_features_more").format(
                    count=result.total - len(result.features)))
            text = "\n".join(lines)
        self.selection_features_label.configure(text=text)

    def _region_spec(self, selection=None):
        if self.preview is None or (selection or self.canvas.selection) is None:
            raise ValueError("No selection")
        return region_from_selection(selection or self.canvas.selection, self.preview, self._shape,
            self._selection_angle, shape_aspect(self._shape, self._rectangle_ratio))

    def _map_selection_points(self, selection, points):
        if self.preview is None or selection.width <= 0 or selection.height <= 0:
            return points
        spec = self._region_spec(selection)
        local = [(float(x-selection.left)/selection.width*spec.width_metres,
                  float(selection.bottom-y)/selection.height*spec.height_metres) for x, y in points]
        return map_points(spec, self.preview, local)

    def _unmap_selection_points(self, selection, points):
        if self.preview is None:
            return points
        spec = self._region_spec(selection)
        local = unmap_points(spec, self.preview, points)
        return [(selection.left+x/spec.width_metres*selection.width,
                 selection.bottom-y/spec.height_metres*selection.height) for x, y in local]

    def _change_selection_shape(self, value):
        if self._busy_kind or self.stl_tab.is_generating:
            self.shape_switch.set(tr(self.language, "shape_"+self._shape))
            return
        self._shape = next(key for key in SHAPES if tr(self.language, "shape_"+key) == value)
        self.ratio_entry.configure(state="normal" if self._shape == "rectangle" else "disabled")
        self._apply_selection_settings()

    def _apply_selection_settings(self, _event=None):
        if self._busy_kind or self.stl_tab.is_generating:
            return
        try:
            angle = float(self.selection_angle_entry.get())
            ratio = float(self.ratio_entry.get()) if self._shape == "rectangle" else self._rectangle_ratio
            if not math.isfinite(angle) or not math.isfinite(ratio) or not .1 <= ratio <= 10:
                raise ValueError()
        except ValueError:
            self._selection_settings_valid = False
            self.selection_settings_status.configure(text=tr(self.language, "selection_settings_error"))
            self.selection_angle_entry.configure(border_color="#B42318")
            self.export_button.configure(state="disabled")
            return
        self.selection_angle_entry.configure(border_color=("#979DA2", "#565B5E"))
        self._selection_settings_valid = True
        self._selection_angle = angle % 360
        self._rectangle_ratio = ratio
        self.selection_settings_status.configure(text=tr(self.language, "rotation_hint"))
        self.canvas.selection_shape = self._shape
        self.canvas.selection_aspect = shape_aspect(self._shape, ratio)
        if self.canvas.selection is not None:
            self.canvas.selection = self.canvas._constrain_selection(self.canvas.selection)
        self.canvas._draw_selection()
        self._selection_changed(self.canvas.selection)

    def _turn_selection(self, delta):
        value = 0 if delta is None else (self._selection_angle+delta) % 360
        self.selection_angle_entry.delete(0, "end")
        self.selection_angle_entry.insert(0, f"{value:.1f}")
        self._apply_selection_settings()

    def _rotate_selection_pointer(self, x, y):
        if self.preview is None or self.canvas.selection is None:
            return
        from dataclasses import replace
        spec = replace(self._region_spec(), rotation_deg=0)
        point = unmap_points(spec, self.preview, [(x, y)])[0]
        angle = math.degrees(math.atan2(point[0]-spec.width_metres/2, point[1]-spec.height_metres/2)) % 360
        self.selection_angle_entry.delete(0, "end")
        self.selection_angle_entry.insert(0, f"{angle:.1f}")
        self._apply_selection_settings()

    def export_dialog(self) -> None:
        if self._busy_kind or self.stl_tab.is_generating or self.source_path is None or self.selection_summary is None:
            return
        self._apply_selection_settings()
        if self.export_button.cget("state") == "disabled":
            return
        spec = self._region_spec()
        default_name = f"{self.source_path.stem}_{self._shape}.tif"
        chosen = filedialog.asksaveasfilename(
            title=tr(self.language, "export_selection_title"),
            defaultextension=".tif",
            initialfile=default_name,
            filetypes=[("GeoTIFF", "*.tif *.tiff")],
        )
        if not chosen:
            return
        target = Path(chosen).expanduser().resolve()
        if target == self.source_path:
            messagebox.showerror(tr(self.language, "export_failed"), tr(self.language, "cannot_overwrite_source"))
            return
        overwrite = False
        if target.exists():
            overwrite = messagebox.askyesno(
                tr(self.language, "replace_title"),
                tr(self.language, "replace_prompt").format(name=target.name),
                icon="warning",
            )
            if not overwrite:
                return
        self._set_busy("export", tr(self.language, "exporting_selection"))
        self._start_worker(
            self._export_worker,
            self.source_path,
            target,
            overwrite,
            spec,
        )

    def _export_worker(
        self,
        source: Path,
        target: Path,
        overwrite: bool,
        spec: LocalRegionSpec,
    ) -> None:
        try:
            common = dict(
                overwrite=overwrite,
                progress=lambda value, message: self._messages.put(
                    ("progress", (value, message))
                ),
                cancel_check=self._cancel_event.is_set,
            )
            result = export_local_region(source, target, spec, **common)
            self._messages.put(("export_done", result))
        except OperationCancelled:
            self._messages.put(("cancelled", tr(self.language, "export_cancelled")))
        except Exception as error:
            self._messages.put(("error", (tr(self.language, "export_failed"), str(error))))

    def _start_worker(self, target: Any, *args: Any) -> None:
        self._cancel_event.clear()
        self._worker = threading.Thread(target=target, args=args, daemon=True)
        self._worker.start()

    def cancel_task(self) -> None:
        if self._busy_kind:
            self._cancel_event.set()
            self._set_status(tr(self.language, "cancelling"))
            self.cancel_button.configure(state="disabled")

    def _drain_messages(self) -> None:
        try:
            while True:
                kind, payload = self._messages.get_nowait()
                if kind == "progress":
                    value, message = payload
                    self.progress.set(value)
                    self._set_status(self._translate_progress(message, value))
                elif kind == "preview_done":
                    self.preview = payload
                    self.canvas.set_basemap(payload, "terrain" if self.basemap_switch.get() == tr(self.language, "basemap_terrain") else "gray")
                    self.selection_checks.grid()
                    key = "preview_ready_cached" if payload.cache_hit else "preview_ready_new"
                    self._set_idle(tr(self.language, key))
                elif kind == "export_done":
                    self._set_idle(tr(self.language, "export_complete_status").format(name=payload.output_path.name))
                    self.stl_tab.load_dem(payload.output_path)
                    self._show_step(1)
                elif kind == "cancelled":
                    self._set_idle(payload)
                elif kind == "error":
                    title, detail = payload
                    self._set_idle(title)
                    messagebox.showerror(title, detail)
        except queue.Empty:
            pass
        if self.winfo_exists():
            self.after(60, self._drain_messages)

    def _translate_progress(self, message: str, value: float) -> str:
        keys = {
            "Reading DEM metadata": "reading_dem_metadata",
            "Loaded cached preview": "loaded_cached_preview",
            "Extracting downsampled preview": "extracting_preview",
            "Stretching preview elevations": "stretching_elevations",
            "Writing preview cache": "writing_preview_cache",
            "Preview cache ready": "preview_cache_ready",
            "Starting GeoTIFF export": "starting_geotiff_export",
            "Exporting GeoTIFF": "exporting_geotiff",
            "Writing GeoTIFF": "writing_geotiff",
            "GeoTIFF export verified": "geotiff_export_verified",
            "Starting local projection export": "starting_local_export",
            "Reprojecting local square": "reprojecting_local_square",
            "Local square export verified": "local_export_verified",
        }
        translated = tr(self.language, keys[message]) if message in keys else message
        return f"{translated} · {value * 100:.0f}%"

    def _set_busy(self, kind: str, message: str) -> None:
        self._busy_kind = kind
        self._cancel_event.clear()
        self.progress.set(0)
        self._sync_global_progress_visibility()
        self._set_status(message)
        self.open_button.configure(state="disabled")
        self.cache_button.configure(state="disabled")
        self.about_button.configure(state="disabled")
        self.export_button.configure(state="disabled")
        self.clear_button.configure(state="disabled")
        self.canvas.set_interaction_enabled(False)
        self.cancel_button.grid(row=10, column=0, sticky="ew", padx=22, pady=(0, 12))
        self.cancel_button.configure(state="normal")

    def _set_idle(self, message: str) -> None:
        self._busy_kind = None
        self._worker = None
        complete_words = ("complete", "ready", "verified")
        self.progress.set(1 if any(word in message.lower() for word in complete_words) else 0)
        self._sync_global_progress_visibility()
        self._set_status(message)
        self.open_button.configure(state="normal")
        self.cache_button.configure(state="normal")
        self.about_button.configure(state="normal")
        self.clear_button.configure(state="normal")
        self.canvas.set_interaction_enabled(True)
        self.cancel_button.grid_remove()
        self._update_export_state()

    def _update_export_state(self) -> None:
        enabled = (
            not self._busy_kind
            and not self.stl_tab.is_generating
            and self.preview is not None
            and self.selection_summary is not None
            and self._selection_settings_valid
        )
        self.export_button.configure(state="normal" if enabled else "disabled")

    def _clear_details(self) -> None:
        for label in (
            self.pixel_value,
            self.size_value,
            self.bounds_value,
            self.output_value,
        ):
            label.configure(text="—")
        if hasattr(self, "selection_features_label"):
            self.selection_features_label.configure(text="")

    def _set_status(self, message: str) -> None:
        self.flow_status.configure(text=message)

    def _confirm_generate(self) -> bool:
        if self._closing or self._busy_kind:
            return False
        return self._confirm_unsaved_result()

    def _confirm_unsaved_result(self) -> bool:
        if not self.stl_tab.has_unsaved_result:
            return True
        answer = messagebox.askyesnocancel(tr(self.language, "unsaved_title"), tr(self.language, "unsaved_prompt"), parent=self)
        if answer is None:
            return False
        return self._save_generated_stl(quiet=True) if answer else True

    def _on_close(self) -> None:
        if self._closing:
            return
        if self._busy_kind or self.stl_tab.is_generating:
            if not messagebox.askyesno(tr(self.language, "close_busy_title"), tr(self.language, "close_busy_prompt"), parent=self):
                return
            self._closing = True
            self._cancel_event.set()
            self.stl_tab.cancel_generation()
            self._sync_generation_navigation()
            self.after(100, self._wait_for_shutdown)
            return
        if self._confirm_unsaved_result():
            self.destroy()

    def _wait_for_shutdown(self) -> None:
        if self.stl_tab.is_generating or (self._worker is not None and self._worker.is_alive()):
            self.after(100, self._wait_for_shutdown)
            return
        self._closing = False
        self._sync_generation_navigation()
        self._refresh_review()
        if self._confirm_unsaved_result():
            self.destroy()


def main() -> None:
    app = LunarDemCropperApp()
    app.mainloop()


if __name__ == "__main__":
    main()
