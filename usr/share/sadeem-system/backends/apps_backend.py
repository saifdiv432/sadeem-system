# -*- coding: utf-8 -*-
"""Default applications, GNOME notifications, and Flatpak permissions backend."""

from __future__ import annotations

import os
import re
import shutil
from typing import Any, Callable, Optional

from gi.repository import Gio

from utils import open_gsettings, run_command

APP_ID_RE = re.compile(r"^[A-Za-z0-9_.-]+$")

DEFAULT_APP_ROLES: list[tuple[str, str, tuple[str, ...]]] = [
    ("apps_role_web", "x-scheme-handler/https", ("x-scheme-handler/http", "x-scheme-handler/https", "text/html")),
    ("apps_role_mail", "x-scheme-handler/mailto", ("x-scheme-handler/mailto",)),
    ("apps_role_calendar", "text/calendar", ("text/calendar",)),
    ("apps_role_music", "audio/mpeg", ("audio/mpeg", "audio/flac", "audio/ogg", "audio/x-wav")),
    ("apps_role_video", "video/mp4", ("video/mp4", "video/x-matroska", "video/webm")),
    ("apps_role_photos", "image/jpeg", ("image/jpeg", "image/png", "image/webp")),
]


def get_apps_for_role(primary_mime: str) -> tuple[list[Gio.AppInfo], int]:
    """Return candidate Gio.AppInfo objects for MIME type and currently selected index."""
    candidates = Gio.AppInfo.get_all_for_type(primary_mime) or []
    current = Gio.AppInfo.get_default_for_type(primary_mime, False)
    cur_id = current.get_id() if current else ""
    sel_idx = 0
    deduped: list[Gio.AppInfo] = []
    seen: set[str] = set()
    for app in candidates:
        aid = app.get_id() or ""
        if aid and aid in seen:
            continue
        if aid:
            seen.add(aid)
        if cur_id and aid == cur_id:
            sel_idx = len(deduped)
        deduped.append(app)
    return deduped, sel_idx


def set_default_app_for_mimes(app_info: Gio.AppInfo, mime_types: tuple[str, ...]) -> bool:
    ok = True
    for mime in mime_types:
        try:
            app_info.set_as_default_for_type(mime)
        except Exception:
            ok = False
    return ok


def list_notification_apps() -> list[dict[str, Any]]:
    """List GNOME per-app notification schemas and active toggle status."""
    notif = open_gsettings("org.gnome.desktop.notifications")
    if notif is None:
        return []
    out: list[dict[str, Any]] = []
    for child in notif.get_strv("application-children") or []:
        path = f"/org/gnome/desktop/notifications/application/{child}/"
        child_gs = open_gsettings("org.gnome.desktop.notifications.application", path=path)
        if child_gs is None:
            continue
        app_id = child_gs.get_string("application-id") or f"{child}.desktop"
        app_info = None
        try:
            app_info = Gio.DesktopAppInfo.new(app_id)
        except Exception:
            app_info = None
        name = app_info.get_display_name() if app_info else app_id.removesuffix(".desktop")
        out.append({
            "child_id": child,
            "app_id": app_id,
            "name": name,
            "settings": child_gs,
            "enabled": bool(child_gs.get_boolean("enable")),
        })
    return sorted(out, key=lambda item: str(item["name"]).lower())


def validate_flatpak_app_id(app_id: str) -> str:
    clean = (app_id or "").strip()
    if not clean or "." not in clean or not APP_ID_RE.fullmatch(clean):
        raise ValueError(f"Invalid Flatpak application ID: {app_id!r}")
    return clean


def list_installed_flatpaks(*, runner: Optional[Callable[..., Any]] = None) -> list[dict[str, str]]:
    """List installed Flatpak applications (app_id, name)."""
    if runner is None and not shutil.which("flatpak"):
        return []
    res = run_command(
        ["flatpak", "list", "--app", "--columns=application,name"],
        timeout=12,
        runner=runner,
    )
    if res.returncode != 0 or not res.stdout:
        return []
    apps: list[dict[str, str]] = []
    for line in res.stdout.splitlines():
        parts = line.split("\t", 1)
        if len(parts) == 2:
            aid, name = parts[0].strip(), parts[1].strip()
        else:
            tokens = line.split(None, 1)
            if not tokens:
                continue
            aid = tokens[0].strip()
            name = tokens[1].strip() if len(tokens) > 1 else aid
        if aid and "." in aid:
            apps.append({"id": aid, "name": name or aid})
    return sorted(apps, key=lambda a: a["name"].lower())


def parse_flatpak_effective_permissions(metadata_text: str) -> dict[str, bool]:
    """Parse `flatpak info --show-permissions` output into simplified boolean flags."""
    shared: set[str] = set()
    devices: set[str] = set()
    filesystems: set[str] = set()

    in_context = False
    for raw_line in (metadata_text or "").splitlines():
        line = raw_line.strip()
        if not line or line.startswith("#"):
            continue
        if line.startswith("["):
            in_context = (line == "[Context]")
            continue
        if not in_context or "=" not in line:
            continue
        key, val = line.split("=", 1)
        items = [x.strip() for x in val.split(";") if x.strip()]
        if key == "shared":
            shared.update(items)
        elif key == "devices":
            devices.update(items)
        elif key == "filesystems":
            filesystems.update(items)

    return {
        "network": "network" in shared,
        "home": ("home" in filesystems) or ("host" in filesystems),
        "gpu": ("dri" in devices) or ("all" in devices),
    }


def get_flatpak_permissions(
    app_id: str,
    *,
    runner: Optional[Callable[..., Any]] = None,
) -> dict[str, bool]:
    clean_id = validate_flatpak_app_id(app_id)
    res = run_command(
        ["flatpak", "info", "--show-permissions", clean_id],
        timeout=10,
        runner=runner,
    )
    if res.returncode != 0:
        return {"network": False, "home": False, "gpu": False}
    return parse_flatpak_effective_permissions(res.stdout or "")


def set_flatpak_permission(
    app_id: str,
    perm_key: str,
    enabled: bool,
    *,
    runner: Optional[Callable[..., Any]] = None,
) -> bool:
    """Toggle one simplified permission (`network`, `home`, `gpu`) via flatpak override --user."""
    clean_id = validate_flatpak_app_id(app_id)
    flag_map = {
        "network": ("--share=network", "--unshare=network"),
        "home": ("--filesystem=home", "--nofilesystem=home"),
        "gpu": ("--device=dri", "--nodevice=dri"),
    }
    if perm_key not in flag_map:
        raise ValueError(f"Unsupported permission key: {perm_key!r}")
    flag = flag_map[perm_key][0] if enabled else flag_map[perm_key][1]
    res = run_command(
        ["flatpak", "override", "--user", flag, clean_id],
        timeout=15,
        runner=runner,
    )
    return res.returncode == 0
