# -*- coding: utf-8 -*-
"""System language (AccountsService D-Bus), region format, and Date/Time/Timezone (timedate1 D-Bus) backend."""

from __future__ import annotations

import os
from typing import Any, Callable, Optional

from gi.repository import Gio, GLib

from utils import open_gsettings, run_command

SADEEM_CORE_LOCALES: list[tuple[str, str]] = [
    ("ar_EG.UTF-8", "العربية (مصر)"),
    ("en_US.UTF-8", "English (United States)"),
    ("fr_FR.UTF-8", "Français (France)"),
    ("es_ES.UTF-8", "Español (España)"),
    ("de_DE.UTF-8", "Deutsch (Deutschland)"),
    ("tr_TR.UTF-8", "Türkçe (Türkiye)"),
    ("ru_RU.UTF-8", "Русский (Россия)"),
    ("pt_BR.UTF-8", "Português (Brasil)"),
    ("it_IT.UTF-8", "Italiano (Italia)"),
    ("zh_CN.UTF-8", "简体中文 (中国)"),
    ("hi_IN.UTF-8", "हिन्दी (भारत)"),
    ("ur_PK.UTF-8", "اردو (پاکستان)"),
    ("ms_MY.UTF-8", "Bahasa Melayu (Malaysia)"),
    ("id_ID.UTF-8", "Bahasa Indonesia (Indonesia)"),
    ("fa_IR.UTF-8", "فارسی / دری (Persian / Dari)"),
    ("ps_AF.UTF-8", "پښتو (افغانستان)"),
    ("uz_UZ.UTF-8", "Oʻzbekcha (Oʻzbekiston / Afgʻoniston)"),
    ("tk_TM.UTF-8", "Türkmençe (Türkmenistan / Owganystan)"),
]


def list_available_locales(*, runner: Optional[Callable[..., Any]] = None) -> list[tuple[str, str]]:
    """Return searchable locale tuples `(code, display_label)` combining core 18 + `locale -a`."""
    core_map = {code.lower(): (code, label) for code, label in SADEEM_CORE_LOCALES}
    out: list[tuple[str, str]] = list(SADEEM_CORE_LOCALES)
    seen = {code.lower() for code, _lbl in out}

    res = run_command(["locale", "-a"], timeout=5, runner=runner, env_c=True)
    if res.returncode == 0 and res.stdout:
        for ln in res.stdout.splitlines():
            raw = ln.strip()
            if not raw or raw in ("C", "POSIX", "C.utf8", "C.UTF-8"):
                continue
            norm = raw.replace(".utf8", ".UTF-8")
            low = norm.lower()
            if low in core_map or low in seen or not norm.endswith(".UTF-8"):
                continue
            seen.add(low)
            out.append((norm, norm))
    return out


def get_current_user_language() -> str:
    """Read current user's Language from org.freedesktop.Accounts.User or environment."""
    uid = os.getuid() if hasattr(os, "getuid") else 1000
    try:
        bus = Gio.bus_get_sync(Gio.BusType.SYSTEM, None)
        acc = Gio.DBusProxy.new_sync(
            bus, Gio.DBusProxyFlags.NONE, None, "org.freedesktop.Accounts", "/org/freedesktop/Accounts", "org.freedesktop.Accounts", None
        )
        upath = acc.call_sync("FindUserById", GLib.Variant("(x)", (uid,)), Gio.DBusCallFlags.NONE, 2000, None).unpack()[0]
        prop = Gio.DBusProxy.new_sync(
            bus, Gio.DBusProxyFlags.NONE, None, "org.freedesktop.Accounts", upath, "org.freedesktop.DBus.Properties", None
        )
        lang = str(
            prop.call_sync(
                "Get", GLib.Variant("(ss)", ("org.freedesktop.Accounts.User", "Language")), Gio.DBusCallFlags.NONE, 2000, None
            ).unpack()[0]
        ).strip()
        if lang:
            return lang
    except Exception:
        pass
    return os.environ.get("LC_ALL") or os.environ.get("LANG") or "en_US.UTF-8"


def set_current_user_language(locale_code: str) -> tuple[bool, str]:
    """Set active user UI language cleanly via org.freedesktop.Accounts.User.SetLanguage."""
    clean = (locale_code or "").strip()
    if not clean:
        return False, "Empty locale"
    uid = os.getuid() if hasattr(os, "getuid") else 1000
    try:
        bus = Gio.bus_get_sync(Gio.BusType.SYSTEM, None)
        acc = Gio.DBusProxy.new_sync(
            bus, Gio.DBusProxyFlags.NONE, None, "org.freedesktop.Accounts", "/org/freedesktop/Accounts", "org.freedesktop.Accounts", None
        )
        upath = acc.call_sync("FindUserById", GLib.Variant("(x)", (uid,)), Gio.DBusCallFlags.NONE, 3000, None).unpack()[0]
        u_proxy = Gio.DBusProxy.new_sync(
            bus, Gio.DBusProxyFlags.NONE, None, "org.freedesktop.Accounts", upath, "org.freedesktop.Accounts.User", None
        )
        u_proxy.call_sync("SetLanguage", GLib.Variant("(s)", (clean,)), Gio.DBusCallFlags.NONE, 4000, None)
        return True, ""
    except Exception as exc:
        return False, str(exc)


def get_timedate_status() -> dict[str, Any]:
    """Read Timezone & NTP automatic time sync from org.freedesktop.timedate1."""
    try:
        bus = Gio.bus_get_sync(Gio.BusType.SYSTEM, None)
        prop = Gio.DBusProxy.new_sync(
            bus, Gio.DBusProxyFlags.NONE, None, "org.freedesktop.timedate1", "/org/freedesktop/timedate1", "org.freedesktop.DBus.Properties", None
        )
        all_p = prop.call_sync(
            "GetAll", GLib.Variant("(s)", ("org.freedesktop.timedate1",)), Gio.DBusCallFlags.NONE, 2000, None
        ).unpack()[0]
        return {
            "timezone": str(all_p.get("Timezone") or "UTC"),
            "ntp": bool(all_p.get("NTP")),
            "can_ntp": bool(all_p.get("CanNTP", True)),
        }
    except Exception:
        return {"timezone": "UTC", "ntp": True, "can_ntp": False}


def set_ntp_enabled(enabled: bool, *, runner: Optional[Callable[..., Any]] = None) -> bool:
    try:
        bus = Gio.bus_get_sync(Gio.BusType.SYSTEM, None)
        td = Gio.DBusProxy.new_sync(
            bus, Gio.DBusProxyFlags.NONE, None, "org.freedesktop.timedate1", "/org/freedesktop/timedate1", "org.freedesktop.timedate1", None
        )
        td.call_sync("SetNTP", GLib.Variant("(bb)", (bool(enabled), True)), Gio.DBusCallFlags.NONE, 6000, None)
        return True
    except Exception:
        return run_command(["timedatectl", "set-ntp", "true" if enabled else "false"], timeout=8, runner=runner, env_c=True).returncode == 0


def list_timezones(*, runner: Optional[Callable[..., Any]] = None) -> list[str]:
    res = run_command(["timedatectl", "list-timezones"], timeout=8, runner=runner, env_c=True)
    if res.returncode == 0 and res.stdout:
        return [ln.strip() for ln in res.stdout.splitlines() if ln.strip()]
    return ["UTC", "Africa/Cairo", "Asia/Riyadh", "Asia/Dubai", "Europe/London", "America/New_York"]


def set_system_timezone(tz: str, *, runner: Optional[Callable[..., Any]] = None) -> bool:
    clean = (tz or "").strip()
    if not clean:
        return False
    try:
        bus = Gio.bus_get_sync(Gio.BusType.SYSTEM, None)
        td = Gio.DBusProxy.new_sync(
            bus, Gio.DBusProxyFlags.NONE, None, "org.freedesktop.timedate1", "/org/freedesktop/timedate1", "org.freedesktop.timedate1", None
        )
        td.call_sync("SetTimezone", GLib.Variant("(sb)", (clean, True)), Gio.DBusCallFlags.NONE, 6000, None)
        return True
    except Exception:
        return run_command(["timedatectl", "set-timezone", clean], timeout=8, runner=runner, env_c=True).returncode == 0


def get_region_locale() -> str:
    gs = open_gsettings("org.gnome.system.locale")
    if gs is not None:
        return gs.get_string("region") or ""
    return ""


def set_region_locale(region_code: str) -> bool:
    gs = open_gsettings("org.gnome.system.locale")
    if gs is None:
        return False
    gs.set_string("region", (region_code or "").strip())
    return True


def request_session_logout(*, runner: Optional[Callable[..., Any]] = None) -> bool:
    """Trigger immediate clean GNOME session logout (without a redundant second prompt)."""
    if runner is None:
        try:
            bus = Gio.bus_get_sync(Gio.BusType.SESSION, None)
            sm = Gio.DBusProxy.new_sync(
                bus,
                Gio.DBusProxyFlags.NONE,
                None,
                "org.gnome.SessionManager",
                "/org/gnome/SessionManager",
                "org.gnome.SessionManager",
                None,
            )
            # mode=1: No confirmation dialog (user already confirmed in our AlertDialog)
            sm.call_sync("Logout", GLib.Variant("(u)", (1,)), Gio.DBusCallFlags.NONE, 3000, None)
            return True
        except Exception:
            pass
    res = run_command(["gnome-session-quit", "--logout", "--no-prompt"], timeout=5, runner=runner, env_c=True)
    return res.returncode == 0
