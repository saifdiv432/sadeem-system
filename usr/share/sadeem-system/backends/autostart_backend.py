# -*- coding: utf-8 -*-
"""Autostart (.desktop) management backend for Sadeem Settings."""

from __future__ import annotations

import os
import re
from typing import Any, Optional

from gi.repository import Gio, GLib

from utils import atomic_write_text

SYSTEM_AUTOSTART_DIR = "/etc/xdg/autostart"
USER_AUTOSTART_DIR = os.path.expanduser("~/.config/autostart")

_FILENAME_SAFE_RE = re.compile(r"[^a-zA-Z0-9._-]+")

SYSTEM_AGENT_PATTERNS = (
    "at-spi",
    "geoclue",
    "tracker",
    "localsearch",
    "orca",
    "spice-vdagent",
    "vmware-user",
    "vboxclient",
    "xdg-user-dirs",
    "user-dirs-update-gtk",
    "org.gnome.settingsdaemon",
    "evolution-alarm-notify",
    "nvidia-settings",
)


def is_system_autostart_agent(
    filename: str,
    parsed: dict[str, Any],
    *,
    is_user_dir: bool = False,
) -> bool:
    """Return True if an /etc/xdg/autostart entry is an internal system agent/daemon."""
    if is_user_dir:
        return False
    if parsed.get("nodisplay"):
        return True
    if parsed.get("autostart_phase"):
        return True
    exec_cmd = str(parsed.get("exec") or "").lower()
    if "/usr/libexec/" in exec_cmd or "/usr/lib/systemd/" in exec_cmd:
        return True
    low_fn = filename.lower()
    for pat in SYSTEM_AGENT_PATTERNS:
        if pat in low_fn or pat in exec_cmd:
            return True
    return False


def _parse_desktop_file(path: str) -> dict[str, Any]:
    kf = GLib.KeyFile.new()
    kf.load_from_file(path, GLib.KeyFileFlags.NONE)
    group = "Desktop Entry"
    if not kf.has_group(group):
        return {}

    def _str(key: str, default: str = "") -> str:
        try:
            return kf.get_string(group, key) or default
        except Exception:
            return default

    def _loc(key: str, default: str = "") -> str:
        try:
            return kf.get_locale_string(group, key, None) or _str(key, default)
        except Exception:
            return _str(key, default)

    def _bool(key: str, default: bool) -> bool:
        try:
            return bool(kf.get_boolean(group, key))
        except Exception:
            return default

    hidden = _bool("Hidden", False)
    gnome_enabled = _bool("X-GNOME-Autostart-enabled", True)
    return {
        "name": _loc("Name") or os.path.splitext(os.path.basename(path))[0],
        "comment": _loc("Comment"),
        "exec": _str("Exec"),
        "icon": _str("Icon") or "application-x-executable-symbolic",
        "hidden": hidden,
        "enabled": (not hidden) and gnome_enabled,
        "nodisplay": _bool("NoDisplay", False),
        "autostart_phase": _str("X-GNOME-Autostart-Phase"),
    }


def list_autostart_entries(
    *,
    user_dir: str = USER_AUTOSTART_DIR,
    system_dir: str = SYSTEM_AUTOSTART_DIR,
    include_system_agents: bool = False,
) -> list[dict[str, Any]]:
    """
    Return merged list of user + user-visible system autostart apps.
    Filters out dangerous/internal OS agents (AT-SPI, Geoclue, Tracker, Orca, NoDisplay, etc.).
    """
    merged: dict[str, dict[str, Any]] = {}
    filtered_system_files: set[str] = set()

    for is_user, base_dir in ((False, system_dir), (True, user_dir)):
        if not os.path.isdir(base_dir):
            continue
        for fn in sorted(os.listdir(base_dir)):
            if not fn.endswith(".desktop"):
                continue
            full = os.path.join(base_dir, fn)
            if not os.path.isfile(full):
                continue
            try:
                parsed = _parse_desktop_file(full)
            except Exception:
                continue
            if not parsed or not parsed.get("exec"):
                continue
            if not is_user and not include_system_agents and is_system_autostart_agent(fn, parsed, is_user_dir=False):
                filtered_system_files.add(fn)
                continue
            if is_user and fn in filtered_system_files and not include_system_agents:
                continue
            was_system = (fn in merged) and not merged[fn].get("is_user_only", False)
            merged[fn] = {
                "filename": fn,
                "path": full,
                "name": parsed["name"],
                "comment": parsed["comment"],
                "exec": parsed["exec"],
                "icon": parsed["icon"],
                "enabled": parsed["enabled"],
                "source": "user" if (is_user and not was_system) else "system",
                "is_user_only": is_user and not was_system,
            }

    return sorted(merged.values(), key=lambda e: str(e["name"]).lower())


def _safe_desktop_filename(filename: str) -> str:
    if not filename or "/" in filename or "\\" in filename or ".." in filename:
        raise ValueError(f"Unsafe autostart desktop filename: {filename!r}")
    if not filename.endswith(".desktop"):
        raise ValueError(f"Autostart filename must end with .desktop: {filename!r}")
    return filename


def set_autostart_enabled(
    filename: str,
    enabled: bool,
    *,
    user_dir: str = USER_AUTOSTART_DIR,
    system_dir: str = SYSTEM_AUTOSTART_DIR,
) -> str:
    """Enable or disable an autostart .desktop entry atomically in user_dir."""
    fn = _safe_desktop_filename(filename)
    os.makedirs(user_dir, exist_ok=True)
    user_path = os.path.join(user_dir, fn)
    sys_path = os.path.join(system_dir, fn)

    source_path = user_path if os.path.isfile(user_path) else sys_path
    kf = GLib.KeyFile.new()
    if os.path.isfile(source_path):
        kf.load_from_file(source_path, GLib.KeyFileFlags.KEEP_COMMENTS | GLib.KeyFileFlags.KEEP_TRANSLATIONS)
    else:
        kf.set_string("Desktop Entry", "Type", "Application")
        kf.set_string("Desktop Entry", "Name", os.path.splitext(fn)[0])

    kf.set_boolean("Desktop Entry", "Hidden", not bool(enabled))
    kf.set_boolean("Desktop Entry", "X-GNOME-Autostart-enabled", bool(enabled))
    data, _length = kf.to_data()
    atomic_write_text(user_path, data)
    return user_path


def add_autostart_app(
    name: str,
    exec_cmd: str,
    comment: str = "",
    icon: str = "application-x-executable-symbolic",
    *,
    user_dir: str = USER_AUTOSTART_DIR,
    preferred_filename: Optional[str] = None,
) -> dict[str, Any]:
    """Create an autostart .desktop entry atomically inside ~/.config/autostart."""
    clean_name = name.strip()
    clean_exec = exec_cmd.strip()
    if not clean_name or not clean_exec:
        raise ValueError("Application name and command must not be empty")
    if "\n" in clean_name or "\n" in clean_exec or "\n" in comment:
        raise ValueError("Newlines are not allowed in autostart fields")

    os.makedirs(user_dir, exist_ok=True)
    if preferred_filename and preferred_filename.endswith(".desktop") and "/" not in preferred_filename:
        candidate = preferred_filename
    else:
        slug = _FILENAME_SAFE_RE.sub("-", clean_name.lower()).strip("-") or "custom-app"
        base_fn = f"sadeem-custom-{slug}"
        candidate = f"{base_fn}.desktop"
        counter = 2
        while os.path.exists(os.path.join(user_dir, candidate)):
            candidate = f"{base_fn}-{counter}.desktop"
            counter += 1

    kf = GLib.KeyFile.new()
    kf.set_string("Desktop Entry", "Type", "Application")
    kf.set_string("Desktop Entry", "Name", clean_name)
    kf.set_string("Desktop Entry", "Exec", clean_exec)
    if comment.strip():
        kf.set_string("Desktop Entry", "Comment", comment.strip())
    if icon.strip():
        kf.set_string("Desktop Entry", "Icon", icon.strip())
    kf.set_boolean("Desktop Entry", "X-GNOME-Autostart-enabled", True)
    kf.set_boolean("Desktop Entry", "Hidden", False)
    data, _len = kf.to_data()

    dest = os.path.join(user_dir, candidate)
    atomic_write_text(dest, data)
    return {
        "filename": candidate,
        "path": dest,
        "name": clean_name,
        "comment": comment.strip(),
        "exec": clean_exec,
        "icon": icon.strip(),
        "enabled": True,
        "source": "user",
        "is_user_only": True,
    }


def add_autostart_from_app_info(
    app_info: Gio.AppInfo,
    *,
    user_dir: str = USER_AUTOSTART_DIR,
) -> dict[str, Any]:
    """Create an autostart .desktop entry from a Gio.AppInfo desktop application."""
    name = app_info.get_display_name() or app_info.get_name() or "Application"
    cmd = app_info.get_commandline() or app_info.get_executable() or ""
    desc = app_info.get_description() or ""
    gicon = app_info.get_icon()
    icon_str = gicon.to_string() if gicon else "application-x-executable-symbolic"
    app_id = app_info.get_id() or ""
    return add_autostart_app(
        name=name,
        exec_cmd=cmd,
        comment=desc,
        icon=icon_str or "application-x-executable-symbolic",
        user_dir=user_dir,
        preferred_filename=(app_id if app_id.endswith(".desktop") else None),
    )


def remove_user_autostart(filename: str, *, user_dir: str = USER_AUTOSTART_DIR) -> bool:
    """Remove a user-created autostart file safely inside user_dir."""
    fn = _safe_desktop_filename(filename)
    target = os.path.join(user_dir, fn)
    real_base = os.path.realpath(user_dir)
    real_target = os.path.realpath(target)
    if not real_target.startswith(real_base + os.sep):
        raise ValueError("Path escapes user autostart directory")
    if os.path.isfile(real_target):
        os.unlink(real_target)
        return True
    return False
