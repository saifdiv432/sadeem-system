# -*- coding: utf-8 -*-
"""Power & Battery page: Battery health/cycles, 80% charge limit, wireless batteries, and performance modes."""

from __future__ import annotations

import threading
from typing import Any, Callable, Optional

import gi

gi.require_version("Gtk", "4.0")
gi.require_version("Adw", "1")
from gi.repository import Adw, GLib, Gtk

from backends.power_backend import (
    get_active_power_profile,
    list_wireless_battery_devices,
    read_battery_health,
    set_active_power_profile,
    set_charge_limit_threshold,
)
from i18n import t
from utils import (
    SignalRegistry,
    bind_string_combo_row,
    bind_switch_row,
    gsettings_has_key,
    open_gsettings,
    safe_icon,
    submit_bg,
)

SLEEP_TIMEOUTS = (900, 1800, 3600, 7200, 0)


def _bind_sleep_combo(
    settings: Any,
    key: str,
    combo: Adw.ComboRow,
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
            cur = int(settings.get_int(key))
            idx = SLEEP_TIMEOUTS.index(cur) if cur in SLEEP_TIMEOUTS else 0
            if int(combo.get_selected()) != idx:
                combo.set_selected(idx)
        finally:
            guard["busy"] = False

    def _from_ui(*_a: Any) -> None:
        if guard["busy"]:
            return
        guard["busy"] = True
        try:
            idx = max(0, min(len(SLEEP_TIMEOUTS) - 1, int(combo.get_selected())))
            val = int(SLEEP_TIMEOUTS[idx])
            if int(settings.get_int(key)) != val:
                settings.set_int(key, val)
        finally:
            guard["busy"] = False

    _from_gs()
    combo.connect("notify::selected", _from_ui)
    signals.connect(settings, f"changed::{key}", _from_gs)


class PowerPage(Gtk.ScrolledWindow):
    """Power modes, battery health/cycles, 80% threshold, and sleep settings page."""

    def __init__(self, *, signals: SignalRegistry, on_toast: Optional[Callable[[str], None]] = None) -> None:
        super().__init__()
        self.set_vexpand(True)
        self.set_overlay_scrolling(False)
        self._signals = signals
        self._on_toast = on_toast
        self._syncing = False
        self._bat_info: Optional[dict[str, Any]] = None
        self._dev_rows: list[Gtk.Widget] = []

        clamp = Adw.Clamp()
        clamp.set_maximum_size(720)
        clamp.set_tightening_threshold(520)
        self.set_child(clamp)

        root = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=20)
        root.set_valign(Gtk.Align.START)
        root.set_margin_top(18)
        root.set_margin_bottom(24)
        root.set_margin_start(18)
        root.set_margin_end(18)
        clamp.set_child(root)

        # 1. Battery Health & Charging
        self._bat_grp = Adw.PreferencesGroup(title=t("pwr_bat_grp"))
        root.append(self._bat_grp)

        self._charge_row = Adw.ActionRow(title=t("pwr_bat_charge"), subtitle="...")
        charge_box = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=12)
        charge_box.set_valign(Gtk.Align.CENTER)
        self._charge_bar = Gtk.ProgressBar()
        self._charge_bar.add_css_class("sadeem-battery-bar")
        self._charge_bar.set_size_request(150, -1)
        self._charge_bar.set_valign(Gtk.Align.CENTER)
        self._charge_pct_lbl = Gtk.Label(label="--%")
        self._charge_pct_lbl.add_css_class("title-3")
        self._charge_pct_lbl.add_css_class("numeric")
        self._charge_pct_lbl.set_valign(Gtk.Align.CENTER)
        charge_box.append(self._charge_bar)
        charge_box.append(self._charge_pct_lbl)
        self._charge_row.add_suffix(charge_box)
        self._bat_grp.add(self._charge_row)

        self._health_row = Adw.ActionRow(title=t("pwr_bat_health"), subtitle="...")
        self._cycles_row = Adw.ActionRow(title=t("pwr_bat_cycles"), subtitle="-")
        self._limit_row = Adw.SwitchRow(title=t("pwr_bat_limit80"), subtitle=t("pwr_bat_limit80_desc"))
        self._limit_row.set_visible(False)
        self._limit_row.connect("notify::active", self._on_limit80_toggled)
        self._bat_grp.add(self._health_row)
        self._bat_grp.add(self._cycles_row)
        self._bat_grp.add(self._limit_row)

        # 2. Connected Wireless Device Batteries
        self._devs_grp = Adw.PreferencesGroup(title=t("pwr_devices_grp"))
        root.append(self._devs_grp)

        # 3. Performance Profiles (PowerProfiles D-Bus)
        prof_grp = Adw.PreferencesGroup(title=t("pwr_profiles_grp"))
        root.append(prof_grp)
        self._profile_keys = ["performance", "balanced", "power-saver"]
        self._profile_combo = Adw.ComboRow(
            title=t("pwr_profile_mode"),
            model=Gtk.StringList.new([t("pwr_prof_perf"), t("pwr_prof_bal"), t("pwr_prof_saver")]),
        )
        self._profile_combo.connect("notify::selected", self._on_profile_changed)
        prof_grp.add(self._profile_combo)

        # 4. General Power & Sleep Options
        opts_grp = Adw.PreferencesGroup(title=t("pwr_opts_grp"))
        root.append(opts_grp)

        iface_gs = open_gsettings("org.gnome.desktop.interface")
        pwr_gs = open_gsettings("org.gnome.settings-daemon.plugins.power")

        pct_row = Adw.SwitchRow(title=t("pwr_show_pct"))
        if iface_gs is not None:
            bind_switch_row(iface_gs, "show-battery-percentage", pct_row, signals=signals)
        else:
            pct_row.set_sensitive(False)
        opts_grp.add(pct_row)

        dim_row = Adw.SwitchRow(title=t("pwr_dim_title"))
        btn_row = Adw.ComboRow(
            title=t("pwr_btn_title"),
            model=Gtk.StringList.new([t("pwr_btn_suspend"), t("pwr_btn_poweroff"), t("pwr_btn_hibernate"), t("pwr_btn_nothing")]),
        )
        sleep_ac_row = Adw.ComboRow(
            title=t("pwr_sleep_ac"),
            model=Gtk.StringList.new([t("pwr_sleep_15m"), t("pwr_sleep_30m"), t("pwr_sleep_1h"), t("pwr_sleep_2h"), t("pwr_sleep_never")]),
        )
        sleep_bat_row = Adw.ComboRow(
            title=t("pwr_sleep_bat"),
            model=Gtk.StringList.new([t("pwr_sleep_15m"), t("pwr_sleep_30m"), t("pwr_sleep_1h"), t("pwr_sleep_2h"), t("pwr_sleep_never")]),
        )
        if pwr_gs is not None:
            bind_switch_row(pwr_gs, "idle-dim", dim_row, signals=signals)
            bind_string_combo_row(pwr_gs, "power-button-action", btn_row, ("suspend", "interactive", "hibernate", "nothing"), signals=signals)
            _bind_sleep_combo(pwr_gs, "sleep-inactive-ac-timeout", sleep_ac_row, signals=signals)
            _bind_sleep_combo(pwr_gs, "sleep-inactive-battery-timeout", sleep_bat_row, signals=signals)
        else:
            for r in (dim_row, btn_row, sleep_ac_row, sleep_bat_row):
                r.set_sensitive(False)
        opts_grp.add(dim_row)
        opts_grp.add(btn_row)
        opts_grp.add(sleep_ac_row)
        opts_grp.add(sleep_bat_row)

        self._refresh_async()

    def _notify(self, msg: str) -> None:
        if self._on_toast:
            self._on_toast(msg)

    def _refresh_async(self) -> None:
        def _worker() -> None:
            bat = read_battery_health()
            devs = list_wireless_battery_devices()
            prof_ok, active_prof, avail_profs = get_active_power_profile()
            GLib.idle_add(self._apply_state, bat, devs, prof_ok, active_prof, avail_profs)

        submit_bg(_worker)

    def _apply_state(
        self,
        bat: Optional[dict[str, Any]],
        devs: list[dict[str, str]],
        prof_ok: bool,
        active_prof: str,
        avail_profs: list[str],
    ) -> bool:
        self._bat_info = bat
        self._syncing = True
        try:
            if bat is None:
                self._bat_grp.set_visible(False)
                self._charge_row.set_subtitle(t("pwr_bat_none"))
                self._charge_bar.set_visible(False)
                self._charge_pct_lbl.set_visible(False)
                self._health_row.set_visible(False)
                self._cycles_row.set_visible(False)
                self._limit_row.set_visible(False)
            else:
                self._bat_grp.set_visible(True)
                cap = int(bat["capacity"])
                raw_st = str(bat.get("status") or "").strip().lower()
                st_map = {
                    "full": t("pwr_state_full"),
                    "fully-charged": t("pwr_state_full"),
                    "charging": t("pwr_state_charging"),
                    "discharging": t("pwr_state_discharging"),
                    "not charging": t("pwr_state_not_charging"),
                    "pending-charge": t("pwr_state_not_charging"),
                }
                st_lbl = st_map.get(raw_st, t("pwr_state_unknown"))
                self._charge_row.set_subtitle(st_lbl)
                self._charge_bar.set_visible(True)
                self._charge_bar.set_fraction(max(0.0, min(1.0, cap / 100.0)))
                self._charge_pct_lbl.set_visible(True)
                self._charge_pct_lbl.set_text(f"{cap}%")
                self._health_row.set_visible(bat["health_pct"] is not None)
                self._health_row.set_subtitle(f"{bat['health_pct']}%" if bat["health_pct"] is not None else "-")
                if bat.get("cycles") and int(bat["cycles"]) > 0:
                    self._cycles_row.set_visible(True)
                    self._cycles_row.set_subtitle(str(bat["cycles"]))
                else:
                    self._cycles_row.set_visible(False)
                if bat["supports_threshold"]:
                    self._limit_row.set_visible(True)
                    self._limit_row.set_active(int(bat.get("threshold_val") or 100) <= 85)
                else:
                    self._limit_row.set_visible(False)

            labels_map = {
                "performance": t("pwr_prof_perf"),
                "balanced": t("pwr_prof_bal"),
                "power-saver": t("pwr_prof_saver"),
            }
            self._profile_keys = [k for k in ("performance", "balanced", "power-saver") if k in avail_profs] or ["balanced", "power-saver"]
            self._profile_combo.set_model(Gtk.StringList.new([labels_map.get(k, k) for k in self._profile_keys]))
            self._profile_combo.set_sensitive(bool(prof_ok))
            idx = self._profile_keys.index(active_prof) if active_prof in self._profile_keys else 0
            self._profile_combo.set_selected(idx)
        finally:
            self._syncing = False

        for w in self._dev_rows:
            self._devs_grp.remove(w)
        self._dev_rows.clear()
        if not devs:
            empty = Adw.ActionRow(title=t("pwr_devices_empty"))
            empty.set_sensitive(False)
            self._devs_grp.add(empty)
            self._dev_rows.append(empty)
        else:
            dev_state_map = {
                "charging": t("pwr_state_charging"),
                "discharging": t("pwr_state_discharging"),
                "fully-charged": t("pwr_state_full"),
                "pending-charge": t("pwr_state_not_charging"),
            }
            for d in devs:
                raw_dst = str(d.get("state") or "").strip().lower()
                st_txt = dev_state_map.get(raw_dst, "")
                sub = f"{d['percentage']} • {st_txt}" if st_txt else d["percentage"]
                r = Adw.ActionRow()
                r.set_use_markup(False)
                r.set_title(d["name"])
                r.set_subtitle(sub)
                r.add_prefix(Gtk.Image.new_from_icon_name(safe_icon(["battery-good-symbolic"])))
                self._devs_grp.add(r)
                self._dev_rows.append(r)
        return False

    def _on_profile_changed(self, combo: Adw.ComboRow, _pspec: Any) -> None:
        if self._syncing:
            return
        idx = int(combo.get_selected())
        if 0 <= idx < len(self._profile_keys):
            prof = self._profile_keys[idx]

            def _worker() -> None:
                ok = set_active_power_profile(prof)

                def _done() -> bool:
                    if not ok:
                        self._notify(t("pwr_prof_err"))
                        self._refresh_async()
                    return False

                GLib.idle_add(_done)

            submit_bg(_worker)

    def _on_limit80_toggled(self, sw: Adw.SwitchRow, _pspec: Any) -> None:
        if self._syncing or not self._bat_info:
            return
        path = self._bat_info.get("threshold_path")
        if not path:
            return
        want = bool(sw.get_active())
        limit = 80 if want else 100
        sw.set_sensitive(False)

        def _worker() -> None:
            ok = set_charge_limit_threshold(path, limit)

            def _done() -> bool:
                sw.set_sensitive(True)
                if ok:
                    self._notify(t("pwr_bat_limit_applied"))
                else:
                    self._syncing = True
                    try:
                        sw.set_active(not want)
                    finally:
                        self._syncing = False
                    self._notify(t("pwr_bat_limit_err"))
                    self._refresh_async()
                return False

            GLib.idle_add(_done)

        submit_bg(_worker)
