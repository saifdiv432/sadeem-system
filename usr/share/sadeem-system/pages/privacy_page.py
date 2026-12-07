# -*- coding: utf-8 -*-
"""Privacy, Security, Search, and Wellbeing page (with framed Adw.ToggleGroup tabs)."""

from __future__ import annotations

import os
import threading
from typing import Any, Callable, Optional

import gi

gi.require_version("Gtk", "4.0")
gi.require_version("Adw", "1")
from gi.repository import Adw, GLib, Gtk

from backends.system_backend import clear_recent_files, empty_user_trash, get_secure_boot_state
from i18n import t
from utils import (
    SignalRegistry,
    bind_switch_row,
    gsettings_has_key,
    open_gsettings,
    present_alert,
    safe_icon,
    submit_bg,
)

BLANK_DELAY_SECONDS = (60, 120, 300, 600, 900, 1800, 0)
LOCK_DELAY_SECONDS = (0, 30, 60, 300)


def _bind_uint_combo(
    settings: Any,
    key: str,
    combo: Adw.ComboRow,
    choices_sec: tuple[int, ...],
    *,
    signals: SignalRegistry,
) -> None:
    if not gsettings_has_key(settings, key):
        combo.set_sensitive(False)
        return
    guard = {"busy": False}

    def _from_gs(*_a: Any) -> None:
        if guard["busy"]:
            return
        guard["busy"] = True
        try:
            cur = int(settings.get_uint(key))
            idx = choices_sec.index(cur) if cur in choices_sec else 0
            if int(combo.get_selected()) != idx:
                combo.set_selected(idx)
        finally:
            guard["busy"] = False

    def _from_ui(*_a: Any) -> None:
        if guard["busy"]:
            return
        guard["busy"] = True
        try:
            idx = max(0, min(len(choices_sec) - 1, int(combo.get_selected())))
            val = int(choices_sec[idx])
            if int(settings.get_uint(key)) != val:
                settings.set_uint(key, val)
        finally:
            guard["busy"] = False

    _from_gs()
    combo.connect("notify::selected", _from_ui)
    signals.connect(settings, f"changed::{key}", _from_gs)


def _bind_break_toggle(
    break_gs: Any,
    token: str,
    row: Adw.SwitchRow,
    *,
    signals: SignalRegistry,
) -> None:
    if break_gs is None or not gsettings_has_key(break_gs, "selected-breaks"):
        row.set_sensitive(False)
        return
    guard = {"busy": False}

    def _from_gs(*_a: Any) -> None:
        if guard["busy"]:
            return
        guard["busy"] = True
        try:
            cur = list(break_gs.get_strv("selected-breaks") or [])
            row.set_active(token in cur)
        finally:
            guard["busy"] = False

    def _from_ui(sw: Adw.SwitchRow, *_a: Any) -> None:
        if guard["busy"]:
            return
        guard["busy"] = True
        try:
            cur = list(break_gs.get_strv("selected-breaks") or [])
            want = bool(sw.get_active())
            if want and token not in cur:
                cur.append(token)
            elif not want and token in cur:
                cur = [x for x in cur if x != token]
            break_gs.set_strv("selected-breaks", cur)
        finally:
            guard["busy"] = False

    _from_gs()
    row.connect("notify::active", _from_ui)
    signals.connect(break_gs, "changed::selected-breaks", _from_gs)


class PrivacyPage(Gtk.Box):
    """Privacy, Security, Search, and Digital Wellbeing page."""

    def __init__(
        self,
        *,
        signals: SignalRegistry,
        parent_window: Optional[Gtk.Window] = None,
        on_toast: Optional[Callable[[str], None]] = None,
    ) -> None:
        super().__init__(orientation=Gtk.Orientation.VERTICAL, spacing=0)
        self.set_vexpand(True)
        self._signals = signals
        self._parent_window = parent_window
        self._on_toast = on_toast

        self._stack = Adw.ViewStack()
        self._stack.set_vexpand(True)
        self._stack.add_named(self._build_security_tab(), "security")
        self._stack.add_named(self._build_wellbeing_tab(), "wellbeing")

        bar = Adw.ToggleGroup()
        bar.add_css_class("sadeem-segmented-bar")
        bar.set_halign(Gtk.Align.CENTER)
        bar.set_margin_top(12)
        bar.set_margin_bottom(4)
        bar.add(Adw.Toggle(name="security", label=t("priv_tab_security"), icon_name=safe_icon(["security-high-symbolic"])))
        bar.add(Adw.Toggle(name="wellbeing", label=t("priv_tab_wellbeing"), icon_name=safe_icon(["system-search-symbolic", "hourglass-symbolic"])))
        bar.set_active_name("security")
        bar.connect("notify::active-name", lambda g, _p: g.get_active_name() and self._stack.set_visible_child_name(g.get_active_name()))

        self.append(bar)
        self.append(self._stack)

    def _wrap_scroll(self, root: Gtk.Widget) -> Gtk.ScrolledWindow:
        sc = Gtk.ScrolledWindow()
        sc.set_vexpand(True)
        sc.set_overlay_scrolling(False)
        clamp = Adw.Clamp()
        clamp.set_maximum_size(720)
        clamp.set_tightening_threshold(520)
        clamp.set_child(root)
        sc.set_child(clamp)
        return sc

    def _build_security_tab(self) -> Gtk.ScrolledWindow:
        root = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=20)
        root.set_valign(Gtk.Align.START)
        root.set_margin_top(18)
        root.set_margin_bottom(24)
        root.set_margin_start(18)
        root.set_margin_end(18)

        # 1. Screen Lock
        lock_grp = Adw.PreferencesGroup(title=t("privacy_lock_grp"))
        root.append(lock_grp)

        session_gs = open_gsettings("org.gnome.desktop.session")
        screen_gs = open_gsettings("org.gnome.desktop.screensaver")
        notif_gs = open_gsettings("org.gnome.desktop.notifications")

        blank_row = Adw.ComboRow(
            title=t("privacy_blank_title"),
            subtitle=t("privacy_blank_desc"),
            model=Gtk.StringList.new([
                t("privacy_blank_1m"),
                t("privacy_blank_2m"),
                t("privacy_blank_5m"),
                t("privacy_blank_10m"),
                t("privacy_blank_15m"),
                t("privacy_blank_30m"),
                t("privacy_blank_never"),
            ]),
        )
        if session_gs is not None:
            _bind_uint_combo(session_gs, "idle-delay", blank_row, BLANK_DELAY_SECONDS, signals=self._signals)
        else:
            blank_row.set_sensitive(False)
        lock_grp.add(blank_row)

        autolock_row = Adw.SwitchRow(title=t("privacy_autolock_title"), subtitle=t("privacy_autolock_desc"))
        lock_delay_row = Adw.ComboRow(
            title=t("privacy_lock_delay_title"),
            subtitle=t("privacy_lock_delay_desc"),
            model=Gtk.StringList.new([
                t("privacy_lock_imm"),
                t("privacy_lock_30s"),
                t("privacy_lock_1m"),
                t("privacy_lock_5m"),
            ]),
        )
        if screen_gs is not None:
            bind_switch_row(
                screen_gs,
                "lock-enabled",
                autolock_row,
                signals=self._signals,
                on_sync=lambda active: lock_delay_row.set_sensitive(bool(active)),
            )
            _bind_uint_combo(screen_gs, "lock-delay", lock_delay_row, LOCK_DELAY_SECONDS, signals=self._signals)
        else:
            autolock_row.set_sensitive(False)
            lock_delay_row.set_sensitive(False)
        lock_grp.add(autolock_row)
        lock_grp.add(lock_delay_row)

        lock_notif_row = Adw.SwitchRow(title=t("apps_notif_lock_title"), subtitle=t("apps_notif_lock_desc"))
        if notif_gs is not None:
            bind_switch_row(notif_gs, "show-in-lock-screen", lock_notif_row, signals=self._signals)
        else:
            lock_notif_row.set_sensitive(False)
        lock_grp.add(lock_notif_row)

        # 2. Location, Camera & Microphone
        sensors_grp = Adw.PreferencesGroup(title=t("privacy_sensors_grp"))
        root.append(sensors_grp)
        loc_gs = open_gsettings("org.gnome.system.location")
        priv_gs = open_gsettings("org.gnome.desktop.privacy")

        loc_row = Adw.SwitchRow(title=t("privacy_loc_title"), subtitle=t("privacy_loc_desc"))
        if loc_gs is not None:
            bind_switch_row(loc_gs, "enabled", loc_row, signals=self._signals)
        else:
            loc_row.set_sensitive(False)
        sensors_grp.add(loc_row)

        cam_row = Adw.SwitchRow(title=t("privacy_cam_title"), subtitle=t("privacy_cam_desc"))
        mic_row = Adw.SwitchRow(title=t("privacy_mic_title"), subtitle=t("privacy_mic_desc"))
        if priv_gs is not None:
            bind_switch_row(priv_gs, "disable-camera", cam_row, inverted=True, signals=self._signals)
            bind_switch_row(priv_gs, "disable-microphone", mic_row, inverted=True, signals=self._signals)
        else:
            cam_row.set_sensitive(False)
            mic_row.set_sensitive(False)
        sensors_grp.add(cam_row)
        sensors_grp.add(mic_row)

        # 3. File History & Trash
        hist_grp = Adw.PreferencesGroup(title=t("privacy_history_grp"))
        root.append(hist_grp)

        recent_row = Adw.SwitchRow(title=t("privacy_recent_title"), subtitle=t("privacy_recent_desc"))
        trash_auto_row = Adw.SwitchRow(title=t("privacy_auto_trash_title"))
        temp_auto_row = Adw.SwitchRow(title=t("privacy_auto_temp_title"))
        if priv_gs is not None:
            bind_switch_row(priv_gs, "remember-recent-files", recent_row, signals=self._signals)
            bind_switch_row(priv_gs, "remove-old-trash-files", trash_auto_row, signals=self._signals)
            bind_switch_row(priv_gs, "remove-old-temp-files", temp_auto_row, signals=self._signals)
        else:
            recent_row.set_sensitive(False)
            trash_auto_row.set_sensitive(False)
            temp_auto_row.set_sensitive(False)
        hist_grp.add(recent_row)
        hist_grp.add(trash_auto_row)
        hist_grp.add(temp_auto_row)

        clean_row = Adw.ActionRow(title=t("privacy_history_grp"))
        btn_box = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=8)
        btn_box.set_valign(Gtk.Align.CENTER)

        btn_hist = Gtk.Button(label=t("privacy_clear_hist_btn"))
        btn_hist.add_css_class("pill")
        btn_hist.connect("clicked", self._on_clear_history)

        btn_trash = Gtk.Button(label=t("privacy_empty_trash_btn"))
        btn_trash.add_css_class("pill")
        btn_trash.add_css_class("destructive-action")
        btn_trash.connect("clicked", self._on_empty_trash)

        btn_box.append(btn_hist)
        btn_box.append(btn_trash)
        clean_row.add_suffix(btn_box)
        hist_grp.add(clean_row)

        # 4. Device Security Summary
        sec_grp = Adw.PreferencesGroup(title=t("privacy_sec_grp"))
        root.append(sec_grp)

        self._sb_row = Adw.ActionRow(title=t("privacy_sb_title"), subtitle="...")
        self._sb_icon = Gtk.Image.new_from_icon_name(safe_icon(["security-high-symbolic"]))
        self._sb_row.add_prefix(self._sb_icon)
        sec_grp.add(self._sb_row)

        sess_type = os.environ.get("XDG_SESSION_TYPE", "wayland").lower()
        sess_row = Adw.ActionRow(
            title=t("privacy_session_title"),
            subtitle=t("privacy_session_wayland") if sess_type == "wayland" else sess_type.upper(),
        )
        sess_row.add_prefix(Gtk.Image.new_from_icon_name(safe_icon(["emblem-ok-symbolic"])))
        sec_grp.add(sess_row)

        self._refresh_security_async()
        return self._wrap_scroll(root)

    def _build_wellbeing_tab(self) -> Gtk.ScrolledWindow:
        root = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=20)
        root.set_valign(Gtk.Align.START)
        root.set_margin_top(18)
        root.set_margin_bottom(24)
        root.set_margin_start(18)
        root.set_margin_end(18)

        # 1. Desktop Search Providers (org.gnome.desktop.search-providers)
        srch_grp = Adw.PreferencesGroup(title=t("search_grp_title"), description=t("search_grp_desc"))
        root.append(srch_grp)
        search_gs = open_gsettings("org.gnome.desktop.search-providers")
        ext_sw = Adw.SwitchRow(title=t("search_ext_title"), subtitle=t("search_ext_desc"))
        if search_gs is not None and gsettings_has_key(search_gs, "disable-external"):
            bind_switch_row(search_gs, "disable-external", ext_sw, inverted=True, signals=self._signals)
        else:
            ext_sw.set_sensitive(False)
        srch_grp.add(ext_sw)

        # 2. Screen Time Limits & Break Reminders (GNOME 51 schemas)
        well_grp = Adw.PreferencesGroup(title=t("well_grp_title"))
        root.append(well_grp)

        st_gs = open_gsettings("org.gnome.desktop.screen-time-limits")
        limit_sw = Adw.SwitchRow(title=t("well_limit_title"), subtitle=t("well_limit_desc"))
        hours_adj = Gtk.Adjustment(value=8, lower=1, upper=16, step_increment=1, page_increment=2)
        hours_row = Adw.SpinRow(title=t("well_limit_hours"), adjustment=hours_adj, digits=0)
        gray_sw = Adw.SwitchRow(title=t("well_gray_title"), subtitle=t("well_gray_desc"))
        hist_sw = Adw.SwitchRow(title=t("well_history_title"))

        if st_gs is not None and gsettings_has_key(st_gs, "daily-limit-enabled"):
            bind_switch_row(
                st_gs,
                "daily-limit-enabled",
                limit_sw,
                signals=self._signals,
                on_sync=lambda on: (hours_row.set_sensitive(on), gray_sw.set_sensitive(on)),
            )
            if gsettings_has_key(st_gs, "daily-limit-seconds"):
                guard = {"busy": False}

                def _sync_hrs(*_a: Any) -> None:
                    if guard["busy"]:
                        return
                    guard["busy"] = True
                    try:
                        hrs = max(1, min(16, round(int(st_gs.get_uint("daily-limit-seconds")) / 3600)))
                        hours_row.set_value(float(hrs))
                    finally:
                        guard["busy"] = False

                def _apply_hrs(r: Adw.SpinRow, *_a: Any) -> None:
                    if guard["busy"]:
                        return
                    guard["busy"] = True
                    try:
                        st_gs.set_uint("daily-limit-seconds", int(r.get_value()) * 3600)
                    finally:
                        guard["busy"] = False

                _sync_hrs()
                hours_row.connect("notify::value", _apply_hrs)
                self._signals.connect(st_gs, "changed::daily-limit-seconds", _sync_hrs)
            if gsettings_has_key(st_gs, "grayscale"):
                bind_switch_row(st_gs, "grayscale", gray_sw, signals=self._signals)
            if gsettings_has_key(st_gs, "history-enabled"):
                bind_switch_row(st_gs, "history-enabled", hist_sw, signals=self._signals)
        else:
            for w in (limit_sw, hours_row, gray_sw, hist_sw):
                w.set_sensitive(False)

        well_grp.add(hist_sw)
        well_grp.add(limit_sw)
        well_grp.add(hours_row)
        well_grp.add(gray_sw)

        brk_gs = open_gsettings("org.gnome.desktop.break-reminders")
        eyes_sw = Adw.SwitchRow(title=t("well_eyes_title"), subtitle=t("well_eyes_desc"))
        move_sw = Adw.SwitchRow(title=t("well_move_title"), subtitle=t("well_move_desc"))
        _bind_break_toggle(brk_gs, "eyesight", eyes_sw, signals=self._signals)
        _bind_break_toggle(brk_gs, "movement", move_sw, signals=self._signals)
        well_grp.add(eyes_sw)
        well_grp.add(move_sw)

        return self._wrap_scroll(root)

    def _notify(self, msg: str) -> None:
        if self._on_toast is not None:
            self._on_toast(msg)

    def _on_clear_history(self, _btn: Gtk.Button) -> None:
        try:
            clear_recent_files()
            self._notify(t("privacy_hist_cleared"))
        except Exception:
            self._notify(t("privacy_clean_err"))

    def _on_empty_trash(self, btn: Gtk.Button) -> None:
        def _do_empty() -> None:
            btn.set_sensitive(False)

            def _worker() -> None:
                try:
                    empty_user_trash()
                    ok = True
                except Exception:
                    ok = False

                def _done() -> bool:
                    btn.set_sensitive(True)
                    self._notify(t("privacy_trash_emptied") if ok else t("privacy_clean_err"))
                    return False

                GLib.idle_add(_done)

            submit_bg(_worker)

        present_alert(
            self._parent_window,
            t("privacy_trash_confirm_title"),
            t("privacy_trash_confirm_body"),
            confirm_id="empty",
            confirm_label=t("privacy_empty_trash_btn"),
            cancel_label=t("btn_cancel"),
            appearance=Adw.ResponseAppearance.DESTRUCTIVE,
            on_confirm=_do_empty,
        )

    def _refresh_security_async(self) -> None:
        def _worker() -> None:
            state = get_secure_boot_state()

            def _apply() -> bool:
                if state == "enabled":
                    self._sb_row.set_subtitle(t("privacy_sb_enabled"))
                    self._sb_icon.set_from_icon_name(safe_icon(["security-high-symbolic", "emblem-ok-symbolic"]))
                elif state == "disabled":
                    self._sb_row.set_subtitle(t("privacy_sb_disabled"))
                    self._sb_icon.set_from_icon_name(safe_icon(["dialog-warning-symbolic"]))
                else:
                    self._sb_row.set_subtitle(t("privacy_sb_unknown"))
                    self._sb_icon.set_from_icon_name(safe_icon(["dialog-information-symbolic"]))
                return False

            GLib.idle_add(_apply)

        threading.Thread(target=_worker, daemon=True).start()
