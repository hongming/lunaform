"""Standalone stage-B interaction prototype."""

from __future__ import annotations

import argparse
from pathlib import Path

import customtkinter as ctk

from .canvas_view import DemCanvas
from .coordinates import ImageSelection, selection_to_source_window
from .raster_service import create_or_load_preview


class CanvasPrototype(ctk.CTk):
    def __init__(self, source: Path) -> None:
        super().__init__()
        self.title("Lunar DEM Cropper — Canvas Prototype")
        self.geometry("1280x760")
        self.minsize(900, 560)
        ctk.set_appearance_mode("system")
        ctk.set_default_color_theme("blue")

        self.preview = create_or_load_preview(source)
        self.source = source

        toolbar = ctk.CTkFrame(self, height=52, corner_radius=0)
        toolbar.pack(fill="x", side="top")
        ctk.CTkLabel(
            toolbar,
            text="Lunar DEM Cropper",
            font=ctk.CTkFont(size=15, weight="bold"),
        ).pack(side="left", padx=(18, 10), pady=12)
        ctk.CTkLabel(
            toolbar,
            text=source.name,
            text_color=("#5F6368", "#AEB3BA"),
        ).pack(side="left", padx=8)
        ctk.CTkButton(
            toolbar,
            text="Clear Selection",
            width=92,
            fg_color="transparent",
            border_width=1,
            command=lambda: self.canvas.clear_selection(),
        ).pack(side="right", padx=(0, 18), pady=9)

        self.canvas = DemCanvas(self, selection_changed=self._selection_changed)
        self.canvas.pack(fill="both", expand=True)

        status = ctk.CTkFrame(self, height=34, corner_radius=0)
        status.pack(fill="x", side="bottom")
        self.status_label = ctk.CTkLabel(
            status,
            text="Drag to select · Shift locks square · Scroll to zoom · Space+drag or middle-drag to pan",
            anchor="w",
        )
        self.status_label.pack(fill="x", padx=14, pady=6)

        self.after(50, lambda: self.canvas.set_image(self.preview.image_path))

    def _selection_changed(self, selection: ImageSelection | None) -> None:
        if selection is None:
            self.status_label.configure(
                text="Drag to select · Shift locks square · Scroll to zoom · Space+drag or middle-drag to pan"
            )
            return
        window = selection_to_source_window(
            selection,
            self.preview.width,
            self.preview.height,
            self.preview.dem.width,
            self.preview.dem.height,
        )
        width_km = window.width * self.preview.dem.pixel_width / 1000.0
        height_km = window.height * self.preview.dem.pixel_height / 1000.0
        self.status_label.configure(
            text=(
                f"Source window: column {window.col_off:,}, row {window.row_off:,}, "
                f"{window.width:,} × {window.height:,} pixels · "
                f"approx. {width_km:,.1f} × {height_km:,.1f} km"
            )
        )


def main() -> None:
    parser = argparse.ArgumentParser(description="Stage-B DEM canvas prototype")
    parser.add_argument(
        "source",
        nargs="?",
        default="Lunar_LRO_LOLA_Global_LDEM_118m_Mar2014.tif",
    )
    args = parser.parse_args()
    app = CanvasPrototype(Path(args.source).expanduser().resolve())
    app.mainloop()


if __name__ == "__main__":
    main()
