# -*- coding: utf-8 -*-
"""Input devices (input sources, shortcuts) and CUPS printers backend."""

from __future__ import annotations

import shutil
from typing import Any, Callable, Optional

from gi.repository import Gio, GLib

from utils import gsettings_has_key, open_gsettings, run_command

COMMON_INPUT_LAYOUTS: list[tuple[str, str]] = [
    ("us", "English (US)"),
    ("ara", "العربية (Arabic)"),
    ("fr", "Français (French)"),
    ("es", "Español (Spanish)"),
    ("de", "Deutsch (German)"),
    ("tr", "Türkçe (Turkish)"),
    ("ru", "Русский (Russian)"),
    ("pt", "Português (Portuguese)"),
    ("it", "Italiano (Italian)"),
    ("gb", "English (UK)"),
    ("in", "हिन्दी (Hindi)"),
    ("pk", "اردو (Urdu)"),
    ("my", "Bahasa Melayu (Malay)"),
    ("id", "Bahasa Indonesia (Indonesian)"),
    ("ir", "فارسی (Persian)"),
    ("af", "دری (Afghan Dari)"),
    ("af+ps", "پښتو (Afghan Pashto)"),
    ("af+uz", "Oʻzbekcha (Afghan Uzbek)"),
    ("uz", "Oʻzbekcha (Uzbek)"),
    ("tm", "Türkmençe (Turkmen)"),
]

KEYBINDING_SHORTCUTS: list[tuple[str, str, str]] = [
    ("org.gnome.desktop.wm.keybindings", "switch-input-source", "dev_sc_switch_input"),
    ("org.gnome.desktop.wm.keybindings", "close", "dev_sc_close_window"),
    ("org.gnome.desktop.wm.keybindings", "toggle-maximized", "dev_sc_toggle_max"),
    ("org.gnome.desktop.wm.keybindings", "show-desktop", "dev_sc_show_desktop"),
    ("org.gnome.settings-daemon.plugins.media-keys", "screensaver", "dev_sc_lock_screen"),
    ("org.gnome.settings-daemon.plugins.media-keys", "home", "dev_sc_open_home"),
    ("org.gnome.settings-daemon.plugins.media-keys", "terminal", "dev_sc_launch_terminal"),
]


def get_input_sources() -> list[tuple[str, str]]:
    gs = open_gsettings("org.gnome.desktop.input-sources")
    if gs is None or not gsettings_has_key(gs, "sources"):
        return []
    val = gs.get_value("sources").unpack()
    return [(str(t), str(c)) for t, c in val]


def set_input_sources(sources: list[tuple[str, str]]) -> bool:
    gs = open_gsettings("org.gnome.desktop.input-sources")
    if gs is None or not gsettings_has_key(gs, "sources"):
        return False
    if not sources:
        return False
    gs.set_value("sources", GLib.Variant("a(ss)", sources))
    return True


def get_compose_key() -> str:
    gs = open_gsettings("org.gnome.desktop.input-sources")
    if gs is None or not gsettings_has_key(gs, "xkb-options"):
        return "none"
    opts = gs.get_strv("xkb-options") or []
    for opt in opts:
        if opt.startswith("compose:"):
            return opt.split(":", 1)[1]
    return "none"


def set_compose_key(choice: str) -> bool:
    gs = open_gsettings("org.gnome.desktop.input-sources")
    if gs is None or not gsettings_has_key(gs, "xkb-options"):
        return False
    opts = [o for o in (gs.get_strv("xkb-options") or []) if not o.startswith("compose:")]
    if choice and choice != "none":
        opts.append(f"compose:{choice}")
    gs.set_strv("xkb-options", opts)
    return True


def list_custom_keybindings() -> list[dict[str, str]]:
    mk = open_gsettings("org.gnome.settings-daemon.plugins.media-keys")
    if mk is None or not gsettings_has_key(mk, "custom-keybindings"):
        return []
    paths = mk.get_strv("custom-keybindings") or []
    out: list[dict[str, str]] = []
    for p in paths:
        ck = open_gsettings("org.gnome.settings-daemon.plugins.media-keys.custom-keybinding", path=p)
        if ck is None:
            continue
        out.append({
            "path": p,
            "name": ck.get_string("name") or "",
            "command": ck.get_string("command") or "",
            "binding": ck.get_string("binding") or "",
        })
    return out


def add_custom_keybinding(name: str, command: str, binding: str) -> bool:
    mk = open_gsettings("org.gnome.settings-daemon.plugins.media-keys")
    if mk is None:
        return False
    paths = list(mk.get_strv("custom-keybindings") or [])
    idx = 0
    while f"/org/gnome/settings-daemon/plugins/media-keys/custom-keybindings/custom{idx}/" in paths:
        idx += 1
    new_path = f"/org/gnome/settings-daemon/plugins/media-keys/custom-keybindings/custom{idx}/"
    ck = open_gsettings("org.gnome.settings-daemon.plugins.media-keys.custom-keybinding", path=new_path)
    if ck is None:
        return False
    ck.set_string("name", name.strip())
    ck.set_string("command", command.strip())
    ck.set_string("binding", binding.strip())
    paths.append(new_path)
    mk.set_strv("custom-keybindings", paths)
    return True


def remove_custom_keybinding(path: str) -> bool:
    mk = open_gsettings("org.gnome.settings-daemon.plugins.media-keys")
    if mk is None:
        return False
    paths = [p for p in (mk.get_strv("custom-keybindings") or []) if p != path]
    mk.set_strv("custom-keybindings", paths)
    return True


def parse_lpstat_printers(raw_p: str, raw_d: str) -> list[dict[str, Any]]:
    """Parse `lpstat -p` and `lpstat -d` (under LC_ALL=C) into structured printer dicts."""
    default_name = ""
    for ln in (raw_d or "").splitlines():
        if ":" in ln:
            default_name = ln.split(":", 1)[1].strip()
            break

    printers: list[dict[str, Any]] = []
    for ln in (raw_p or "").splitlines():
        s = ln.strip()
        if s.startswith("printer "):
            parts = s.split()
            if len(parts) >= 2:
                pname = parts[1].strip()
                printers.append({
                    "name": pname,
                    "status": " ".join(parts[2:]).strip("."),
                    "is_default": (pname == default_name),
                })
    return printers


def list_cups_printers(*, runner: Optional[Callable[..., Any]] = None) -> list[dict[str, Any]]:
    if runner is None and not shutil.which("lpstat"):
        return []
    rp = run_command(["lpstat", "-p"], timeout=6, runner=runner, env_c=True)
    rd = run_command(["lpstat", "-d"], timeout=6, runner=runner, env_c=True)
    if rp.returncode != 0:
        return []
    return parse_lpstat_printers(rp.stdout or "", rd.stdout or "")


def set_default_printer(name: str, *, runner: Optional[Callable[..., Any]] = None) -> bool:
    return run_command(["lpoptions", "-d", name], timeout=8, runner=runner, env_c=True).returncode == 0


def delete_printer(name: str, *, runner: Optional[Callable[..., Any]] = None) -> bool:
    return run_command(["pkexec", "lpadmin", "-x", name], timeout=25, runner=runner, env_c=True).returncode == 0
