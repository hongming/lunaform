"""Bilingual welcome window and first-run guidance."""

from __future__ import annotations

import webbrowser
from pathlib import Path
from typing import Callable

import customtkinter as ctk
from PIL import Image
from tkinter import messagebox

from .version import APP_NAME_EN
from .i18n import tr
from .themes import apply_theme


DEM_PRODUCT_URL = "https://astrogeology.usgs.gov/search/map/moon_lro_lola_dem_118m"


class WelcomeWindow(ctk.CTkToplevel):
    def __init__(
        self, master, language: str, icon_path: Path,
        show_at_launch: bool, preference_callback: Callable[[str, bool], None],
        open_dem_callback: Callable[[], None],
    ) -> None:
        super().__init__(master)
        self.owner = master
        self.language = language
        self.original_language = language
        self.icon_path = icon_path
        self.preference_callback = preference_callback
        self.open_dem_callback = open_dem_callback
        self.show_var = ctk.BooleanVar(value=show_at_launch)
        self.geometry("780x600")
        self.resizable(False, False)
        self.transient(master)
        self.protocol("WM_DELETE_WINDOW", self._close)
        self._center(master)
        self._build()
        self.after(80, self.grab_set)

    def _center(self, master) -> None:
        master.update_idletasks()
        x = master.winfo_rootx() + max(0, (master.winfo_width() - 780) // 2)
        y = master.winfo_rooty() + max(0, (master.winfo_height() - 600) // 2)
        self.geometry(f"780x600+{x}+{y}")

    def _build(self) -> None:
        for child in self.winfo_children():
            child.destroy()
        self.title(tr(self.language, "welcome_title"))
        self.grid_columnconfigure(0, weight=0)
        self.grid_columnconfigure(1, weight=1)
        self.grid_rowconfigure(0, weight=1)
        left = ctk.CTkFrame(self, width=270, corner_radius=0, fg_color=("#EAF3FC", "#162738"))
        left.grid(row=0, column=0, sticky="nsew")
        left.grid_propagate(False)
        if self.icon_path.is_file():
            self._icon = ctk.CTkImage(Image.open(self.icon_path), size=(112, 112))
            ctk.CTkLabel(left, text="", image=self._icon).pack(pady=(42, 18))
        ctk.CTkLabel(
            left, text=tr(self.language, "app_name"), wraplength=222,
            font=ctk.CTkFont(size=22, weight="bold"), justify="center",
        ).pack(padx=24)
        if self.language == "zh":
            ctk.CTkLabel(left, text=APP_NAME_EN, font=ctk.CTkFont(size=16),
                text_color=("#4F6478", "#91B8DA")).pack(padx=24, pady=(3, 0))
        ctk.CTkLabel(
            left, text=tr(self.language, "welcome_intro"), wraplength=218,
            justify="left", text_color=("#4F5964", "#B4C2CF"),
        ).pack(padx=26, pady=(18, 20))
        auxiliary = ctk.CTkFrame(left, fg_color="transparent")
        auxiliary.pack(side="bottom", fill="x", padx=26, pady=(0, 24))
        ctk.CTkCheckBox(
            auxiliary, text=tr(self.language, "show_welcome_launch"),
            variable=self.show_var, checkbox_width=17, checkbox_height=17,
            font=ctk.CTkFont(size=11), text_color=("#596775", "#A8B7C5"),
        ).pack(anchor="w", pady=(0, 10))
        ctk.CTkLabel(
            auxiliary, text=tr(self.language, "local_processing"), wraplength=218,
            justify="left", anchor="w", font=ctk.CTkFont(size=11),
            text_color=("#39704F", "#78C796"),
        ).pack(fill="x", pady=(0, 8))
        ctk.CTkLabel(
            auxiliary,
            text=f"{tr(self.language, 'welcome_test_notice')}\n{tr(self.language, 'copyright')}",
            wraplength=218, justify="left", anchor="w",
            font=ctk.CTkFont(size=10), text_color=("#6B737C", "#89939D"),
        ).pack(fill="x")

        right = ctk.CTkFrame(self, corner_radius=0, fg_color="transparent")
        right.grid(row=0, column=1, sticky="nsew")
        right.grid_columnconfigure(0, weight=1)
        language = ctk.CTkSegmentedButton(
            right, values=["中文", "English"], width=150,
            command=self._change_language,
        )
        language.set("中文" if self.language == "zh" else "English")
        language.grid(row=0, column=0, sticky="e", padx=26, pady=(20, 4))
        ctk.CTkLabel(
            right, text=tr(self.language, "welcome_steps"), anchor="w",
            font=ctk.CTkFont(size=20, weight="bold"),
        ).grid(row=1, column=0, sticky="ew", padx=32, pady=(2, 2))
        ctk.CTkLabel(
            right, text=tr(self.language, "welcome_flow_intro"), anchor="w",
            text_color=("#606872", "#AEB6C0"),
        ).grid(row=2, column=0, sticky="ew", padx=32, pady=(0, 10))
        steps = ctk.CTkFrame(right, fg_color="transparent")
        steps.grid(row=3, column=0, sticky="ew", padx=32)
        steps.grid_columnconfigure(1, weight=1)
        for index, key in enumerate(("welcome_step_1", "welcome_step_2", "welcome_step_3", "welcome_step_4")):
            marker = ctk.CTkLabel(
                steps, text=str(index + 1), width=28, height=28, corner_radius=14,
                fg_color=("#D5DEE7", "#46525E"),
                font=ctk.CTkFont(size=12, weight="bold"),
            )
            marker.grid(row=index * 2, column=0, sticky="n", pady=(2, 0))
            ctk.CTkLabel(
                steps, text=tr(self.language, key), anchor="nw", justify="left",
                wraplength=390, font=ctk.CTkFont(size=12),
            ).grid(row=index * 2, column=1, sticky="ew", padx=(12, 0), pady=(0, 7))
            if index < 3:
                ctk.CTkFrame(
                    steps, width=2, height=8, corner_radius=0,
                    fg_color=("#C4CBD2", "#56606A"),
                ).grid(row=index * 2 + 1, column=0, pady=(0, 2))
        buttons = ctk.CTkFrame(right, fg_color="transparent")
        buttons.grid(row=4, column=0, sticky="ew", padx=32, pady=(10, 8))
        buttons.grid_columnconfigure((0, 1), weight=1)
        start_button = ctk.CTkButton(
            buttons, text=tr(self.language, "open_dem_welcome"),
            height=42, command=self._open_dem,
        )
        start_button._is_primary = True
        start_button.grid(row=0, column=0, sticky="ew", padx=(0, 5))
        ctk.CTkButton(
            buttons, text=tr(self.language, "start_using"), height=42,
            fg_color="transparent", border_width=1, command=self._close,
        ).grid(row=0, column=1, sticky="ew", padx=(5, 0))
        dem = ctk.CTkFrame(right, corner_radius=0, fg_color="transparent")
        dem.grid(row=5, column=0, sticky="ew", padx=32, pady=(6, 18))
        dem.grid_columnconfigure(0, weight=1)
        ctk.CTkFrame(
            dem, height=1, corner_radius=0, fg_color=("#D2D7DC", "#444B52"),
        ).grid(row=0, column=0, columnspan=2, sticky="ew", pady=(0, 9))
        ctk.CTkLabel(
            dem, text=tr(self.language, "welcome_dem_title"), anchor="w",
            font=ctk.CTkFont(size=12, weight="bold"),
        ).grid(row=1, column=0, sticky="ew", pady=(0, 1))
        ctk.CTkLabel(
            dem, text=tr(self.language, "welcome_dem_text"), anchor="w", justify="left",
            wraplength=330, font=ctk.CTkFont(size=10),
            text_color=("#66717C", "#9EA8B2"),
        ).grid(row=2, column=0, sticky="ew")
        ctk.CTkButton(
            dem, text=tr(self.language, "get_dem"), width=125,
            fg_color="transparent", border_width=1,
            command=lambda: webbrowser.open(DEM_PRODUCT_URL),
        ).grid(row=1, column=1, rowspan=2, padx=(12, 0))
        apply_theme(self, "Lunar")

    def _change_language(self, value: str) -> None:
        self.language = "zh" if value == "中文" else "en"
        self.preference_callback(self.language, bool(self.show_var.get()))
        self._build()

    def _save(self) -> None:
        self.preference_callback(self.language, bool(self.show_var.get()))

    def _close(self) -> None:
        self._save()
        self.grab_release()
        self.destroy()
        if self.language != self.original_language:
            messagebox.showinfo(
                tr(self.language, "language_restart_title"),
                tr(self.language, "language_restart"), parent=self.owner,
            )

    def _open_dem(self) -> None:
        self._close()
        self.owner.after_idle(self.open_dem_callback)
