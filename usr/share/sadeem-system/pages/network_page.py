# -*- coding: utf-8 -*-
"""Network & Internet settings page: calm Libadwaita Wi-Fi list, Network Details, Wi-Fi QR sharing, Hotspot, DNS, Proxy."""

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
    connect_wifi,
    disconnect_wifi_ssid,
    forget_connection,
    get_active_dns_preset,
    get_radio_states,
    get_wifi_connection_details,
    has_nmcli,
    is_hotspot_active,
    list_ethernet_devices,
    list_saved_wifi_connections,
    list_wifi_networks,
    set_airplane_mode,
    set_connection_autoconnect,
    set_connection_metered,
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

        # 2. Visible Wi-Fi Networks
        self._visible_grp = Adw.PreferencesGroup(title=t("net_visible_grp"))
        self._scan_btn = Gtk.Button(label=t("net_scan_btn"))
        self._scan_btn.add_css_class("pill")
        self._scan_btn.connect("clicked", lambda _b: self._refresh_async(rescan=True))
        self._visible_grp.set_header_suffix(self._scan_btn)
        root.append(self._visible_grp)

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
        self._hs_pass_row.set_text("Sadeem1234")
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
            b_qr.connect("clicked", lambda _b, s=c["name"], u=c["uuid"]: self._open_wifi_qr_dialog(s, u, "WPA"))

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

    def _open_wifi_qr_dialog(self, ssid: str, uuid: str, security: str) -> None:
        def _worker() -> None:
            details = get_wifi_connection_details(ssid, uuid=uuid, security=security)

            def _show() -> bool:
                pw = details.get("password") or ""
                sec = details.get("security") or security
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

                body = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=16)
                body.set_margin_top(16)
                body.set_margin_bottom(20)
                body.set_margin_start(18)
                body.set_margin_end(18)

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
                body.append(info_grp)

                opts_grp = Adw.PreferencesGroup()
                auto_sw = Adw.SwitchRow(title=t("net_det_autoconnect"))
                auto_sw.set_active(bool(details.get("autoconnect", True)))
                meter_sw = Adw.SwitchRow(title=t("net_det_metered"), subtitle=t("net_det_metered_desc"))
                meter_sw.set_active(bool(details.get("metered", False)))
                if res_uuid:
                    auto_sw.connect(
                        "notify::active",
                        lambda s, _p: self._run_bg(
                            lambda: set_connection_autoconnect(res_uuid, s.get_active()), refresh=False
                        ),
                    )
                    meter_sw.connect(
                        "notify::active",
                        lambda s, _p: self._run_bg(
                            lambda: set_connection_metered(res_uuid, s.get_active()), refresh=False
                        ),
                    )
                else:
                    auto_sw.set_sensitive(False)
                    meter_sw.set_sensitive(False)
                opts_grp.add(auto_sw)
                opts_grp.add(meter_sw)
                body.append(opts_grp)

                actions_box = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=10)
                actions_box.set_halign(Gtk.Align.CENTER)
                if in_use:
                    b_disc = Gtk.Button(label=t("net_disconnect_btn"))
                    b_disc.add_css_class("pill")
                    b_disc.connect(
                        "clicked",
                        lambda _b: (
                            self._run_bg(lambda: disconnect_wifi_ssid(ssid)),
                            dlg.close() if dlg else None,
                        ),
                    )
                    actions_box.append(b_disc)
                if res_uuid:
                    b_forget = Gtk.Button(label=t("net_det_forget"))
                    b_forget.add_css_class("pill")
                    b_forget.add_css_class("destructive-action")
                    b_forget.connect(
                        "clicked",
                        lambda _b: (
                            self._run_bg(lambda: forget_connection(res_uuid)),
                            dlg.close() if dlg else None,
                        ),
                    )
                    actions_box.append(b_forget)
                body.append(actions_box)

                if dlg is not None:
                    dlg.set_title(f"{ssid} — {t('net_det_title')}")
                    dlg.set_content_width(480)
                    dlg.set_content_height(600)
                    tb = Adw.ToolbarView()
                    tb.add_top_bar(Adw.HeaderBar())
                    sc = Gtk.ScrolledWindow()
                    sc.set_child(body)
                    tb.set_content(sc)
                    dlg.set_child(tb)
                    dlg.present(self._parent_window)
                else:
                    legacy = Adw.MessageDialog(transient_for=self._parent_window, modal=True, heading=ssid)
                    legacy.set_extra_child(body)
                    legacy.add_response("close", t("btn_ok"))
                    legacy.present()
                return False

            GLib.idle_add(_show)

        threading.Thread(target=_worker, daemon=True).start()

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
