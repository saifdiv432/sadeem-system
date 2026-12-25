# -*- coding: utf-8 -*-
"""Default applications, GNOME notifications, and Flatpak permissions backend."""

from __future__ import annotations

import os
import re
import shutil
from typing import Any, Callable, Optional

from gi.repository import Gio

try:
    import gi
    gi.require_version("GioUnix", "2.0")
    from gi.repository import GioUnix
except Exception:
    GioUnix = None  # type: ignore[assignment]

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
            if GioUnix is not None and hasattr(GioUnix, "DesktopAppInfo"):
                app_info = GioUnix.DesktopAppInfo.new(app_id)
            else:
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
    has_network = False
    has_home_explicit = False
    has_host = False
    has_dri = False
    has_all_dev = False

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
        key = key.strip()
        items = [x.strip() for x in val.split(";") if x.strip()]
        if key == "shared":
            for item in items:
                if item == "network":
                    has_network = True
                elif item == "!network":
                    has_network = False
        elif key == "devices":
            for item in items:
                if item == "dri":
                    has_dri = True
                elif item == "!dri":
                    has_dri = False
                elif item == "all":
                    has_all_dev = True
                elif item == "!all":
                    has_all_dev = False
        elif key == "filesystems":
            for item in items:
                is_neg = item.startswith("!")
                tok = item[1:] if is_neg else item
                if ":" in tok:
                    base, suffix = tok.rsplit(":", 1)
                    if suffix in ("ro", "rw", "create"):
                        tok = base
                if tok == "home":
                    has_home_explicit = not is_neg
                elif tok == "host":
                    has_host = not is_neg

    return {
        "network": has_network,
        "home": has_home_explicit or has_host,
        "gpu": has_dri or has_all_dev,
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


def list_installed_desktop_apps(flatpaks: Optional[list[dict[str, str]]] = None) -> list[dict[str, Any]]:
    """Return deduplicated sorted visible desktop applications (`Gio.AppInfo.get_all()`)."""
    fp_ids = {f["id"] for f in (flatpaks if flatpaks is not None else []) if f.get("id")}
    apps: list[dict[str, Any]] = []
    seen_ids: set[str] = set()
    for app_info in Gio.AppInfo.get_all() or []:
        try:
            if not app_info.should_show():
                continue
        except Exception:
            continue
        aid = (app_info.get_id() or "").strip()
        if aid and aid in seen_ids:
            continue
        if aid:
            seen_ids.add(aid)

        name = app_info.get_display_name() or app_info.get_name() or aid.removesuffix(".desktop") or "?"
        desc = (app_info.get_description() or "").strip()
        cmd = (app_info.get_commandline() or "").strip()
        stem = aid.removesuffix(".desktop")
        is_flatpak = (
            stem in fp_ids
            or "flatpak run" in cmd
            or "/app/" in cmd
        )
        flatpak_id = stem if (is_flatpak and "." in stem) else ""
        apps.append({
            "id": aid or name,
            "name": name,
            "description": desc,
            "gicon": app_info.get_icon(),
            "app_info": app_info,
            "is_flatpak": is_flatpak,
            "flatpak_id": flatpak_id,
        })
    return sorted(apps, key=lambda x: str(x["name"]).lower())


def find_notification_settings_for_app(app_id: str) -> Optional[Gio.Settings]:
    """Return per-app notification GSettings node matching desktop ID if registered."""
    notif = open_gsettings("org.gnome.desktop.notifications")
    if notif is None:
        return None
    norm = (app_id or "").strip().lower()
    stem = norm.removesuffix(".desktop")
    for child in notif.get_strv("application-children") or []:
        path = f"/org/gnome/desktop/notifications/application/{child}/"
        child_gs = open_gsettings("org.gnome.desktop.notifications.application", path=path)
        if child_gs is None:
            continue
        cand_id = (child_gs.get_string("application-id") or f"{child}.desktop").strip().lower()
        if cand_id == norm or cand_id.removesuffix(".desktop") == stem or child.lower() == stem:
            return child_gs
    return None
