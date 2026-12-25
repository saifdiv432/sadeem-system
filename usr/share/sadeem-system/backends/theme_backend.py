# -*- coding: utf-8 -*-
"""Theme, accent color, wallpaper gallery, icon/cursor/shell theme, and font backend."""

from __future__ import annotations

import colorsys
import os
import shutil
import time
from typing import Any, Iterable, Optional

from utils import atomic_write_text, open_gsettings, run_command

PRESET_HEXES = [
    "#7a1c33",  # Sadeem Burgundy
    "#135d66",  # Deep Teal
    "#1c71d8",  # Cobalt Blue
    "#2ec27e",  # Emerald Green
    "#813d9c",  # Royal Purple
    "#e66100",  # Amber Orange
    "#c01c28",  # Crimson Red
    "#5e5c64",  # Slate Gray
]

GNOME_ACCENT_MAP = {
    "#7a1c33": "red",
    "#135d66": "teal",
    "#008080": "teal",
    "#1c71d8": "blue",
    "#2ec27e": "green",
    "#e5a50a": "yellow",
    "#813d9c": "purple",
    "#9141ac": "purple",
    "#e66100": "orange",
    "#c01c28": "red",
    "#f66151": "pink",
    "#5e5c64": "slate",
}

WALLPAPER_DIRS = (
    os.path.expanduser("~/.local/share/backgrounds"),
    "/usr/share/backgrounds/sadeem",
    "/usr/share/backgrounds/f45",
    "/usr/share/backgrounds/fedora-workstation",
    "/usr/share/backgrounds/gnome",
)
IMAGE_EXTS = (".jpg", ".jpeg", ".png", ".webp", ".jxl")


def hex_to_rgb(hex_str: str) -> tuple[float, float, float]:
    s = hex_str.lstrip("#")
    if len(s) == 3:
        s = "".join(c * 2 for c in s)
    return int(s[0:2], 16) / 255.0, int(s[2:4], 16) / 255.0, int(s[4:6], 16) / 255.0


def rgb_to_hex(r: float, g: float, b: float) -> str:
    ri = max(0, min(255, round(r * 255)))
    gi = max(0, min(255, round(g * 255)))
    bi = max(0, min(255, round(b * 255)))
    return f"#{ri:02x}{gi:02x}{bi:02x}"


def compute_color_palette(hex_str: str) -> dict[str, str]:
    """Compute harmonious accent foreground, highlight, hover, and arrow colors."""
    if hex_str.lower() == "#7a1c33":
        return {
            "hex": "#7a1c33",
            "accent_fg": "#ffffff",
            "accent_color": "#c44564",
            "hover": "#5e1426",
            "arrow": "#4a0f1d",
        }
    r, g, b = hex_to_rgb(hex_str)
    h, l, s = colorsys.rgb_to_hls(r, g, b)
    luminance = 0.2126 * r + 0.7152 * g + 0.0722 * b
    accent_fg = "#ffffff" if luminance < 0.55 else "#1e1e1e"

    accent_l = max(l, 0.65)
    r_acc, g_acc, b_acc = colorsys.hls_to_rgb(h, accent_l, s)
    hov_l = min(1.0, max(0.0, l + 0.06))
    r_hov, g_hov, b_hov = colorsys.hls_to_rgb(h, hov_l, s)
    arr_l = min(1.0, max(0.0, l - 0.06))
    r_arr, g_arr, b_arr = colorsys.hls_to_rgb(h, arr_l, s)

    return {
        "hex": hex_str.lower(),
        "accent_fg": accent_fg,
        "accent_color": rgb_to_hex(r_acc, g_acc, b_acc),
        "hover": rgb_to_hex(r_hov, g_hov, b_hov),
        "arrow": rgb_to_hex(r_arr, g_arr, b_arr),
    }


def detect_current_color() -> str:
    """Detect active accent hex color from ~/.config/gtk-4.0/gtk.css."""
    gtk4_file = os.path.expanduser("~/.config/gtk-4.0/gtk.css")
    if os.path.exists(gtk4_file):
        try:
            with open(gtk4_file, "r", encoding="utf-8") as f:
                for line in f:
                    if "--accent-bg-color:" in line:
                        val = line.split("--accent-bg-color:")[1].split(";")[0].strip()
                        if val.startswith("#") and len(val) in (4, 7):
                            return val
                    elif "accent_bg_color" in line:
                        val = line.split("accent_bg_color")[1].strip().rstrip(";").strip()
                        if val.startswith("#") and len(val) in (4, 7):
                            return val
        except Exception:
            pass
    return "#7a1c33"


def build_live_css(pal: dict[str, str]) -> str:
    hex_val = pal["hex"]
    fg_val = pal["accent_fg"]
    acc_val = pal["accent_color"]
    return f"""@define-color accent_bg_color {hex_val};
@define-color accent_fg_color {fg_val};
@define-color accent_color {acc_val};

switch:checked {{
  background-color: {hex_val};
  border-color: {hex_val};
  color: #ffffff;
}}

switch:checked > slider,
switch:checked slider {{
  background-color: #ffffff;
  color: {hex_val};
}}

checkbutton.radio radio:checked,
checkbutton.radio:checked radio,
checkbutton radio:checked,
checkbutton:checked radio,
radio:checked {{
  background-color: {hex_val};
  border-color: {hex_val};
  color: #ffffff;
}}

checkbutton check:checked,
checkbutton:checked check,
check:checked {{
  background-color: {hex_val};
  border-color: {hex_val};
  color: #ffffff;
}}

button.suggested-action {{
  background-color: {hex_val};
  color: {fg_val};
}}

progressbar progress {{
  background-color: {hex_val};
}}

scale highlight {{
  background-color: {hex_val};
}}
"""


def write_theme_files(pal: dict[str, str]) -> None:
    """Atomically write GTK4, GTK3, and GNOME Shell CSS theme files and sync GSettings."""
    hex_val = pal["hex"]
    fg_val = pal["accent_fg"]
    acc_val = pal["accent_color"]
    hov_val = pal["hover"]
    arr_val = pal["arrow"]
    r_f, g_f, b_f = hex_to_rgb(hex_val)
    r_i, g_i, b_i = round(r_f * 255), round(g_f * 255), round(b_f * 255)
    ar_f, ag_f, ab_f = hex_to_rgb(acc_val)
    ar_i, ag_i, ab_i = round(ar_f * 255), round(ag_f * 255), round(ab_f * 255)

    # 1. ~/.config/gtk-4.0/gtk.css
    atomic_write_text(os.path.expanduser("~/.config/gtk-4.0/gtk.css"), build_live_css(pal))

    # 2. ~/.config/gtk-3.0/gtk.css
    gtk3_content = f"""@define-color accent_bg_color {hex_val};
@define-color accent_fg_color {fg_val};
@define-color accent_color {acc_val};

switch:checked {{
  background-color: {hex_val};
  border-color: {hex_val};
  color: #ffffff;
}}

switch:checked > slider,
switch:checked slider {{
  background-color: #ffffff;
  color: {hex_val};
}}

check:checked,
radio:checked {{
  background-color: {hex_val};
  border-color: {hex_val};
  color: #ffffff;
}}

button.suggested-action {{
  background-color: {hex_val};
  color: {fg_val};
}}
"""
    atomic_write_text(os.path.expanduser("~/.config/gtk-3.0/gtk.css"), gtk3_content)

    # 3. ~/.local/share/themes/Sadeem-Custom/gnome-shell/gnome-shell.css
    shell_css = f"""@import url("resource:///org/gnome/shell/theme/gnome-shell.css");

stage {{
  -st-accent-color: {hex_val};
  -st-accent-fg-color: {fg_val};
}}

.quick-toggle:checked,
.quick-toggle-menu-button:checked {{
  background-color: {hex_val} !important;
  color: {fg_val} !important;
}}

.quick-toggle:checked:hover,
.quick-toggle-menu-button:checked:hover {{
  background-color: {hov_val} !important;
}}

.quick-toggle-menu-button:checked {{
  background-color: {arr_val} !important;
  border-left-color: rgba(255, 255, 255, 0.18) !important;
}}

.slider {{
  -barlevel-active-background-color: {hex_val} !important;
}}

.toggle-switch:checked {{
  background-color: {hex_val} !important;
  color: {fg_val} !important;
}}

.check-box:checked StBin {{
  background-color: {hex_val} !important;
  color: {fg_val} !important;
}}

.calendar-today {{
  background-color: {hex_val} !important;
  color: {fg_val} !important;
}}

/* Dynamic Sadeem Bar & Sadeem Menu accent integration */
.sadeem-bar-light .sadeem-bar-ind-focused {{
  background-color: {hex_val} !important;
}}

.sadeem-bar-preview-popup-light .sadeem-bar-preview-card-focused {{
  border: 1.5px solid {hex_val} !important;
  background-color: rgba({r_i}, {g_i}, {b_i}, 0.10) !important;
}}

.sadeem-surface-light .sadeem-menu-letter-header {{
  color: {hex_val} !important;
}}

.sadeem-menu-primary-btn,
.sadeem-context-size-chip-active {{
  background-color: {hex_val} !important;
  color: {fg_val} !important;
  border-color: rgba({ar_i}, {ag_i}, {ab_i}, 0.72) !important;
}}

.sadeem-group-overflow-badge,
.sadeem-drag-ghost {{
  background-color: rgba({r_i}, {g_i}, {b_i}, 0.86) !important;
  color: {fg_val} !important;
}}

.sadeem-menu-icon-btn:hover,
.sadeem-menu-icon-btn:focus,
.sadeem-menu-letter-btn:hover,
.sadeem-menu-letter-btn:focus,
.sadeem-menu-strip-row:hover,
.sadeem-menu-search-row-item:hover,
.sadeem-menu-search-row-item:focus,
.sadeem-menu-result-selected,
.sadeem-menu-footer-btn:hover,
.sadeem-menu-footer-btn:focus,
.sadeem-menu-power-btn:hover,
.sadeem-menu-power-btn:focus,
.sadeem-tile-btn:hover,
.sadeem-tile-btn:focus,
.sadeem-group-modal-tile:hover,
.sadeem-menu-sidebar-row:hover {{
  background-color: rgba({r_i}, {g_i}, {b_i}, 0.24) !important;
  border-color: rgba({ar_i}, {ag_i}, {ab_i}, 0.50) !important;
}}

.sadeem-menu-icon-btn-active,
.sadeem-jump-letter-btn:hover,
.sadeem-jump-letter-btn:focus,
.sadeem-group-slot-app:hover,
.sadeem-group-overflow-slot:hover,
.sadeem-group-action-btn:hover,
.sadeem-context-item:hover,
.sadeem-context-item:focus,
.sadeem-context-size-chip:hover,
.sadeem-tile-drop-folder {{
  background-color: rgba({r_i}, {g_i}, {b_i}, 0.30) !important;
  border-color: rgba({ar_i}, {ag_i}, {ab_i}, 0.62) !important;
}}

.sadeem-menu-search-entry.sadeem-search-active,
.sadeem-group-drop-active,
.sadeem-drop-preview-slot {{
  background-color: rgba({r_i}, {g_i}, {b_i}, 0.16) !important;
  border-color: rgba({ar_i}, {ag_i}, {ab_i}, 0.72) !important;
}}
"""
    atomic_write_text(
        os.path.expanduser("~/.local/share/themes/Sadeem-Custom/gnome-shell/gnome-shell.css"),
        shell_css,
    )

    # 4. Sync GNOME accent-color & Shell user-theme cleanly via Gio.Settings
    accent_name = GNOME_ACCENT_MAP.get(hex_val.lower(), "red")
    iface = open_gsettings("org.gnome.desktop.interface")
    if iface is not None:
        try:
            iface.set_string("accent-color", accent_name)
        except Exception:
            pass

    ut = open_gsettings("org.gnome.shell.extensions.user-theme")
    if ut is not None:
        try:
            if hex_val.lower() == "#7a1c33":
                ut.set_string("name", "Sadeem-Burgundy")
            else:
                ut.set_string("name", "Default")
                time.sleep(0.05)
                ut.set_string("name", "Sadeem-Custom")
        except Exception:
            pass


def list_system_wallpapers(wallpaper_dirs: Optional[Iterable[str]] = None) -> list[dict[str, str]]:
    """Collect wallpaper image paths prioritizing user backgrounds before system folders."""
    seen_names: set[str] = set()
    results: list[dict[str, str]] = []
    dirs = wallpaper_dirs if wallpaper_dirs is not None else WALLPAPER_DIRS
    for base in dirs:
        if not os.path.isdir(base):
            continue
        for root, _dirs, files in os.walk(base):
            for fn in sorted(files):
                low = fn.lower()
                if not low.endswith(IMAGE_EXTS):
                    continue
                if "symbolic" in low or "-thumbnail" in low:
                    continue
                full = os.path.join(root, fn)
                if not os.path.isfile(full):
                    continue
                if full in seen_names:
                    continue
                seen_names.add(full)
                label = os.path.splitext(fn)[0].replace("-", " ").replace("_", " ")
                results.append({"name": label, "path": full, "uri": f"file://{full}"})
                if len(results) >= 36:
                    return results
    return results


def apply_wallpaper(image_path: str) -> bool:
    """Apply wallpaper image atomically to GNOME light and dark background URIs."""
    abs_p = os.path.abspath(os.path.expanduser(image_path))
    if not os.path.isfile(abs_p):
        return False
    bg = open_gsettings("org.gnome.desktop.background")
    if bg is None:
        return False
    uri = f"file://{abs_p}"
    bg.set_string("picture-uri", uri)
    bg.set_string("picture-uri-dark", uri)
    return True


def import_custom_wallpaper(src_path: str) -> Optional[str]:
    """Copy a user-selected image into ~/.local/share/backgrounds and apply it."""
    abs_src = os.path.abspath(os.path.expanduser(src_path))
    if not os.path.isfile(abs_src):
        return None
    dest_dir = os.path.expanduser("~/.local/share/backgrounds")
    os.makedirs(dest_dir, exist_ok=True)
    dest_path = os.path.join(dest_dir, os.path.basename(abs_src))
    if os.path.abspath(dest_path) != abs_src:
        shutil.copy2(abs_src, dest_path)
    apply_wallpaper(dest_path)
    return dest_path


def list_installed_icon_themes() -> list[str]:
    names: set[str] = set()
    for base in ("/usr/share/icons", os.path.expanduser("~/.local/share/icons"), os.path.expanduser("~/.icons")):
        if not os.path.isdir(base):
            continue
        for entry in os.listdir(base):
            full = os.path.join(base, entry)
            if not os.path.isdir(full):
                continue
            if os.path.isfile(os.path.join(full, "index.theme")) and not os.path.isdir(os.path.join(full, "cursors")):
                names.add(entry)
            elif os.path.isfile(os.path.join(full, "index.theme")) and os.path.isdir(os.path.join(full, "scalable")):
                names.add(entry)
    names.discard("hicolor")
    names.discard("locolor")
    return sorted(names) or ["Adwaita"]


def list_installed_cursor_themes() -> list[str]:
    names: set[str] = set()
    for base in ("/usr/share/icons", os.path.expanduser("~/.local/share/icons"), os.path.expanduser("~/.icons")):
        if not os.path.isdir(base):
            continue
        for entry in os.listdir(base):
            full = os.path.join(base, entry)
            if os.path.isdir(os.path.join(full, "cursors")):
                names.add(entry)
    return sorted(names) or ["Adwaita"]


def list_installed_shell_themes() -> list[str]:
    names: set[str] = {"Default"}
    for base in ("/usr/share/themes", os.path.expanduser("~/.local/share/themes"), os.path.expanduser("~/.themes")):
        if not os.path.isdir(base):
            continue
        for entry in os.listdir(base):
            if os.path.isdir(os.path.join(base, entry, "gnome-shell")):
                names.add(entry)
    return sorted(names)


def list_installed_gtk_themes() -> list[str]:
    names: set[str] = set()
    for base in ("/usr/share/themes", os.path.expanduser("~/.local/share/themes"), os.path.expanduser("~/.themes")):
        if not os.path.isdir(base):
            continue
        for entry in os.listdir(base):
            if os.path.isdir(os.path.join(base, entry, "gtk-3.0")):
                names.add(entry)
    return sorted(names) or ["adw-gtk3-dark", "adw-gtk3"]


def list_system_fonts() -> list[str]:
    res = run_command(["fc-list", ":", "family"], timeout=8)
    if res.returncode == 0 and res.stdout:
        fams: set[str] = set()
        for line in res.stdout.splitlines():
            for part in line.split(","):
                cleaned = part.strip()
                if cleaned:
                    fams.add(cleaned)
        if fams:
            return sorted(fams)
    return ["Adwaita Sans", "Noto Sans Arabic", "Adwaita Mono", "Cantarell", "DejaVu Sans"]
