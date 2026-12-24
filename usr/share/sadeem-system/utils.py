# -*- coding: utf-8 -*-
"""Shared utilities, atomic file I/O, safe GSettings helpers, UI binders, and CLI parsing."""

from __future__ import annotations

import atexit
from concurrent.futures import ThreadPoolExecutor
import json
import os
import shutil
import subprocess
import tempfile
from typing import Any, Callable, Iterable, Optional

_BG_EXECUTOR = ThreadPoolExecutor(max_workers=4, thread_name_prefix="sadeem-bg")


def submit_bg(fn: Callable[..., Any], *args: Any, **kwargs: Any) -> Any:
    """Submit a non-UI blocking operation to the shared background ThreadPoolExecutor."""
    try:
        return _BG_EXECUTOR.submit(fn, *args, **kwargs)
    except RuntimeError:
        return None


def shutdown_bg_executor(*, wait: bool = False) -> None:
    """Shut down the shared background ThreadPoolExecutor cleanly on app exit."""
    try:
        _BG_EXECUTOR.shutdown(wait=wait, cancel_futures=True)
    except Exception:
        pass


atexit.register(shutdown_bg_executor)

import gi

gi.require_version("Gtk", "4.0")
gi.require_version("Adw", "1")
from gi.repository import Adw, Gdk, Gio, GLib, Gtk

SADEEM_MENU_SCHEMA_ID = "org.sadeem.menu"
SADEEM_BAR_SCHEMA_ID = "org.sadeem.bar"

SADEEM_MENU_BOUND_KEYS = (
    "menu-layout",
    "menu-width",
    "menu-height",
    "icon-size-level",
    "menu-opacity",
    "show-all-apps-sidebar",
    "auto-categorize",
    "disabled-smart-groups",
    "show-most-used",
    "most-used-count",
    "show-recently-installed",
    "recently-installed-count",
    "show-power-buttons",
    "bind-super-key",
    "layout-config",
)

SADEEM_BAR_RESET_KEYS = (
    "layout-mode",
    "position",
    "floating",
    "floating-margin",
    "corner-radius-preset",
    "corner-radius-custom",
    "icon-size",
    "opacity",
    "indicator-style",
    "show-apps-button",
    "show-trash",
    "show-desktop",
    "visibility-mode",
    "hide-corner-mode",
    "click-action",
    "middle-click-action",
    "scroll-action",
    "dynamic-opacity",
    "window-previews",
    "isolate-workspaces",
    "multi-monitor-mode",
    "isolate-monitors",
)

ALL_SIDEBAR_TABS = (
    "network",
    "bluetooth",
    "appearance",
    "desktop",
    "bar",
    "menu",
    "displays",
    "sound",
    "power",
    "devices",
    "language",
    "apps",
    "privacy",
    "system",
    "about",
)

VALID_CLI_TABS = ALL_SIDEBAR_TABS + ("colors", "updates", "drivers")


def atomic_write_bytes(path: str, data: bytes, mode: int = 0o644) -> None:
    """Write bytes atomically using a temporary file and os.replace."""
    abs_path = os.path.abspath(os.path.expanduser(path))
    parent = os.path.dirname(abs_path)
    os.makedirs(parent, exist_ok=True)
    fd, tmp_path = tempfile.mkstemp(prefix=".sadeem-", dir=parent)
    try:
        with os.fdopen(fd, "wb") as f:
            f.write(data)
            f.flush()
            os.fsync(f.fileno())
        os.chmod(tmp_path, mode)
        os.replace(tmp_path, abs_path)
    except Exception:
        try:
            if os.path.exists(tmp_path):
                os.unlink(tmp_path)
        except OSError:
            pass
        raise


def atomic_write_text(path: str, text: str, mode: int = 0o644) -> None:
    """Write UTF-8 text atomically using tempfile + os.replace."""
    atomic_write_bytes(path, text.encode("utf-8"), mode=mode)


def run_command(
    cmd: list[str],
    *,
    timeout: int = 15,
    runner: Optional[Callable[..., Any]] = None,
    env_c: bool = False,
) -> subprocess.CompletedProcess:
    """Execute a subprocess safely with DEVNULL stdin and drained captured output."""
    run_fn = runner or subprocess.run
    kwargs: dict[str, Any] = {
        "stdin": subprocess.DEVNULL,
        "capture_output": True,
        "text": True,
        "timeout": timeout,
        "check": False,
    }
    if env_c:
        env = os.environ.copy()
        env["LC_ALL"] = "C"
        env["LANG"] = "C"
        kwargs["env"] = env
    return run_fn(list(cmd), **kwargs)


def launch_detached(cmd: list[str]) -> bool:
    """Launch an application in the background without blocking or leaking FDs."""
    if not cmd:
        return False
    exe = cmd[0]
    if not (os.path.isabs(exe) and os.access(exe, os.X_OK)) and not shutil.which(exe):
        return False
    try:
        subprocess.Popen(
            list(cmd),
            stdin=subprocess.DEVNULL,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            start_new_session=True,
        )
        return True
    except Exception:
        return False


def open_sadeem_store(tab: Optional[str] = None) -> bool:
    """Launch sadeem-store (optionally targeting updates/drivers page)."""
    cmd = ["sadeem-store"]
    if tab in ("updates", "drivers"):
        cmd.append(f"--page={tab}")
    return launch_detached(cmd)


def parse_cli_details(args: Optional[Iterable[str]]) -> tuple[str, Optional[str], bool]:
    """
    Parse CLI args supporting --tab=X, --page=X, --tab X, --page X, --autostart.
    Returns (target_tab, redirect_store_tab, autostart).
    """
    tab = "appearance"
    redirect_store: Optional[str] = None
    autostart = False
    argv = list(args or [])
    for i, arg in enumerate(argv[1:], start=1):
        val: Optional[str] = None
        if arg.startswith("--page=") or arg.startswith("--tab="):
            val = arg.split("=", 1)[1].strip().lower()
        elif arg in ("--page", "--tab") and i + 1 < len(argv):
            val = argv[i + 1].strip().lower()
        elif arg == "--autostart":
            autostart = True

        if val is not None:
            if val == "colors":
                tab = "appearance"
            elif val in ("updates", "drivers"):
                redirect_store = val
            elif val in ALL_SIDEBAR_TABS:
                tab = val
    return tab, redirect_store, autostart


def parse_cli_subtab(args: Optional[Iterable[str]]) -> Optional[str]:
    """Parse optional --subtab=X or --subtab X CLI flag for segmented subpages."""
    argv = list(args or [])
    for i, arg in enumerate(argv[1:], start=1):
        if arg.startswith("--subtab="):
            val = arg.split("=", 1)[1].strip().lower()
            if val:
                return val
        elif arg == "--subtab" and i + 1 < len(argv):
            val = argv[i + 1].strip().lower()
            if val:
                return val
    return None


def parse_sadeem_system_cli_args(args: Optional[Iterable[str]]) -> tuple[str, bool]:
    """Compatibility helper returning (tab_or_store_target, autostart)."""
    tab, redirect_store, autostart = parse_cli_details(args)
    return (redirect_store if redirect_store else tab), autostart


def open_gsettings(
    schema_id: str,
    *,
    path: Optional[str] = None,
    schema_dir: Optional[str] = None,
    extra_dirs: Iterable[str] = (),
) -> Optional[Gio.Settings]:
    """Safely open a Gio.Settings instance only if its schema is installed."""
    try:
        default_source = Gio.SettingsSchemaSource.get_default()
        candidates: list[str] = []
        if schema_dir:
            candidates.append(schema_dir)
        env_dir = os.environ.get("GSETTINGS_SCHEMA_DIR")
        if env_dir:
            candidates.append(env_dir)
        candidates.extend(d for d in extra_dirs if d)

        for cand in candidates:
            if os.path.isfile(os.path.join(cand, "gschemas.compiled")):
                src = Gio.SettingsSchemaSource.new_from_directory(cand, default_source, False)
                schema = src.lookup(schema_id, True)
                if schema is not None:
                    return Gio.Settings.new_full(schema, None, path)

        if default_source is None:
            return None
        schema = default_source.lookup(schema_id, True)
        if schema is None:
            return None
        if path:
            return Gio.Settings.new_with_path(schema_id, path)
        return Gio.Settings.new(schema_id)
    except Exception:
        return None


def open_sadeem_menu_settings() -> Optional[Gio.Settings]:
    """Open org.sadeem.menu safely without aborting if schema is absent."""
    base_usr = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", ".."))
    extra = (
        os.path.join(base_usr, "share/gnome-shell/extensions/sadeem-menu@sadeem.os/schemas"),
        os.path.join(base_usr, "share/glib-2.0/schemas"),
    )
    return open_gsettings(SADEEM_MENU_SCHEMA_ID, extra_dirs=extra)


def open_sadeem_bar_settings(schema_dir: Optional[str] = None) -> Optional[Gio.Settings]:
    """Open org.sadeem.bar safely with extension/local schema directory fallback."""
    base_usr = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", ".."))
    extra = (
        os.path.join(base_usr, "share/gnome-shell/extensions/sadeem-bar@sadeem.os/schemas"),
        os.path.join(base_usr, "share/glib-2.0/schemas"),
    )
    return open_gsettings(SADEEM_BAR_SCHEMA_ID, schema_dir=schema_dir, extra_dirs=extra)


def gsettings_has_key(settings: Optional[Gio.Settings], key: str) -> bool:
    try:
        schema = settings.props.settings_schema if settings else None
        return bool(schema and schema.has_key(key))
    except Exception:
        return False


class SignalRegistry:
    """Tracks GSettings signal IDs and GLib timeout sources for clean window shutdown."""

    def __init__(self) -> None:
        self._gsettings_sigs: list[tuple[Gio.Settings, int]] = []
        self._timers: dict[str, int] = {}

    def connect(self, settings: Gio.Settings, signal_name: str, callback: Callable[..., Any]) -> int:
        sig_id = settings.connect(signal_name, callback)
        self._gsettings_sigs.append((settings, sig_id))
        return sig_id

    def schedule_debounce(self, key: str, delay_ms: int, fn: Callable[[], None]) -> None:
        old_id = self._timers.pop(key, 0)
        if old_id:
            try:
                GLib.source_remove(old_id)
            except Exception:
                pass

        def _fire() -> bool:
            self._timers.pop(key, None)
            fn()
            return GLib.SOURCE_REMOVE

        self._timers[key] = GLib.timeout_add(delay_ms, _fire)

    def clear_timers(self) -> None:
        for tid in list(self._timers.values()):
            if tid:
                try:
                    GLib.source_remove(tid)
                except Exception:
                    pass
        self._timers.clear()

    def cleanup(self) -> None:
        self.clear_timers()
        for gs, sig_id in self._gsettings_sigs:
            try:
                gs.disconnect(sig_id)
            except Exception:
                pass
        self._gsettings_sigs.clear()


def bind_switch_row(
    settings: Gio.Settings,
    key: str,
    switch_row: Adw.SwitchRow,
    *,
    inverted: bool = False,
    syncing: Optional[set[str]] = None,
    signals: Optional[SignalRegistry] = None,
    on_sync: Optional[Callable[[bool], None]] = None,
) -> None:
    """Two-way bind an Adw.SwitchRow to a boolean GSettings key."""
    if not gsettings_has_key(settings, key):
        switch_row.set_sensitive(False)
        return
    guard = syncing if syncing is not None else set()
    token = f"sw:{id(settings)}:{key}"

    def _from_settings(*_args: Any) -> None:
        if token in guard:
            return
        guard.add(token)
        try:
            raw = bool(settings.get_boolean(key))
            active = (not raw) if inverted else raw
            if bool(switch_row.get_active()) != active:
                switch_row.set_active(active)
            if on_sync:
                on_sync(active)
        finally:
            guard.discard(token)

    def _from_widget(*_args: Any) -> None:
        if token in guard:
            return
        guard.add(token)
        try:
            active = bool(switch_row.get_active())
            target = (not active) if inverted else active
            if bool(settings.get_boolean(key)) != target:
                settings.set_boolean(key, target)
            if on_sync:
                on_sync(active)
        finally:
            guard.discard(token)

    _from_settings()
    switch_row.connect("notify::active", _from_widget)
    if signals is not None:
        signals.connect(settings, f"changed::{key}", _from_settings)
    else:
        settings.connect(f"changed::{key}", _from_settings)


def bind_string_combo_row(
    settings: Gio.Settings,
    key: str,
    combo_row: Adw.ComboRow,
    values: tuple[str, ...] | list[str],
    *,
    syncing: Optional[set[str]] = None,
    signals: Optional[SignalRegistry] = None,
    on_sync: Optional[Callable[[str], None]] = None,
) -> None:
    """Two-way bind an Adw.ComboRow to a string GSettings key mapped to `values`."""
    if not gsettings_has_key(settings, key):
        combo_row.set_sensitive(False)
        if on_sync and values:
            on_sync(values[0])
        return
    guard = syncing if syncing is not None else set()
    token = f"strcombo:{id(settings)}:{key}"

    def _from_settings(*_args: Any) -> None:
        if token in guard:
            return
        guard.add(token)
        try:
            cur = settings.get_string(key)
            idx = values.index(cur) if cur in values else 0
            if int(combo_row.get_selected()) != idx:
                combo_row.set_selected(idx)
            if on_sync:
                on_sync(values[idx])
        finally:
            guard.discard(token)

    def _from_widget(*_args: Any) -> None:
        if token in guard:
            return
        guard.add(token)
        try:
            idx = max(0, min(len(values) - 1, int(combo_row.get_selected())))
            val = values[idx]
            if settings.get_string(key) != val:
                settings.set_string(key, val)
            if on_sync:
                on_sync(val)
        finally:
            guard.discard(token)

    _from_settings()
    combo_row.connect("notify::selected", _from_widget)
    if signals is not None:
        signals.connect(settings, f"changed::{key}", _from_settings)
    else:
        settings.connect(f"changed::{key}", _from_settings)


def bind_int_combo_row(
    settings: Gio.Settings,
    key: str,
    combo_row: Adw.ComboRow,
    count: int,
    *,
    syncing: Optional[set[str]] = None,
    signals: Optional[SignalRegistry] = None,
) -> None:
    """Two-way bind an Adw.ComboRow index directly to an int GSettings key."""
    if not gsettings_has_key(settings, key):
        combo_row.set_sensitive(False)
        return
    guard = syncing if syncing is not None else set()
    token = f"intcombo:{id(settings)}:{key}"

    def _from_settings(*_args: Any) -> None:
        if token in guard:
            return
        guard.add(token)
        try:
            val = max(0, min(count - 1, int(settings.get_int(key))))
            if int(combo_row.get_selected()) != val:
                combo_row.set_selected(val)
        finally:
            guard.discard(token)

    def _from_widget(*_args: Any) -> None:
        if token in guard:
            return
        guard.add(token)
        try:
            val = max(0, min(count - 1, int(combo_row.get_selected())))
            if int(settings.get_int(key)) != val:
                settings.set_int(key, val)
        finally:
            guard.discard(token)

    _from_settings()
    combo_row.connect("notify::selected", _from_widget)
    if signals is not None:
        signals.connect(settings, f"changed::{key}", _from_settings)
    else:
        settings.connect(f"changed::{key}", _from_settings)


def bind_spin_row(
    settings: Gio.Settings,
    key: str,
    spin_row: Adw.SpinRow,
    min_val: int,
    max_val: int,
    *,
    syncing: Optional[set[str]] = None,
    signals: Optional[SignalRegistry] = None,
) -> None:
    """Two-way bind an Adw.SpinRow to an integer GSettings key."""
    if not gsettings_has_key(settings, key):
        spin_row.set_sensitive(False)
        return
    guard = syncing if syncing is not None else set()
    token = f"spin:{id(settings)}:{key}"

    def _from_settings(*_args: Any) -> None:
        if token in guard:
            return
        guard.add(token)
        try:
            val = max(min_val, min(max_val, int(settings.get_int(key))))
            if int(round(spin_row.get_value())) != val:
                spin_row.set_value(float(val))
        finally:
            guard.discard(token)

    def _from_widget(*_args: Any) -> None:
        if token in guard:
            return
        guard.add(token)
        try:
            val = max(min_val, min(max_val, int(round(spin_row.get_value()))))
            if int(settings.get_int(key)) != val:
                settings.set_int(key, val)
        finally:
            guard.discard(token)

    _from_settings()
    spin_row.connect("notify::value", _from_widget)
    if signals is not None:
        signals.connect(settings, f"changed::{key}", _from_settings)
    else:
        settings.connect(f"changed::{key}", _from_settings)


def bind_expander_row(
    settings: Gio.Settings,
    key: str,
    expander_row: Adw.ExpanderRow,
    child_rows: Iterable[Gtk.Widget],
    *,
    syncing: Optional[set[str]] = None,
    signals: Optional[SignalRegistry] = None,
) -> None:
    """Two-way bind an Adw.ExpanderRow switch to a boolean GSettings key."""
    if not gsettings_has_key(settings, key):
        expander_row.set_sensitive(False)
        return
    rows = list(child_rows)
    guard = syncing if syncing is not None else set()
    token = f"exp:{id(settings)}:{key}"

    def _from_settings(*_args: Any) -> None:
        if token in guard:
            return
        guard.add(token)
        try:
            val = bool(settings.get_boolean(key))
            if bool(expander_row.get_enable_expansion()) != val:
                expander_row.set_enable_expansion(val)
            expander_row.set_expanded(val)
            for cr in rows:
                cr.set_sensitive(val)
        finally:
            guard.discard(token)

    def _from_widget(*_args: Any) -> None:
        if token in guard:
            return
        guard.add(token)
        try:
            val = bool(expander_row.get_enable_expansion())
            expander_row.set_expanded(val)
            for cr in rows:
                cr.set_sensitive(val)
            if bool(settings.get_boolean(key)) != val:
                settings.set_boolean(key, val)
        finally:
            guard.discard(token)

    _from_settings()
    expander_row.connect("notify::enable-expansion", _from_widget)
    if signals is not None:
        signals.connect(settings, f"changed::{key}", _from_settings)
    else:
        settings.connect(f"changed::{key}", _from_settings)


def setup_icon_theme() -> None:
    """Register Sadeem icon search paths on the default display."""
    display = Gdk.Display.get_default()
    if display is None:
        return
    theme = Gtk.IconTheme.get_for_display(display)
    local_scalable = os.path.abspath(
        os.path.join(os.path.dirname(__file__), "..", "icons", "hicolor", "scalable", "apps")
    )
    for path in (
        "/usr/share/icons/hicolor/scalable/apps",
        "/usr/share/icons/hicolor/256x256/apps",
        "/usr/share/icons/hicolor/128x128/apps",
        "/usr/share/pixmaps",
        local_scalable,
    ):
        if os.path.isdir(path):
            theme.add_search_path(path)


def safe_icon(icon_names: str | list[str] | tuple[str, ...], fallback: str = "application-x-executable-symbolic") -> str:
    """Return the first icon name available in the active IconTheme."""
    if isinstance(icon_names, str):
        icon_names = [icon_names]
    display = Gdk.Display.get_default()
    if display is not None:
        theme = Gtk.IconTheme.get_for_display(display)
        for name in icon_names:
            if name and theme.has_icon(name):
                return name
    return icon_names[-1] if icon_names else fallback


def create_badge(
    icon_names: str | list[str] | tuple[str, ...],
    size: int = 56,
    icon_size: int = 26,
    fallback: str = "preferences-system-symbolic",
) -> Gtk.Box:
    badge = Gtk.Box()
    badge.set_size_request(size, size)
    badge.set_halign(Gtk.Align.CENTER)
    badge.set_valign(Gtk.Align.CENTER)
    badge.add_css_class("sadeem-gradient-badge")
    img = Gtk.Image.new_from_icon_name(safe_icon(icon_names, fallback))
    img.set_pixel_size(icon_size)
    img.set_hexpand(True)
    img.set_vexpand(True)
    badge.append(img)
    return badge


def build_page_header(
    icon_names: str | list[str] | tuple[str, ...],
    title: str,
    subtitle: str,
) -> Gtk.Box:
    """Build compact Sadeem Settings header card at the top of a page."""
    header_box = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=16)
    header_box.set_margin_bottom(6)
    header_box.append(create_badge(icon_names, size=56, icon_size=26))

    text_box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=3)
    text_box.set_valign(Gtk.Align.CENTER)
    text_box.set_hexpand(True)

    title_lbl = Gtk.Label(label=title, xalign=0)
    title_lbl.add_css_class("sadeem-header-title")
    title_lbl.set_wrap(True)
    text_box.append(title_lbl)

    sub_lbl = Gtk.Label(label=subtitle, xalign=0)
    sub_lbl.add_css_class("sadeem-header-subtitle")
    sub_lbl.set_wrap(True)
    text_box.append(sub_lbl)

    header_box.append(text_box)
    return header_box


def present_alert(
    parent: Optional[Gtk.Window],
    heading: str,
    body: str,
    *,
    confirm_id: Optional[str] = None,
    confirm_label: Optional[str] = None,
    cancel_label: str = "Cancel",
    appearance: Optional[Adw.ResponseAppearance] = None,
    on_confirm: Optional[Callable[[], None]] = None,
) -> None:
    """Present an Adw.AlertDialog (or MessageDialog fallback) cleanly."""

    def _on_resp(_dlg: Any, resp: str) -> None:
        if confirm_id and resp == confirm_id and on_confirm is not None:
            on_confirm()

    if hasattr(Adw, "AlertDialog"):
        dlg = Adw.AlertDialog.new(heading, body)
        dlg.add_response("close", cancel_label)
        if confirm_id and confirm_label:
            dlg.add_response(confirm_id, confirm_label)
            if appearance is not None:
                dlg.set_response_appearance(confirm_id, appearance)
        dlg.set_default_response("close")
        dlg.set_close_response("close")
        dlg.connect("response", _on_resp)
        dlg.present(parent)
    else:
        dlg = Adw.MessageDialog(transient_for=parent, modal=True, heading=heading, body=body)
        dlg.add_response("close", cancel_label)
        if confirm_id and confirm_label:
            dlg.add_response(confirm_id, confirm_label)
            if appearance is not None:
                dlg.set_response_appearance(confirm_id, appearance)
        dlg.set_default_response("close")
        dlg.connect("response", _on_resp)
        dlg.present()
