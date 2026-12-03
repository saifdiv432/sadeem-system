# -*- coding: utf-8 -*-
"""Network & Internet settings page: Wi-Fi, Airplane mode, Ethernet, Hotspot, Quick DNS, and Proxy."""

from __future__ import annotations

import shutil
import threading
from typing import Any, Callable, Optional

import gi

gi.require_version("Gtk", "4.0")
gi.require_version("Adw", "1")
from gi.repository import Adw, GLib, Gtk

from backends.network_backend import (
    apply_dns_preset,
    connect_wifi,
    disconnect_wifi_ssid,
    forget_connection,
    get_active_dns_preset,
    get_radio_states,
    has_nmcli,
    is_hotspot_active,
    list_ethernet_devices,
    list_saved_wifi_connections,
    list_wifi_networks,
    set_airplane_mode,
    set_connection_autoconnect,
    set_wifi_enabled,
    start_hotspot,
    stop_hotspot,
)
from i18n import t
from utils import (
    SignalRegistry,
    bind_string_combo_row,
    build_page_header,
    gsettings_has_key,
    launch_detached,
    open_gsettings,
    safe_icon,
)


class NetworkPage(Gtk.ScrolledWindow):
    """Full Network & Internet management page powered by NetworkManager."""

    def __init__(
        self,
        *,
        signals: SignalRegistry,
        parent_window: Optional[Gtk.Window] = None,
        on_toast: Optional[Callable[[str], None]] = None,
    ) -> None:
        super().__init__()
        self.set_vexpand(True)
        self.set_overlay_scrolling(False)
        self._signals = signals
        self._parent_window = parent_window
        self._on_toast = on_toast
        self._syncing = False
        self._visible_rows: list[Gtk.Widget] = []
        self._saved_rows: list[Gtk.Widget] = []
        self._eth_rows: list[Gtk.Widget] = []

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
                ["network-wireless-symbolic", "network-workgroup-symbolic"],
                t("nav_network"),
                t("nav_network_desc"),
            )
        )

        # 1. Radios (Wi-Fi + Airplane Mode)
        radio_grp = Adw.PreferencesGroup()
        root.append(radio_grp)
        self._wifi_row = Adw.SwitchRow(title=t("net_wifi_title"), subtitle=t("net_wifi_desc"))
        self._wifi_row.connect("notify::active", self._on_wifi_toggled)
        radio_grp.add(self._wifi_row)

        self._airplane_row = Adw.SwitchRow(title=t("net_airplane_title"), subtitle=t("net_airplane_desc"))
        self._airplane_row.connect("notify::active", self._on_airplane_toggled)
        radio_grp.add(self._airplane_row)

        # 2. Visible Wi-Fi Networks
        self._visible_grp = Adw.PreferencesGroup(title=t("net_visible_grp"))
        self._scan_btn = Gtk.Button(label=t("net_scan_btn"))
        self._scan_btn.add_css_class("pill")
        self._scan_btn.connect("clicked", lambda _b: self._refresh_async(rescan=True))
        self._visible_grp.set_header_suffix(self._scan_btn)
        root.append(self._visible_grp)

        # 3. Saved Networks (Autoconnect / Forget)
        self._saved_grp = Adw.PreferencesGroup(title=t("net_saved_grp"))
        root.append(self._saved_grp)

        # 4. Wired Ethernet Status
        self._eth_grp = Adw.PreferencesGroup(title=t("net_ethernet_grp"))
        root.append(self._eth_grp)

        # 5. Wi-Fi Hotspot
        hs_grp = Adw.PreferencesGroup(title=t("net_hotspot_grp"))
        root.append(hs_grp)
        self._hs_ssid_row = Adw.EntryRow(title=t("net_hotspot_ssid"))
        self._hs_ssid_row.set_text("Sadeem-Hotspot")
        self._hs_pass_row = Adw.PasswordEntryRow(title=t("net_hotspot_pass"))
        self._hs_pass_row.set_text("Sadeem1234")
        self._hs_switch = Adw.SwitchRow(title=t("net_hotspot_title"), subtitle=t("net_hotspot_desc"))
        self._hs_switch.connect("notify::active", self._on_hotspot_toggled)
        hs_grp.add(self._hs_switch)
        hs_grp.add(self._hs_ssid_row)
        hs_grp.add(self._hs_pass_row)

        # 6. Quick DNS Switcher (Sadeem Feature)
        dns_grp = Adw.PreferencesGroup(title=t("net_dns_grp"), description=t("net_dns_desc"))
        root.append(dns_grp)
        self._dns_combo = Adw.ComboRow(
            title=t("net_dns_grp"),
            model=Gtk.StringList.new([t("net_dns_auto"), t("net_dns_cf"), t("net_dns_quad9"), t("net_dns_adguard")]),
        )
        self._dns_keys = ("auto", "cloudflare", "quad9", "adguard")
        self._dns_combo.connect("notify::selected", self._on_dns_selected)
        dns_grp.add(self._dns_combo)

        # 7. Proxy & Advanced VPN Editor
        adv_grp = Adw.PreferencesGroup(title=t("net_proxy_grp"))
        root.append(adv_grp)
        proxy_gs = open_gsettings("org.gnome.system.proxy")
        proxy_row = Adw.ComboRow(
            title=t("net_proxy_mode"),
            model=Gtk.StringList.new([t("net_proxy_none"), t("net_proxy_manual"), t("net_proxy_auto")]),
        )
        pac_row = Adw.EntryRow(title=t("net_proxy_url"))
        if proxy_gs is not None and gsettings_has_key(proxy_gs, "mode"):
            bind_string_combo_row(
                proxy_gs,
                "mode",
                proxy_row,
                ("none", "manual", "auto"),
                signals=signals,
                on_sync=lambda val: pac_row.set_visible(val == "auto"),
            )
            if gsettings_has_key(proxy_gs, "autoconfig-url"):
                pac_row.set_text(proxy_gs.get_string("autoconfig-url") or "")
                pac_row.connect("apply", lambda r: proxy_gs.set_string("autoconfig-url", r.get_text().strip()))
        else:
            proxy_row.set_sensitive(False)
            pac_row.set_visible(False)
        adv_grp.add(proxy_row)
        adv_grp.add(pac_row)

        vpn_row = Adw.ActionRow(title=t("net_adv_btn"))
        btn_vpn = Gtk.Button(label=t("btn_open_settings"))
        btn_vpn.add_css_class("pill")
        btn_vpn.set_valign(Gtk.Align.CENTER)

        def _open_nm_editor(_b: Gtk.Button) -> None:
            if not (shutil.which("nm-connection-editor") and launch_detached(["nm-connection-editor"])):
                self._notify(t("net_adv_missing"))

        btn_vpn.connect("clicked", _open_nm_editor)
        vpn_row.add_suffix(btn_vpn)
        adv_grp.add(vpn_row)

        if has_nmcli():
            self._refresh_async(rescan=False)
        else:
            for r in (self._wifi_row, self._airplane_row, self._scan_btn, self._hs_switch, self._dns_combo):
                r.set_sensitive(False)

    def _notify(self, msg: str) -> None:
        if self._on_toast is not None:
            self._on_toast(msg)

    def _refresh_async(self, *, rescan: bool = False) -> None:
        self._scan_btn.set_sensitive(False)

        def _worker() -> None:
            radios = get_radio_states()
            wifi_list = list_wifi_networks(rescan=rescan) if radios["wifi"] else []
            saved = list_saved_wifi_connections()
            eth = list_ethernet_devices()
            hs = is_hotspot_active()
            dns_key = get_active_dns_preset()

            def _apply() -> bool:
                self._syncing = True
                try:
                    self._wifi_row.set_active(bool(radios["wifi"]))
                    self._airplane_row.set_active(bool(radios["airplane"]))
                    self._hs_switch.set_active(bool(hs))
                    idx = self._dns_keys.index(dns_key) if dns_key in self._dns_keys else 0
                    self._dns_combo.set_selected(idx)
                finally:
                    self._syncing = False

                self._populate_visible(wifi_list)
                self._populate_saved(saved)
                self._populate_eth(eth)
                self._scan_btn.set_sensitive(True)
                return False

            GLib.idle_add(_apply)

        threading.Thread(target=_worker, daemon=True).start()

    def _clear_group(self, grp: Adw.PreferencesGroup, holder: list[Gtk.Widget]) -> None:
        for w in holder:
            grp.remove(w)
        holder.clear()

    def _populate_visible(self, nets: list[dict[str, Any]]) -> None:
        self._clear_group(self._visible_grp, self._visible_rows)
        if not nets:
            r = Adw.ActionRow(title=t("net_empty_visible"))
            r.set_sensitive(False)
            self._visible_grp.add(r)
            self._visible_rows.append(r)
            return
        for net in nets[:12]:
            ssid = net["ssid"]
            sec = net["security"] or "-"
            sig = net["signal"]
            sub = f"{t('net_signal_lbl', pct=sig)} • {sec}"
            row = Adw.ActionRow(title=ssid, subtitle=sub)
            icon_name = "network-wireless-signal-excellent-symbolic" if sig >= 70 else "network-wireless-signal-ok-symbolic"
            row.add_prefix(Gtk.Image.new_from_icon_name(safe_icon([icon_name, "network-wireless-symbolic"])))

            if net["in_use"]:
                btn = Gtk.Button(label=t("net_disconnect_btn"))
                btn.add_css_class("pill")
                btn.connect("clicked", lambda _b, s=ssid: self._run_bg(lambda: disconnect_wifi_ssid(s)))
            else:
                btn = Gtk.Button(label=t("net_connect_btn"))
                btn.add_css_class("pill")
                btn.add_css_class("suggested-action")
                btn.connect("clicked", lambda _b, n=net: self._on_connect_wifi(n))
            btn.set_valign(Gtk.Align.CENTER)
            row.add_suffix(btn)
            self._visible_grp.add(row)
            self._visible_rows.append(row)

    def _populate_saved(self, conns: list[dict[str, Any]]) -> None:
        self._clear_group(self._saved_grp, self._saved_rows)
        if not conns:
            r = Adw.ActionRow(title=t("net_empty_saved"))
            r.set_sensitive(False)
            self._saved_grp.add(r)
            self._saved_rows.append(r)
            return
        for c in conns:
            row = Adw.ActionRow(title=c["name"])
            if c["active"]:
                row.set_subtitle(t("net_connected_badge"))
            sw = Gtk.Switch()
            sw.set_valign(Gtk.Align.CENTER)
            sw.set_active(bool(c["autoconnect"]))
            sw.connect("notify::active", lambda s, _p, u=c["uuid"]: self._run_bg(lambda: set_connection_autoconnect(u, s.get_active()), refresh=False))

            btn_del = Gtk.Button(label=t("net_forget_btn"))
            btn_del.add_css_class("flat")
            btn_del.set_valign(Gtk.Align.CENTER)
            btn_del.connect("clicked", lambda _b, u=c["uuid"]: self._run_bg(lambda: forget_connection(u)))
            row.add_suffix(sw)
            row.add_suffix(btn_del)
            self._saved_grp.add(row)
            self._saved_rows.append(row)

    def _populate_eth(self, eths: list[dict[str, str]]) -> None:
        self._clear_group(self._eth_grp, self._eth_rows)
        if not eths:
            r = Adw.ActionRow(title=t("net_eth_disconnected"))
            r.add_prefix(Gtk.Image.new_from_icon_name(safe_icon(["network-wired-disconnected-symbolic", "network-wired-symbolic"])))
            self._eth_grp.add(r)
            self._eth_rows.append(r)
            return
        for e in eths:
            connected = e["state"] == "connected"
            r = Adw.ActionRow(
                title=e["device"],
                subtitle=(f"{t('net_eth_connected')} ({e['connection']})" if connected else t("net_eth_disconnected")),
            )
            r.add_prefix(Gtk.Image.new_from_icon_name(safe_icon(["network-wired-symbolic"])))
            self._eth_grp.add(r)
            self._eth_rows.append(r)

    def _run_bg(self, fn: Callable[[], Any], *, refresh: bool = True, toast: Optional[str] = None) -> None:
        def _w() -> None:
            fn()
            if toast:
                GLib.idle_add(lambda: (self._notify(toast), False)[1])
            if refresh:
                GLib.idle_add(lambda: (self._refresh_async(rescan=False), False)[1])

        threading.Thread(target=_w, daemon=True).start()

    def _on_wifi_toggled(self, sw: Adw.SwitchRow, _pspec: Any) -> None:
        if self._syncing:
            return
        self._run_bg(lambda: set_wifi_enabled(bool(sw.get_active())))

    def _on_airplane_toggled(self, sw: Adw.SwitchRow, _pspec: Any) -> None:
        if self._syncing:
            return
        self._run_bg(lambda: set_airplane_mode(bool(sw.get_active())))

    def _on_hotspot_toggled(self, sw: Adw.SwitchRow, _pspec: Any) -> None:
        if self._syncing:
            return
        want = bool(sw.get_active())
        if want:
            ssid = self._hs_ssid_row.get_text().strip() or "Sadeem-Hotspot"
            pw = self._hs_pass_row.get_text().strip() or "Sadeem1234"
            self._run_bg(lambda: start_hotspot(ssid, pw), toast=t("net_hotspot_started"))
        else:
            self._run_bg(stop_hotspot, toast=t("net_hotspot_stopped"))

    def _on_dns_selected(self, combo: Adw.ComboRow, _pspec: Any) -> None:
        if self._syncing:
            return
        idx = int(combo.get_selected())
        if 0 <= idx < len(self._dns_keys):
            key = self._dns_keys[idx]
            self._run_bg(lambda: apply_dns_preset(key), refresh=False, toast=t("net_dns_applied"))

    def _on_connect_wifi(self, net: dict[str, Any]) -> None:
        ssid = net["ssid"]
        sec = net.get("security", "")
        if not sec or sec == "--":
            self._run_bg(lambda: connect_wifi(ssid))
            return

        pw_entry = Gtk.PasswordEntry()
        pw_entry.set_show_peek_icon(True)

        def _handle(resp: str) -> None:
            if resp != "connect":
                return
            pw = pw_entry.get_text()
            self._run_bg(lambda: connect_wifi(ssid, pw))

        if hasattr(Adw, "AlertDialog"):
            dlg = Adw.AlertDialog.new(t("net_pass_dlg_title"), t("net_pass_dlg_body", ssid=ssid))
            dlg.set_extra_child(pw_entry)
            dlg.add_response("cancel", t("btn_cancel"))
            dlg.add_response("connect", t("net_connect_btn"))
            dlg.set_response_appearance("connect", Adw.ResponseAppearance.SUGGESTED)
            dlg.set_default_response("connect")
            dlg.connect("response", lambda _d, r: _handle(r))
            dlg.present(self._parent_window)
        else:
            dlg = Adw.MessageDialog(transient_for=self._parent_window, modal=True, heading=t("net_pass_dlg_title"), body=t("net_pass_dlg_body", ssid=ssid))
            dlg.set_extra_child(pw_entry)
            dlg.add_response("cancel", t("btn_cancel"))
            dlg.add_response("connect", t("net_connect_btn"))
            dlg.connect("response", lambda _d, r: _handle(r))
            dlg.present()
