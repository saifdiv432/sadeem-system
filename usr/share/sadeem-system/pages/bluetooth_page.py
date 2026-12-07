# -*- coding: utf-8 -*-
"""Bluetooth management page powered by bluetoothctl with GNOME-parity Device Details dialog."""

from __future__ import annotations

import threading
from typing import Any, Callable, Optional

import gi

gi.require_version("Gtk", "4.0")
gi.require_version("Adw", "1")
from gi.repository import Adw, GLib, Gtk

from backends.bluetooth_backend import (
    classify_bluetooth_device_type,
    connect_bluetooth_device,
    disconnect_bluetooth_device,
    get_bluetooth_state,
    has_bluetoothctl,
    list_bluetooth_devices,
    pair_bluetooth_device,
    remove_bluetooth_device,
    set_bluetooth_power,
)
from backends.power_backend import get_upower_battery_for_mac
from i18n import t
from utils import SignalRegistry, safe_icon, submit_bg


def _safe_bt_row(title: str, subtitle: str = "") -> Adw.ActionRow:
    r = Adw.ActionRow()
    r.set_use_markup(False)
    r.set_title(title)
    if subtitle:
        r.set_subtitle(subtitle)
    return r


class BluetoothPage(Gtk.ScrolledWindow):
    """Bluetooth adapter power, scanning, pairing, and interactive Device Details dialog."""

    def __init__(
        self,
        *,
        signals: SignalRegistry,
        parent_window: Optional[Gtk.Window] = None,
        on_toast: Optional[Callable[[str], None]] = None,
        on_open_sound: Optional[Callable[[], None]] = None,
    ) -> None:
        super().__init__()
        self.set_vexpand(True)
        self.set_overlay_scrolling(False)
        self._signals = signals
        self._parent_window = parent_window
        self._on_toast = on_toast
        self._on_open_sound = on_open_sound
        self._syncing = False
        self._paired_rows: list[Gtk.Widget] = []
        self._found_rows: list[Gtk.Widget] = []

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

        pwr_grp = Adw.PreferencesGroup()
        root.append(pwr_grp)
        self._power_row = Adw.SwitchRow(title=t("bt_power_title"), subtitle=t("bt_power_desc"))
        self._power_row.connect("notify::active", self._on_power_toggled)
        pwr_grp.add(self._power_row)

        self._paired_grp = Adw.PreferencesGroup(title=t("bt_paired_grp"))
        self._scan_btn = Gtk.Button(label=t("bt_scan_btn"))
        self._scan_btn.add_css_class("pill")
        self._scan_btn.connect("clicked", lambda _b: self._refresh_async(scan_first=True))
        self._paired_grp.set_header_suffix(self._scan_btn)
        root.append(self._paired_grp)

        self._found_grp = Adw.PreferencesGroup(title=t("bt_discovered_grp"))
        root.append(self._found_grp)

        if has_bluetoothctl():
            self._refresh_async(scan_first=False)
        else:
            self._power_row.set_subtitle(t("bt_unavailable"))
            self._power_row.set_sensitive(False)
            self._scan_btn.set_sensitive(False)

    def _clear_grp(self, grp: Adw.PreferencesGroup, holder: list[Gtk.Widget]) -> None:
        for w in holder:
            grp.remove(w)
        holder.clear()

    def _refresh_async(self, *, scan_first: bool = False) -> None:
        self._scan_btn.set_sensitive(False)
        if scan_first and self._on_toast:
            self._on_toast(t("bt_scanning"))

        def _worker() -> None:
            st = get_bluetooth_state()
            devs = list_bluetooth_devices(scan_first=scan_first) if st["available"] and st["powered"] else []

            def _apply() -> bool:
                self._syncing = True
                try:
                    self._power_row.set_sensitive(bool(st["available"]))
                    self._power_row.set_active(bool(st["powered"]))
                    self._scan_btn.set_sensitive(bool(st["available"] and st["powered"]))
                finally:
                    self._syncing = False
                self._render_devices(devs)
                return False

            GLib.idle_add(_apply)

        threading.Thread(target=_worker, daemon=True).start()

    def _render_devices(self, devs: list[dict[str, Any]]) -> None:
        self._clear_grp(self._paired_grp, self._paired_rows)
        self._clear_grp(self._found_grp, self._found_rows)

        paired = [d for d in devs if d["paired"]]
        found = [d for d in devs if not d["paired"]]

        if not paired:
            r = _safe_bt_row(t("bt_none_paired"))
            r.set_sensitive(False)
            self._paired_grp.add(r)
            self._paired_rows.append(r)
        else:
            for d in paired:
                sub = t("bt_connected") if d["connected"] else t("bt_paired")
                row = _safe_bt_row(d["name"], f"{sub} • {d['mac']}")
                row.add_prefix(Gtk.Image.new_from_icon_name(safe_icon([d["icon"], "bluetooth-symbolic"])))

                chev = Gtk.Image.new_from_icon_name(safe_icon(["go-next-symbolic"]))
                chev.add_css_class("dim-label")
                row.add_suffix(chev)
                row.set_activatable(True)
                row.connect("activated", lambda _r, dev=d: self._open_device_details_dialog(dev))

                self._paired_grp.add(row)
                self._paired_rows.append(row)

        if not found:
            r = _safe_bt_row(t("bt_none_found"))
            r.set_sensitive(False)
            self._found_grp.add(r)
            self._found_rows.append(r)
        else:
            for d in found[:12]:
                row = _safe_bt_row(d["name"], f"{t('bt_available')} • {d['mac']}")
                row.add_prefix(Gtk.Image.new_from_icon_name(safe_icon([d["icon"], "bluetooth-symbolic"])))
                row.set_activatable(True)
                b_pair = Gtk.Button(label=t("bt_pair_btn"))
                b_pair.add_css_class("pill")
                b_pair.set_valign(Gtk.Align.CENTER)

                def _trigger_pair(m: str = d["mac"], r: Adw.ActionRow = row, btn: Gtk.Button = b_pair) -> None:
                    r.set_sensitive(False)
                    btn.set_sensitive(False)
                    self._run_action(
                        lambda: pair_bluetooth_device(m),
                        ok_msg=t("bt_pair_ok"),
                        err_msg=t("bt_pair_err"),
                    )

                row.connect("activated", lambda _r, cb=_trigger_pair: cb())
                b_pair.connect("clicked", lambda _b, cb=_trigger_pair: cb())
                row.add_suffix(b_pair)
                self._found_grp.add(row)
                self._found_rows.append(row)

    def _open_device_details_dialog(self, dev: dict[str, Any]) -> None:
        mac = dev["mac"]
        name = dev["name"]
        icon_name = dev.get("icon") or "bluetooth-symbolic"
        is_audio = bool(dev.get("is_audio")) or any(
            tok in icon_name.lower() for tok in ("audio", "headphone", "headset", "speaker")
        )
        type_lbl = t(classify_bluetooth_device_type(icon_name, is_audio))
        dlg = Adw.Dialog() if hasattr(Adw, "Dialog") else None

        box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=18)
        box.set_margin_top(16)
        box.set_margin_bottom(22)
        box.set_margin_start(18)
        box.set_margin_end(18)

        # Header icon & name
        top_box = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=14)
        ic = Gtk.Image.new_from_icon_name(safe_icon([icon_name, "bluetooth-symbolic"]))
        ic.set_pixel_size(48)
        top_box.append(ic)
        title_box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=2)
        title_box.set_valign(Gtk.Align.CENTER)
        title_box.set_hexpand(True)
        nlbl = Gtk.Label(label=name, xalign=0, wrap=True)
        nlbl.add_css_class("title-2")
        tlbl = Gtk.Label(label=type_lbl, xalign=0)
        tlbl.add_css_class("dim-label")
        title_box.append(nlbl)
        title_box.append(tlbl)
        top_box.append(title_box)
        box.append(top_box)

        # Connection Switch
        conn_grp = Adw.PreferencesGroup()
        conn_sw = Adw.SwitchRow(title=t("bt_det_connection"))
        conn_sw.set_active(bool(dev.get("connected")))
        busy = {"flag": False}

        def _on_conn(sw: Adw.SwitchRow, _p: Any) -> None:
            if busy["flag"]:
                return
            want = bool(sw.get_active())
            sw.set_sensitive(False)

            def _w() -> None:
                ok = connect_bluetooth_device(mac) if want else disconnect_bluetooth_device(mac)

                def _done() -> bool:
                    sw.set_sensitive(True)
                    busy["flag"] = True
                    try:
                        if not ok:
                            sw.set_active(not want)
                            self._notify(t("bt_conn_err" if want else "bt_disc_err"))
                    finally:
                        busy["flag"] = False
                    self._refresh_async(scan_first=False)
                    return False

                GLib.idle_add(_done)

            submit_bg(_w)

        conn_sw.connect("notify::active", _on_conn)
        conn_grp.add(conn_sw)
        box.append(conn_grp)

        # Specs rows (Paired, Type, MAC, UPower Battery)
        info_grp = Adw.PreferencesGroup()
        info_grp.add(_safe_bt_row(t("bt_det_paired"), t("bt_det_yes") if dev.get("paired") else t("bt_det_no")))
        info_grp.add(_safe_bt_row(t("bt_det_type"), type_lbl))
        r_mac = _safe_bt_row(t("bt_det_address"), mac)
        r_mac.set_subtitle_selectable(True)
        info_grp.add(r_mac)

        bat_row = _safe_bt_row(t("bt_det_battery"), "...")
        bat_row.set_visible(False)
        info_grp.add(bat_row)
        box.append(info_grp)

        def _load_bat() -> None:
            bat = get_upower_battery_for_mac(mac)

            def _apply_b() -> bool:
                if bat and bat.get("percentage"):
                    bat_row.set_subtitle(bat["percentage"])
                    bat_row.set_visible(True)
                return False

            GLib.idle_add(_apply_b)

        threading.Thread(target=_load_bat, daemon=True).start()

        # Quick Sound Settings link for Bluetooth headsets/speakers
        if is_audio and self._on_open_sound is not None:
            snd_grp = Adw.PreferencesGroup()
            snd_row = _safe_bt_row(t("bt_det_sound_settings"), t("bt_det_sound_desc"))
            snd_row.add_prefix(Gtk.Image.new_from_icon_name(safe_icon(["audio-speakers-symbolic"])))
            snd_row.add_suffix(Gtk.Image.new_from_icon_name(safe_icon(["go-next-symbolic"])))
            snd_row.set_activatable(True)

            def _go_sound(_r: Any) -> None:
                if dlg:
                    dlg.close()
                if self._on_open_sound:
                    self._on_open_sound()

            snd_row.connect("activated", _go_sound)
            snd_grp.add(snd_row)
            box.append(snd_grp)

        # Forget / Remove Device button
        b_rem = Gtk.Button(label=t("bt_det_forget"))
        b_rem.add_css_class("pill")
        b_rem.add_css_class("destructive-action")
        b_rem.set_halign(Gtk.Align.CENTER)
        b_rem.connect(
            "clicked",
            lambda _b: (
                self._run_action(lambda: remove_bluetooth_device(mac), err_msg=t("bt_remove_err")),
                dlg.close() if dlg else None,
            ),
        )
        box.append(b_rem)

        if dlg is not None:
            dlg.set_title(name)
            dlg.set_content_width(430)
            dlg.set_content_height(500)
            tb = Adw.ToolbarView()
            tb.add_top_bar(Adw.HeaderBar())
            sc = Gtk.ScrolledWindow()
            sc.set_child(box)
            tb.set_content(sc)
            dlg.set_child(tb)
            dlg.present(self._parent_window)
        else:
            legacy = Adw.MessageDialog(transient_for=self._parent_window, modal=True, heading=name)
            legacy.set_extra_child(box)
            legacy.add_response("close", t("btn_ok"))
            legacy.present()

    def _notify(self, msg: str) -> None:
        if self._on_toast:
            self._on_toast(msg)

    def _run_action(
        self,
        fn: Callable[[], bool],
        *,
        ok_msg: Optional[str] = None,
        err_msg: Optional[str] = None,
        on_fail: Optional[Callable[[], None]] = None,
    ) -> None:
        def _w() -> None:
            ok = bool(fn())

            def _done() -> bool:
                if ok:
                    if ok_msg:
                        self._notify(ok_msg)
                else:
                    if on_fail:
                        on_fail()
                    if err_msg:
                        self._notify(err_msg)
                self._refresh_async(scan_first=False)
                return False

            GLib.idle_add(_done)

        submit_bg(_w)

    def _on_power_toggled(self, sw: Adw.SwitchRow, _pspec: Any) -> None:
        if self._syncing:
            return
        want = bool(sw.get_active())

        def _revert() -> None:
            self._syncing = True
            try:
                sw.set_active(not want)
            finally:
                self._syncing = False

        self._run_action(
            lambda: set_bluetooth_power(want),
            err_msg=t("bt_power_err"),
            on_fail=_revert,
        )
