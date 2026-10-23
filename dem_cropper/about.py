"""About dialog and packaged-resource lookup."""

from __future__ import annotations

import platform
import subprocess
import sys
from pathlib import Path
from typing import Callable

import customtkinter as ctk

from .version import APP_VERSION, BUILD_NUMBER, APP_NAME_EN
from .i18n import tr
from .themes import apply_theme


def resource_path(name: str) -> Path:
    root = Path(getattr(sys, "_MEIPASS", Path(__file__).parents[1]))
    return root / name


def signature_key() -> str:
    if not getattr(sys, "frozen", False):
        return "development_build"
    try:
        result = subprocess.run(
            ["codesign", "-dv", "--verbose=2", sys.executable],
            capture_output=True, text=True, timeout=3, check=False,
        )
        details = result.stderr + result.stdout
        if "Authority=Developer ID Application" in details:
            return "developer_signed"
    except (OSError, subprocess.SubprocessError):
        pass
    return "local_signature"


def show_about(
    master, language: str = "zh", welcome_callback: Callable[[], None] | None = None,
) -> None:
    window = ctk.CTkToplevel(master)
    app_name = tr(language, "app_name")
    window.title(f"{tr(language, 'about')} {app_name}")
    window.geometry("580x600")
    window.minsize(540, 540)
    window.transient(master)
    window.grab_set()
    window.grid_columnconfigure(0, weight=1)
    window.grid_rowconfigure(0, weight=1)
    content = ctk.CTkFrame(window, fg_color="transparent", corner_radius=0)
    content.grid(row=0, column=0, sticky="nsew")
    content.grid_columnconfigure(0, weight=1)
    content.grid_rowconfigure(6, weight=1)
    ctk.CTkLabel(
        content, text=f"{app_name} · {APP_NAME_EN}" if language == "zh" else app_name,
        font=ctk.CTkFont(size=24, weight="bold"), anchor="w",
    ).grid(row=0, column=0, sticky="ew", padx=24, pady=(22, 4))
    ctk.CTkLabel(
        content, text=tr(language, "about_description"),
        justify="left", anchor="w", wraplength=510,
    ).grid(row=1, column=0, sticky="ew", padx=24, pady=(0, 8))
    ctk.CTkLabel(
        content,
        text=f"{tr(language, 'version')} {APP_VERSION} · {tr(language, 'build')} {BUILD_NUMBER}\n"
        f"{tr(language, 'platform')}：macOS {platform.machine()} · {tr(language, signature_key())}",
        justify="left", anchor="w",
    ).grid(row=2, column=0, sticky="ew", padx=24, pady=(0, 10))
    ctk.CTkLabel(
        content,
        text=f"{tr(language, 'developer')}\n{tr(language, 'test_notice')}",
        justify="left", anchor="w", wraplength=510,
    ).grid(row=3, column=0, sticky="ew", padx=24, pady=(0, 8))
    ctk.CTkLabel(
        content, text=tr(language, "third_party_title"),
        font=ctk.CTkFont(size=15, weight="bold"), anchor="w",
    ).grid(row=4, column=0, sticky="ew", padx=24, pady=(4, 2))
    ctk.CTkLabel(
        content, text=tr(language, "third_party_intro"),
        justify="left", anchor="w", wraplength=510,
    ).grid(row=5, column=0, sticky="ew", padx=24, pady=(0, 4))
    box = ctk.CTkTextbox(content, wrap="word", height=150)
    box.grid(row=6, column=0, sticky="nsew", padx=24, pady=(6, 10))
    notice = resource_path("THIRD_PARTY_NOTICES.md")
    text = notice.read_text(encoding="utf-8") if notice.is_file() else tr(language, "third_party_unavailable")
    box.insert("1.0", text)
    box.configure(state="disabled")
    buttons = ctk.CTkFrame(window, height=58, fg_color="transparent", corner_radius=0)
    buttons.grid(row=1, column=0, sticky="ew", padx=24, pady=(0, 14))
    buttons.grid_columnconfigure(0, weight=1)
    button_group = ctk.CTkFrame(buttons, fg_color="transparent")
    button_group.grid(row=0, column=0)
    if welcome_callback is not None:
        def reopen_welcome() -> None:
            window.grab_release()
            window.destroy()
            master.after_idle(welcome_callback)
        ctk.CTkButton(
            button_group, text=tr(language, "show_welcome_again"),
            fg_color="transparent", border_width=1, command=reopen_welcome,
        ).pack(side="left", padx=(0, 8))
    ctk.CTkButton(button_group, text=tr(language, "close"), command=window.destroy).pack(side="left")
    # Toplevels are created after the main window's theme pass, so apply the
    # semantic palette here as well. This keeps transparent secondary buttons
    # readable in light appearance mode.
    apply_theme(window, "Lunar")
