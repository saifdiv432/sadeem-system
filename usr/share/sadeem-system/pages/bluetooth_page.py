# -*- coding: utf-8 -*-
"""Bluetooth management page powered by bluetoothctl."""

from __future__ import annotations

import threading
from typing import Any, Callable, Optional

import gi

gi.require_version("Gtk", "4.0")
gi.require_version("Adw", "1")
from gi.repository import Adw, GLib, Gtk

from backends.bluetooth_backend import (
    connect_bluetooth_device,
    disconnect_bluetooth_device,
    get_bluetooth_state,
    has_bluetoothctl,
    list_bluetooth_devices,
    pair_bluetooth_device,
    remove_bluetooth_device,
    set_bluetooth_power,
)
from i18n import t
from utils import SignalRegistry, build_page_header, safe_icon


class BluetoothPage(Gtk.ScrolledWindow):
    """Bluetooth adapter power, scanning, pairing, and device connections page."""

    def __init__(
        self,
        *,
        signals: SignalRegistry,
        on_toast: Optional[Callable[[str], None]] = None,
    ) -> None:
        super().__init__()
        self.set_vexpand(True)
        self.set_overlay_scrolling(False)
        self._signals = signals
        self._on_toast = on_toast
        self._syncing = False
        self._paired_rows: list[Gtk.Widget] = []
        self._found_rows: list[Gtk.Widget] = []

        clamp = Adw.Clamp()
        clamp.set_maximum_size(820)
        clamp.set_tightening_threshold(560)
        self.set_child(clamp)

        root = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=18)
        root.set_valign(Gtk.Align.START)
        root.set_margin_top(20)
        root.set_margin_bottom(28)
        root.set_margin_start(20)
        root.set_margin_end(20)
        clamp.set_child(root)

        root.append(
            build_page_header(
                ["bluetooth-active-symbolic", "bluetooth-symbolic"],
                t("nav_bluetooth"),
                t("nav_bluetooth_desc"),
            )
        )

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
            r = Adw.ActionRow(title=t("bt_none_paired"))
            r.set_sensitive(False)
            self._paired_grp.add(r)
            self._paired_rows.append(r)
        else:
            for d in paired:
                sub = t("bt_connected") if d["connected"] else t("bt_paired")
                row = Adw.ActionRow(title=d["name"], subtitle=f"{sub} • {d['mac']}")
                row.add_prefix(Gtk.Image.new_from_icon_name(safe_icon([d["icon"], "bluetooth-symbolic"])))

                btns = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=6)
                btns.set_valign(Gtk.Align.CENTER)
                if d["connected"]:
                    b_conn = Gtk.Button(label=t("bt_disconnect_btn"))
                    b_conn.add_css_class("pill")
                    b_conn.connect("clicked", lambda _b, m=d["mac"]: self._run_action(lambda: disconnect_bluetooth_device(m)))
                else:
                    b_conn = Gtk.Button(label=t("bt_connect_btn"))
                    b_conn.add_css_class("pill")
                    b_conn.add_css_class("suggested-action")
                    b_conn.connect("clicked", lambda _b, m=d["mac"]: self._run_action(lambda: connect_bluetooth_device(m)))

                b_rem = Gtk.Button(label=t("bt_remove_btn"))
                b_rem.add_css_class("flat")
                b_rem.connect("clicked", lambda _b, m=d["mac"]: self._run_action(lambda: remove_bluetooth_device(m)))
                btns.append(b_conn)
                btns.append(b_rem)
                row.add_suffix(btns)
                self._paired_grp.add(row)
                self._paired_rows.append(row)

        if not found:
            r = Adw.ActionRow(title=t("bt_none_found"))
            r.set_sensitive(False)
            self._found_grp.add(r)
            self._found_rows.append(r)
        else:
            for d in found[:12]:
                row = Adw.ActionRow(title=d["name"], subtitle=f"{t('bt_available')} • {d['mac']}")
                row.add_prefix(Gtk.Image.new_from_icon_name(safe_icon([d["icon"], "bluetooth-symbolic"])))
                b_pair = Gtk.Button(label=t("bt_pair_btn"))
                b_pair.add_css_class("pill")
                b_pair.set_valign(Gtk.Align.CENTER)
                b_pair.connect("clicked", lambda _b, m=d["mac"]: self._run_action(lambda: pair_bluetooth_device(m)))
                row.add_suffix(b_pair)
                self._found_grp.add(row)
                self._found_rows.append(row)

    def _run_action(self, fn: Callable[[], Any]) -> None:
        def _w() -> None:
            fn()
            GLib.idle_add(lambda: (self._refresh_async(scan_first=False), False)[1])

        threading.Thread(target=_w, daemon=True).start()

    def _on_power_toggled(self, sw: Adw.SwitchRow, _pspec: Any) -> None:
        if self._syncing:
            return
        self._run_action(lambda: set_bluetooth_power(bool(sw.get_active())))
