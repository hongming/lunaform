"""Adaptive Lunar Blue palette for the macOS-oriented interface."""

from __future__ import annotations

import customtkinter as ctk


THEMES = {
    "Lunar": {
        # Each tuple is (light appearance, dark appearance).
        "primary": ("#1677D2", "#4C9AFF"),
        "primary_hover": ("#0E65B6", "#70AEFF"),
        "primary_text": ("#FFFFFF", "#111318"),
        "secondary": ("#E1E4E8", "#3A3D43"),
        "secondary_hover": ("#D1D5DB", "#4A4E55"),
        "control_text": ("#1D1F23", "#F2F3F5"),
        "border": ("#AEB4BC", "#626770"),
        # Quiet neutral states for segmented controls. They remain easy to
        # distinguish without competing with the blue primary actions.
        "selected": ("#CDD5DD", "#56616D"),
        "selected_hover": ("#C1CBD4", "#626E7A"),
        "unselected": ("#F1F3F5", "#30363D"),
        "unselected_hover": ("#E5E9ED", "#3B424A"),
        "progress": ("#1677D2", "#4C9AFF"),
        "danger": ("#C63840", "#E05A61"),
        "danger_hover": ("#A92E35", "#F06B72"),
        "danger_text": "#FFFFFF",
    },
}


def apply_theme(root, name: str = "Lunar") -> None:
    """Apply semantic colors to existing and nested CustomTkinter controls."""
    palette = THEMES["Lunar"]

    def visit(widget) -> None:
        if getattr(widget, "_is_destructive", False):
            widget.configure(
                fg_color=palette["danger"], hover_color=palette["danger_hover"],
                text_color=palette["danger_text"],
            )
        elif isinstance(widget, ctk.CTkButton):
            if getattr(widget, "_is_workflow_step", False):
                return
            if getattr(widget, "_is_primary", False):
                widget.configure(
                    fg_color=palette["primary"], hover_color=palette["primary_hover"],
                    text_color=palette["primary_text"], border_width=0,
                )
            elif widget.cget("fg_color") == "transparent":
                widget.configure(
                    text_color=palette["control_text"], border_color=palette["border"],
                    hover_color=palette["secondary_hover"],
                )
            else:
                widget.configure(
                    fg_color=palette["secondary"], hover_color=palette["secondary_hover"],
                    text_color=palette["control_text"],
                )
        elif isinstance(widget, ctk.CTkProgressBar):
            widget.configure(progress_color=palette["progress"])
        elif isinstance(widget, ctk.CTkOptionMenu):
            widget.configure(
                fg_color=palette["primary"], button_color=palette["primary"],
                button_hover_color=palette["primary_hover"],
                text_color=palette["primary_text"],
            )
        elif isinstance(widget, ctk.CTkSegmentedButton):
            widget.configure(
                selected_color=palette["selected"],
                selected_hover_color=palette["selected_hover"],
                unselected_color=palette["unselected"],
                unselected_hover_color=palette["unselected_hover"],
                text_color=palette["control_text"],
            )
            return
        for child in widget.winfo_children():
            visit(child)

    visit(root)
