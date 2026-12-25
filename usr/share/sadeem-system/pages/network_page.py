# -*- coding: utf-8 -*-
"""Network & Internet settings page: calm Libadwaita Wi-Fi, Hidden Network, 5-tab Settings Dialog, QR, Hotspot, DNS, Proxy."""

from __future__ import annotations

import shutil
import threading
from typing import Any, Callable, Optional

import gi

gi.require_version("Gtk", "4.0")
gi.require_version("Adw", "1")
from gi.repository import Adw, Gdk, GLib, Gtk

from backends.network_backend import (
    apply_dns_preset,
    apply_wifi_connection_settings,
    connect_hidden_wifi,
    connect_wifi,
    disconnect_wifi_ssid,
    forget_connection,
    get_active_dns_preset,
    get_or_create_hotspot_password,
    get_radio_states,
    get_wifi_connection_details,
    has_nmcli,
    is_hotspot_active,
    list_ethernet_devices,
    list_saved_wifi_connections,
    list_wifi_networks,
    set_airplane_mode,
    set_wifi_enabled,
    start_hotspot,
    stop_hotspot,
)
from backends.qr_code import build_qr_widget, format_wifi_qr_payload
from i18n import t
from utils import (
    SignalRegistry,
    bind_string_combo_row,
    gsettings_has_key,
    launch_detached,
    open_gsettings,
    safe_icon,
)

IPV4_METHODS = ("auto", "manual", "link-local", "shared", "disabled")
IPV6_METHODS = ("auto", "dhcp", "manual", "link-local", "disabled")
SEC_KEY_MGMTS = ("none", "wpa-psk", "sae")


def _safe_row(title: str = "", subtitle: str = "") -> Adw.ActionRow:
    r = Adw.ActionRow()
    r.set_use_markup(False)
    if title:
        r.set_title(title)
    if subtitle:
        r.set_subtitle(subtitle)
    return r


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
        self._saved_by_name: dict[str, dict[str, Any]] = {}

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

        # 1. Radios (Wi-Fi + Airplane Mode)
        radio_grp = Adw.PreferencesGroup()
        root.append(radio_grp)
        self._wifi_row = Adw.SwitchRow(title=t("net_wifi_title"), subtitle=t("net_wifi_desc"))
        self._wifi_row.connect("notify::active", self._on_wifi_toggled)
        radio_grp.add(self._wifi_row)

        self._airplane_row = Adw.SwitchRow(title=t("net_airplane_title"), subtitle=t("net_airplane_desc"))
        self._airplane_row.connect("notify::active", self._on_airplane_toggled)
        radio_grp.add(self._airplane_row)

        # 2. Visible Wi-Fi Networks + Hidden Network Connect
        self._visible_grp = Adw.PreferencesGroup(title=t("net_visible_grp"))
        self._scan_btn = Gtk.Button(label=t("net_scan_btn"))
        self._scan_btn.add_css_class("pill")
        self._scan_btn.connect("clicked", lambda _b: self._refresh_async(rescan=True))
        self._visible_grp.set_header_suffix(self._scan_btn)
        root.append(self._visible_grp)

        hidden_grp = Adw.PreferencesGroup()
        root.append(hidden_grp)
        hidden_row = _safe_row(t("net_hidden_btn"), t("net_hidden_desc"))
        hidden_row.add_prefix(Gtk.Image.new_from_icon_name(safe_icon(["network-wireless-acquiring-symbolic", "network-wireless-symbolic"])))
        hidden_row.add_suffix(Gtk.Image.new_from_icon_name(safe_icon(["go-next-symbolic"])))
        hidden_row.set_activatable(True)
        hidden_row.connect("activated", lambda _r: self._open_hidden_wifi_dialog())
        hidden_grp.add(hidden_row)
        self._hidden_row = hidden_row

        # 3. Saved Networks
        self._saved_grp = Adw.PreferencesGroup(title=t("net_saved_grp"))
        root.append(self._saved_grp)

        # 4. Ethernet
        self._eth_grp = Adw.PreferencesGroup(title=t("net_ethernet_grp"))
        root.append(self._eth_grp)

        # 5. Wi-Fi Hotspot
        hs_grp = Adw.PreferencesGroup(title=t("net_hotspot_grp"))
        root.append(hs_grp)

        self._hs_switch = Adw.SwitchRow(title=t("net_hotspot_title"), subtitle=t("net_hotspot_desc"))
        self._hs_switch.connect("notify::active", self._on_hotspot_toggled)
        hs_grp.add(self._hs_switch)

        self._hs_ssid_row = Adw.EntryRow(title=t("net_hotspot_ssid"))
        self._hs_ssid_row.set_text("Sadeem-Hotspot")
        hs_grp.add(self._hs_ssid_row)

        self._hs_pass_row = Adw.PasswordEntryRow(title=t("net_hotspot_pass"))
        self._hs_pass_row.set_text(get_or_create_hotspot_password())
        hs_grp.add(self._hs_pass_row)

        # 6. Quick DNS Switcher
        dns_grp = Adw.PreferencesGroup(title=t("net_dns_grp"), description=t("net_dns_desc"))
        root.append(dns_grp)
        self._dns_keys = ("auto", "cloudflare", "quad9", "adguard")
        self._dns_combo = Adw.ComboRow(
            title=t("net_dns_grp"),
            model=Gtk.StringList.new([t("net_dns_auto"), t("net_dns_cf"), t("net_dns_quad9"), t("net_dns_adguard")]),
        )
        self._dns_combo.connect("notify::selected", self._on_dns_selected)
        dns_grp.add(self._dns_combo)

        # 7. Network Proxy & VPN Launcher
        proxy_grp = Adw.PreferencesGroup(title=t("net_proxy_grp"))
        root.append(proxy_grp)
        proxy_gs = open_gsettings("org.gnome.system.proxy")
        mode_row = Adw.ComboRow(
            title=t("net_proxy_mode"),
            model=Gtk.StringList.new([t("net_proxy_none"), t("net_proxy_manual"), t("net_proxy_auto")]),
        )
        pac_row = Adw.EntryRow(title=t("net_proxy_url"))
        if proxy_gs is not None and gsettings_has_key(proxy_gs, "mode"):
            bind_string_combo_row(
                proxy_gs,
                "mode",
                mode_row,
                ("none", "manual", "auto"),
                signals=signals,
                on_sync=lambda val: pac_row.set_visible(val == "auto"),
            )
            if gsettings_has_key(proxy_gs, "autoconfig-url"):
                pac_row.set_text(proxy_gs.get_string("autoconfig-url"))
                pac_row.connect(
                    "changed",
                    lambda r: proxy_gs.set_string("autoconfig-url", r.get_text().strip()),
                )
        else:
            mode_row.set_sensitive(False)
            pac_row.set_visible(False)
        proxy_grp.add(mode_row)
        proxy_grp.add(pac_row)

        adv_row = Adw.ActionRow(title=t("net_adv_btn"))
        btn_adv = Gtk.Button(label=t("btn_open_settings"))
        btn_adv.add_css_class("pill")
        btn_adv.set_valign(Gtk.Align.CENTER)
        btn_adv.connect(
            "clicked",
            lambda _b: launch_detached(["nm-connection-editor"])
            or self._notify(t("net_adv_missing")),
        )
        adv_row.add_suffix(btn_adv)
        proxy_grp.add(adv_row)

        if has_nmcli():
            self._refresh_async(rescan=False)
        else:
            self._wifi_row.set_sensitive(False)
            self._airplane_row.set_sensitive(False)
            self._scan_btn.set_sensitive(False)
            self._hidden_row.set_sensitive(False)

    def _notify(self, msg: str) -> None:
        if self._on_toast:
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

                self._saved_by_name = {c["name"]: c for c in saved}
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
            r = _safe_row(t("net_empty_visible"))
            r.set_sensitive(False)
            self._visible_grp.add(r)
            self._visible_rows.append(r)
            return
        for net in nets[:14]:
            ssid = net["ssid"]
            sec = net.get("security") or ""
            sig = int(net.get("signal", 0))
            in_use = bool(net.get("in_use"))
            freq = net.get("freq") or ""

            if in_use:
                sub = f"{t('net_connected_badge')} • {t('net_signal_lbl', pct=sig)}"
            else:
                sec_lbl = sec if sec and sec != "--" else "-"
                sub = f"{t('net_signal_lbl', pct=sig)} • {sec_lbl}"

            row = _safe_row(ssid, sub)
            icon_name = (
                "network-wireless-signal-excellent-symbolic"
                if sig >= 70
                else ("network-wireless-signal-good-symbolic" if sig >= 45 else "network-wireless-signal-weak-symbolic")
            )
            row.add_prefix(Gtk.Image.new_from_icon_name(safe_icon([icon_name, "network-wireless-symbolic"])))

            if sec and sec != "--":
                lock_ic = Gtk.Image.new_from_icon_name(safe_icon(["network-wireless-encrypted-symbolic", "channel-secure-symbolic"]))
                lock_ic.add_css_class("dim-label")
                lock_ic.set_valign(Gtk.Align.CENTER)
                row.add_suffix(lock_ic)

            saved_match = self._saved_by_name.get(ssid)
            if in_use or saved_match:
                uuid = saved_match["uuid"] if saved_match else ""
                b_qr = Gtk.Button(icon_name=safe_icon(["view-grid-symbolic", "camera-photo-symbolic"]))
                b_qr.add_css_class("flat")
                b_qr.add_css_class("circular")
                b_qr.set_valign(Gtk.Align.CENTER)
                b_qr.set_tooltip_text(t("net_qr_btn"))
                b_qr.connect("clicked", lambda _b, s=ssid, u=uuid, sc=sec: self._open_wifi_qr_dialog(s, u, sc))

                b_det = Gtk.Button(icon_name=safe_icon(["emblem-system-symbolic", "preferences-system-symbolic"]))
                b_det.add_css_class("flat")
                b_det.add_css_class("circular")
                b_det.set_valign(Gtk.Align.CENTER)
                b_det.set_tooltip_text(t("net_details_btn"))
                b_det.connect(
                    "clicked",
                    lambda _b, s=ssid, u=uuid, sg=sig, sc=sec, fq=freq, active=in_use: self._open_network_details_dialog(
                        s, u, sg, sc, fq, active
                    ),
                )
                row.add_suffix(b_qr)
                row.add_suffix(b_det)

            if in_use:
                chk = Gtk.Image.new_from_icon_name(safe_icon(["object-select-symbolic", "emblem-ok-symbolic"]))
                chk.set_valign(Gtk.Align.CENTER)
                row.add_suffix(chk)
                row.set_activatable(True)
                uuid = saved_match["uuid"] if saved_match else ""
                row.connect(
                    "activated",
                    lambda _r, s=ssid, u=uuid, sg=sig, sc=sec, fq=freq: self._open_network_details_dialog(
                        s, u, sg, sc, fq, True
                    ),
                )
            else:
                row.set_activatable(True)
                row.connect("activated", lambda _r, n=net: self._on_connect_wifi(n))

            self._visible_grp.add(row)
            self._visible_rows.append(row)

    def _populate_saved(self, conns: list[dict[str, Any]]) -> None:
        self._clear_group(self._saved_grp, self._saved_rows)
        if not conns:
            r = _safe_row(t("net_empty_saved"))
            r.set_sensitive(False)
            self._saved_grp.add(r)
            self._saved_rows.append(r)
            return
        for c in conns:
            row = _safe_row(c["name"], t("net_connected_badge") if c["active"] else "")
            b_qr = Gtk.Button(icon_name=safe_icon(["view-grid-symbolic", "camera-photo-symbolic"]))
            b_qr.add_css_class("flat")
            b_qr.add_css_class("circular")
            b_qr.set_valign(Gtk.Align.CENTER)
            b_qr.set_tooltip_text(t("net_qr_btn"))
            b_qr.connect("clicked", lambda _b, s=c["name"], u=c["uuid"]: self._open_wifi_qr_dialog(s, u, ""))

            b_det = Gtk.Button(icon_name=safe_icon(["emblem-system-symbolic", "preferences-system-symbolic"]))
            b_det.add_css_class("flat")
            b_det.add_css_class("circular")
            b_det.set_valign(Gtk.Align.CENTER)
            b_det.set_tooltip_text(t("net_details_btn"))
            b_det.connect(
                "clicked",
                lambda _b, s=c["name"], u=c["uuid"], act=bool(c["active"]): self._open_network_details_dialog(
                    s, u, 0, "", "", act
                ),
            )
            row.add_suffix(b_qr)
            row.add_suffix(b_det)
            row.set_activatable(True)
            row.connect(
                "activated",
                lambda _r, s=c["name"], u=c["uuid"], act=bool(c["active"]): self._open_network_details_dialog(
                    s, u, 0, "", "", act
                ),
            )
            self._saved_grp.add(row)
            self._saved_rows.append(row)

    def _populate_eth(self, eths: list[dict[str, str]]) -> None:
        self._clear_group(self._eth_grp, self._eth_rows)
        if not eths:
            r = _safe_row(t("net_eth_disconnected"))
            r.add_prefix(Gtk.Image.new_from_icon_name(safe_icon(["network-wired-disconnected-symbolic", "network-wired-symbolic"])))
            self._eth_grp.add(r)
            self._eth_rows.append(r)
            return
        for e in eths:
            connected = e["state"] == "connected"
            r = _safe_row(
                e["device"],
                (f"{t('net_eth_connected')} ({e['connection']})" if connected else t("net_eth_disconnected")),
            )
            r.add_prefix(Gtk.Image.new_from_icon_name(safe_icon(["network-wired-symbolic"])))
            self._eth_grp.add(r)
            self._eth_rows.append(r)

    def _open_hidden_wifi_dialog(self) -> None:
        grp = Adw.PreferencesGroup()
        ssid_row = Adw.EntryRow(title=t("net_hidden_ssid"))
        sec_row = Adw.ComboRow(
            title=t("net_sec_type"),
            model=Gtk.StringList.new([t("net_sec_none"), t("net_sec_wpa2"), t("net_sec_wpa3")]),
        )
        sec_row.set_selected(1)
        pw_row = Adw.PasswordEntryRow(title=t("net_qr_pass"))
        sec_row.connect("notify::selected", lambda r, _p: pw_row.set_visible(int(r.get_selected()) != 0))
        grp.add(ssid_row)
        grp.add(sec_row)
        grp.add(pw_row)

        def _connect(_d: Any = None, resp: str = "connect") -> None:
            if resp != "connect":
                return
            ssid = ssid_row.get_text().strip()
            if not ssid:
                return
            sec_mode = ("none", "wpa", "sae")[int(sec_row.get_selected())]
            pw = pw_row.get_text() if sec_mode != "none" else ""
            self._run_bg(lambda: connect_hidden_wifi(ssid, sec_mode, pw))

        if hasattr(Adw, "AlertDialog"):
            dlg = Adw.AlertDialog.new(t("net_hidden_title"), t("net_hidden_desc"))
            dlg.set_extra_child(grp)
            dlg.add_response("cancel", t("btn_cancel"))
            dlg.add_response("connect", t("net_connect_btn"))
            dlg.set_response_appearance("connect", Adw.ResponseAppearance.SUGGESTED)
            dlg.set_default_response("connect")
            dlg.connect("response", lambda _d, r: _connect(_d, r))
            dlg.present(self._parent_window)
        else:
            legacy = Adw.MessageDialog(transient_for=self._parent_window, modal=True, heading=t("net_hidden_title"))
            legacy.set_extra_child(grp)
            legacy.add_response("cancel", t("btn_cancel"))
            legacy.add_response("connect", t("net_connect_btn"))
            legacy.connect("response", _connect)
            legacy.present()

    def _open_wifi_qr_dialog(self, ssid: str, uuid: str, security: str) -> None:
        def _worker() -> None:
            details = get_wifi_connection_details(ssid, uuid=uuid, security=security)

            def _show() -> bool:
                pw = details.get("password") or ""
                sec = details.get("security") or security
                if not pw and details.get("key_mgmt") == "none" and not security:
                    sec = "none"
                payload = format_wifi_qr_payload(ssid, pw, sec)

                box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=14)
                box.set_margin_top(16)
                box.set_margin_bottom(18)
                box.set_margin_start(18)
                box.set_margin_end(18)
                box.set_halign(Gtk.Align.CENTER)

                hint = Gtk.Label(label=t("net_qr_hint"), wrap=True, justify=Gtk.Justification.CENTER)
                hint.add_css_class("dim-label")
                box.append(hint)

                box.append(build_qr_widget(payload, pixel_size=224))

                grp = Adw.PreferencesGroup()
                r_ssid = _safe_row(t("net_qr_ssid"), ssid)
                r_ssid.set_subtitle_selectable(True)
                grp.add(r_ssid)
                r_pw = _safe_row(t("net_qr_pass"), pw if pw else t("net_qr_nopass"))
                r_pw.set_subtitle_selectable(True)
                grp.add(r_pw)
                box.append(grp)

                btn_copy = Gtk.Button(label=t("net_qr_copy"))
                btn_copy.add_css_class("pill")
                btn_copy.set_halign(Gtk.Align.CENTER)

                def _copy(_b: Gtk.Button) -> None:
                    disp = Gdk.Display.get_default()
                    if disp is not None:
                        disp.get_clipboard().set(f"SSID: {ssid}\nPassword: {pw or '-'}")
                        self._notify(t("net_qr_copied"))

                btn_copy.connect("clicked", _copy)
                box.append(btn_copy)

                if hasattr(Adw, "Dialog"):
                    dlg = Adw.Dialog()
                    dlg.set_title(f"{t('net_qr_title')} — {ssid}")
                    dlg.set_content_width(400)
                    dlg.set_content_height(510)
                    tb = Adw.ToolbarView()
                    tb.add_top_bar(Adw.HeaderBar())
                    sc = Gtk.ScrolledWindow()
                    sc.set_child(box)
                    tb.set_content(sc)
                    dlg.set_child(tb)
                    dlg.present(self._parent_window)
                else:
                    dlg = Adw.MessageDialog(transient_for=self._parent_window, modal=True, heading=t("net_qr_title"))
                    dlg.set_extra_child(box)
                    dlg.add_response("close", t("btn_ok"))
                    dlg.present()
                return False

            GLib.idle_add(_show)

        threading.Thread(target=_worker, daemon=True).start()

    def _open_network_details_dialog(
        self,
        ssid: str,
        uuid: str,
        signal: int,
        security: str,
        freq: str,
        in_use: bool,
    ) -> None:
        def _worker() -> None:
            details = get_wifi_connection_details(
                ssid, uuid=uuid, signal=signal, security=security, freq=freq
            )

            def _show() -> bool:
                res_uuid = details.get("uuid") or uuid
                dlg = Adw.Dialog() if hasattr(Adw, "Dialog") else None

                # --- Build 5 GNOME-parity tabs ---
                stack = Adw.ViewStack()
                stack.set_vexpand(True)

                # Tab 1: Details
                det_box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=16)
                det_box.set_margin_top(14)
                det_box.set_margin_bottom(20)
                det_box.set_margin_start(18)
                det_box.set_margin_end(18)

                info_grp = Adw.PreferencesGroup()
                sig_val = f"{details['signal']}%" if details.get("signal") else "-"
                for title_k, val in (
                    ("net_det_signal", sig_val),
                    ("net_det_security", details.get("security", "-")),
                    ("net_det_ipv4", details.get("ipv4", "-")),
                    ("net_det_ipv6", details.get("ipv6", "-")),
                    ("net_det_mac", details.get("mac", "-")),
                    ("net_det_freq", details.get("freq", "-")),
                    ("net_det_gateway", details.get("gateway", "-")),
                    ("net_det_dns", details.get("dns", "-")),
                ):
                    r = _safe_row(t(title_k), str(val or "-"))
                    r.set_subtitle_selectable(True)
                    info_grp.add(r)
                det_box.append(info_grp)

                opts_grp = Adw.PreferencesGroup()
                auto_sw = Adw.SwitchRow(title=t("net_det_autoconnect"))
                auto_sw.set_active(bool(details.get("autoconnect", True)))
                shared_sw = Adw.SwitchRow(title=t("net_det_shared"), subtitle=t("net_det_shared_desc"))
                shared_sw.set_active(bool(details.get("shared_users", True)))
                meter_sw = Adw.SwitchRow(title=t("net_det_metered"), subtitle=t("net_det_metered_desc"))
                meter_sw.set_active(bool(details.get("metered", False)))
                opts_grp.add(auto_sw)
                opts_grp.add(shared_sw)
                opts_grp.add(meter_sw)
                det_box.append(opts_grp)

                actions_box = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=10)
                actions_box.set_halign(Gtk.Align.CENTER)
                if in_use:
                    b_disc = Gtk.Button(label=t("net_disconnect_btn"))
                    b_disc.add_css_class("pill")
                    b_disc.connect(
                        "clicked",
                        lambda _b: (self._run_bg(lambda: disconnect_wifi_ssid(ssid)), dlg.close() if dlg else None),
                    )
                    actions_box.append(b_disc)
                if res_uuid:
                    b_forget = Gtk.Button(label=t("net_det_forget"))
                    b_forget.add_css_class("pill")
                    b_forget.add_css_class("destructive-action")
                    b_forget.connect(
                        "clicked",
                        lambda _b: (self._run_bg(lambda: forget_connection(res_uuid)), dlg.close() if dlg else None),
                    )
                    actions_box.append(b_forget)
                det_box.append(actions_box)

                sc_det = Gtk.ScrolledWindow()
                sc_det.set_child(det_box)
                stack.add_named(sc_det, "details")

                # Tab 2: Identity
                id_box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=16)
                id_box.set_margin_top(14)
                id_box.set_margin_bottom(20)
                id_box.set_margin_start(18)
                id_box.set_margin_end(18)
                id_grp = Adw.PreferencesGroup()
                ssid_e = Adw.EntryRow(title=t("net_id_ssid"))
                ssid_e.set_text(str(details.get("ssid") or ssid))
                bssid_e = Adw.EntryRow(title=t("net_id_bssid"))
                bssid_e.set_text(str(details.get("bssid") or ""))
                cmac_e = Adw.EntryRow(title=t("net_id_cloned_mac"))
                cmac_e.set_text(str(details.get("cloned_mac") or ""))
                mtu_adj = Gtk.Adjustment(value=int(details.get("mtu") or 0), lower=0, upper=9000, step_increment=10, page_increment=100)
                mtu_row = Adw.SpinRow(title=t("net_id_mtu"), adjustment=mtu_adj, digits=0)
                id_grp.add(ssid_e)
                id_grp.add(bssid_e)
                id_grp.add(cmac_e)
                id_grp.add(mtu_row)
                id_box.append(id_grp)
                sc_id = Gtk.ScrolledWindow()
                sc_id.set_child(id_box)
                stack.add_named(sc_id, "identity")

                # Tab 3: IPv4
                ip4_box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=16)
                ip4_box.set_margin_top(14)
                ip4_box.set_margin_bottom(20)
                ip4_box.set_margin_start(18)
                ip4_box.set_margin_end(18)
                ip4_grp = Adw.PreferencesGroup()
                ip4_method_row = Adw.ComboRow(
                    title=t("net_ip_method"),
                    model=Gtk.StringList.new([t("net_ip_auto"), t("net_ip_manual"), t("net_ip_link"), t("net_ip_shared"), t("net_ip_disabled")]),
                )
                cur_m4 = str(details.get("ipv4_method") or "auto")
                ip4_method_row.set_selected(IPV4_METHODS.index(cur_m4) if cur_m4 in IPV4_METHODS else 0)
                ip4_addr_e = Adw.EntryRow(title=t("net_ip_address"))
                ip4_addr_e.set_text(str(details.get("ipv4_addr_cfg") or ""))
                ip4_pref_e = Adw.EntryRow(title=t("net_ip_prefix"))
                ip4_pref_e.set_text(str(details.get("ipv4_prefix_cfg") or "24"))
                ip4_gw_e = Adw.EntryRow(title=t("net_det_gateway"))
                ip4_gw_e.set_text(str(details.get("ipv4_gateway_cfg") or ""))

                def _sync_ip4_vis(*_a: Any) -> None:
                    is_man = IPV4_METHODS[int(ip4_method_row.get_selected())] == "manual"
                    ip4_addr_e.set_visible(is_man)
                    ip4_pref_e.set_visible(is_man)
                    ip4_gw_e.set_visible(is_man)

                _sync_ip4_vis()
                ip4_method_row.connect("notify::selected", _sync_ip4_vis)

                ip4_dns_auto = Adw.SwitchRow(title=t("net_dns_auto_sw"))
                ip4_dns_auto.set_active(bool(details.get("ipv4_dns_auto", True)))
                ip4_dns_e = Adw.EntryRow(title=t("net_det_dns"))
                ip4_dns_e.set_text(str(details.get("ipv4_dns_cfg") or ""))
                ip4_dns_search_e = Adw.EntryRow(title=t("net_dns_search"))
                ip4_dns_search_e.set_text(str(details.get("ipv4_dns_search") or ""))

                for w in (ip4_method_row, ip4_addr_e, ip4_pref_e, ip4_gw_e, ip4_dns_auto, ip4_dns_e, ip4_dns_search_e):
                    ip4_grp.add(w)
                ip4_box.append(ip4_grp)
                sc_ip4 = Gtk.ScrolledWindow()
                sc_ip4.set_child(ip4_box)
                stack.add_named(sc_ip4, "ipv4")

                # Tab 4: IPv6
                ip6_box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=16)
                ip6_box.set_margin_top(14)
                ip6_box.set_margin_bottom(20)
                ip6_box.set_margin_start(18)
                ip6_box.set_margin_end(18)
                ip6_grp = Adw.PreferencesGroup()
                ip6_method_row = Adw.ComboRow(
                    title=t("net_ip_method"),
                    model=Gtk.StringList.new([t("net_ip_auto"), t("net_ip6_dhcp"), t("net_ip_manual"), t("net_ip_link"), t("net_ip_disabled")]),
                )
                cur_m6 = str(details.get("ipv6_method") or "auto")
                ip6_method_row.set_selected(IPV6_METHODS.index(cur_m6) if cur_m6 in IPV6_METHODS else 0)
                ip6_dns_auto = Adw.SwitchRow(title=t("net_dns_auto_sw"))
                ip6_dns_auto.set_active(bool(details.get("ipv6_dns_auto", True)))
                ip6_dns_e = Adw.EntryRow(title=t("net_det_dns"))
                ip6_dns_e.set_text(str(details.get("ipv6_dns_cfg") or ""))
                ip6_grp.add(ip6_method_row)
                ip6_grp.add(ip6_dns_auto)
                ip6_grp.add(ip6_dns_e)
                ip6_box.append(ip6_grp)
                sc_ip6 = Gtk.ScrolledWindow()
                sc_ip6.set_child(ip6_box)
                stack.add_named(sc_ip6, "ipv6")

                # Tab 5: Security
                sec_box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=16)
                sec_box.set_margin_top(14)
                sec_box.set_margin_bottom(20)
                sec_box.set_margin_start(18)
                sec_box.set_margin_end(18)
                sec_grp = Adw.PreferencesGroup()
                sec_type_row = Adw.ComboRow(
                    title=t("net_sec_type"),
                    model=Gtk.StringList.new([t("net_sec_none"), t("net_sec_wpa2"), t("net_sec_wpa3")]),
                )
                cur_km = str(details.get("key_mgmt") or "wpa-psk").lower()
                sec_idx = 0 if cur_km == "none" else (2 if "sae" in cur_km else 1)
                sec_type_row.set_selected(sec_idx)

                sec_pw_entry = Adw.PasswordEntryRow(title=t("net_qr_pass"))
                sec_pw_entry.set_text(str(details.get("password") or ""))
                sec_grp.add(sec_type_row)
                sec_grp.add(sec_pw_entry)
                sec_box.append(sec_grp)
                sc_sec = Gtk.ScrolledWindow()
                sc_sec.set_child(sec_box)
                stack.add_named(sc_sec, "security")

                # Calm sadeem-video segmented bar (border-radius: 10px, neutral gray, zero burgundy)
                tab_bar = Adw.ToggleGroup()
                tab_bar.add_css_class("sadeem-segmented-bar")
                tab_bar.set_halign(Gtk.Align.CENTER)
                tab_bar.set_margin_top(10)
                tab_bar.set_margin_bottom(2)
                for k, tk in (
                    ("details", "net_tab_details"),
                    ("identity", "net_tab_identity"),
                    ("ipv4", "net_tab_ipv4"),
                    ("ipv6", "net_tab_ipv6"),
                    ("security", "net_tab_security"),
                ):
                    tab_bar.add(Adw.Toggle(name=k, label=t(tk)))
                tab_bar.set_active_name("details")
                tab_bar.connect("notify::active-name", lambda g, _p: g.get_active_name() and stack.set_visible_child_name(g.get_active_name()))

                def _on_apply_clicked(_b: Gtk.Button) -> None:
                    if not res_uuid:
                        if dlg:
                            dlg.close()
                        return
                    payload_cfg = {
                        "autoconnect": bool(auto_sw.get_active()),
                        "shared_users": bool(shared_sw.get_active()),
                        "metered": bool(meter_sw.get_active()),
                        "ssid": ssid_e.get_text().strip() or ssid,
                        "bssid": bssid_e.get_text().strip(),
                        "cloned_mac": cmac_e.get_text().strip(),
                        "mtu": int(mtu_row.get_value()),
                        "ipv4_method": IPV4_METHODS[int(ip4_method_row.get_selected())],
                        "ipv4_addr_cfg": ip4_addr_e.get_text().strip(),
                        "ipv4_prefix_cfg": ip4_pref_e.get_text().strip() or "24",
                        "ipv4_gateway_cfg": ip4_gw_e.get_text().strip(),
                        "ipv4_dns_auto": bool(ip4_dns_auto.get_active()),
                        "ipv4_dns_cfg": ip4_dns_e.get_text().strip(),
                        "ipv4_dns_search": ip4_dns_search_e.get_text().strip(),
                        "ipv6_method": IPV6_METHODS[int(ip6_method_row.get_selected())],
                        "ipv6_dns_auto": bool(ip6_dns_auto.get_active()),
                        "ipv6_dns_cfg": ip6_dns_e.get_text().strip(),
                        "key_mgmt": SEC_KEY_MGMTS[int(sec_type_row.get_selected())],
                        "password": sec_pw_entry.get_text(),
                        "reactivate": in_use,
                    }

                    def _save() -> None:
                        ok, err = apply_wifi_connection_settings(res_uuid, payload_cfg)
                        GLib.idle_add(
                            lambda: (
                                self._notify(t("net_saved_ok") if ok else (err or t("net_saved_err"))),
                                self._refresh_async(rescan=False),
                                False,
                            )[2]
                        )

                    threading.Thread(target=_save, daemon=True).start()
                    if dlg:
                        dlg.close()

                if dlg is not None:
                    dlg.set_title(ssid)
                    dlg.set_content_width(540)
                    dlg.set_content_height(600)
                    tb = Adw.ToolbarView()
                    hbar = Adw.HeaderBar()
                    btn_cancel = Gtk.Button(label=t("btn_cancel"))
                    btn_cancel.connect("clicked", lambda _b: dlg.close())
                    btn_apply = Gtk.Button(label=t("btn_apply"))
                    btn_apply.add_css_class("suggested-action")
                    btn_apply.set_sensitive(bool(res_uuid))
                    btn_apply.connect("clicked", _on_apply_clicked)
                    hbar.pack_start(btn_cancel)
                    hbar.pack_end(btn_apply)
                    tb.add_top_bar(hbar)

                    vbox = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=4)
                    vbox.append(tab_bar)
                    vbox.append(stack)
                    tb.set_content(vbox)
                    dlg.set_child(tb)
                    dlg.present(self._parent_window)
                else:
                    legacy = Adw.MessageDialog(transient_for=self._parent_window, modal=True, heading=ssid)
                    legacy.set_extra_child(stack)
                    legacy.add_response("close", t("btn_ok"))
                    legacy.present()
                return False

            GLib.idle_add(_show)

        threading.Thread(target=_worker, daemon=True).start()

    def _run_bg(self, fn: Callable[[], Any], *, refresh: bool = True, toast: Optional[str] = None) -> None:
        def _w() -> None:
            res = fn()
            if isinstance(res, tuple):
                ok = bool(res[0])
                err = str(res[1] or "") if len(res) > 1 else ""
            elif isinstance(res, bool):
                ok = res
                err = ""
            else:
                ok = True
                err = ""

            def _done() -> bool:
                if not ok:
                    self._notify(err or t("net_saved_err"))
                    self._refresh_async(rescan=False)
                else:
                    if toast:
                        self._notify(toast)
                    if refresh:
                        self._refresh_async(rescan=False)
                return False

            GLib.idle_add(_done)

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
            pw = self._hs_pass_row.get_text().strip()
            if len(pw) < 8:
                pw = get_or_create_hotspot_password()
                self._hs_pass_row.set_text(pw)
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
