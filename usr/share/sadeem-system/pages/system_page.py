# -*- coding: utf-8 -*-
"""System & Recovery page + clean About Sadeem page."""

from __future__ import annotations

import os
import shutil
import threading
from typing import Any, Callable, Optional

import gi

gi.require_version("Gtk", "4.0")
gi.require_version("Adw", "1")
from gi.repository import Adw, Gdk, GLib, Gtk

from backends.system_backend import (
    collect_hardware_specs,
    find_shadowed_extensions,
    format_ostree_timestamp,
    get_datetime_status,
    get_sshd_enabled,
    list_ostree_deployments,
    pin_ostree_deployment,
    remove_shadowed_extensions,
    rollback_ostree_deployment,
    set_device_hostname,
    set_sshd_enabled,
)
from i18n import LANG, t
from utils import (
    SignalRegistry,
    bind_string_combo_row,
    bind_switch_row,
    build_page_header,
    create_badge,
    gsettings_has_key,
    launch_detached,
    open_gsettings,
    present_alert,
    safe_icon,
)


class SystemPage(Gtk.ScrolledWindow):
    """System configuration (Language, Date/Time, SSH, Users, Cloud Accounts) & Atomic Recovery."""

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
        self._ostree_info: dict[str, Any] = {"booted": None, "staged": None, "rollback": None, "deployments": []}
        self._ssh_syncing = False
        self._shadowed_uuids: list[str] = []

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
                ["emblem-system-symbolic", "system-run-symbolic"],
                t("sys_banner_title"),
                t("sys_banner_desc"),
            )
        )

        # 1. Language & Region
        loc_grp = Adw.PreferencesGroup(title=t("sys_locale_grp"))
        root.append(loc_grp)
        cur_locale = os.environ.get("LC_ALL") or os.environ.get("LANG") or LANG
        lang_row = Adw.ActionRow(title=t("sys_lang_title"), subtitle=cur_locale)
        btn_region = Gtk.Button(label=t("sys_lang_open_btn"))
        btn_region.add_css_class("pill")
        btn_region.set_valign(Gtk.Align.CENTER)
        btn_region.connect("clicked", lambda _b: launch_detached(["gnome-control-center", "region"]))
        lang_row.add_suffix(btn_region)
        loc_grp.add(lang_row)

        # 2. Date & Time
        dt_grp = Adw.PreferencesGroup(title=t("sys_datetime_grp"))
        root.append(dt_grp)
        self._tz_row = Adw.ActionRow(title=t("sys_tz_title"), subtitle="...")
        dt_grp.add(self._tz_row)

        iface_gs = open_gsettings("org.gnome.desktop.interface")
        fmt_row = Adw.ComboRow(
            title=t("sys_clock_24h_title"),
            model=Gtk.StringList.new(["24h", "12h"]),
        )
        if iface_gs is not None and gsettings_has_key(iface_gs, "clock-format"):
            bind_string_combo_row(iface_gs, "clock-format", fmt_row, ("24h", "12h"), signals=signals)
        else:
            fmt_row.set_sensitive(False)
        dt_grp.add(fmt_row)

        for key, title_k in (
            ("clock-show-date", "sys_clock_date_title"),
            ("clock-show-weekday", "sys_clock_weekday_title"),
            ("clock-show-seconds", "sys_clock_seconds_title"),
        ):
            sw = Adw.SwitchRow(title=t(title_k))
            if iface_gs is not None:
                bind_switch_row(iface_gs, key, sw, signals=signals)
            else:
                sw.set_sensitive(False)
            dt_grp.add(sw)

        # 3. Users, SSH Remote Login, and Cloud Accounts
        share_grp = Adw.PreferencesGroup(title=t("sys_sharing_grp"))
        root.append(share_grp)

        self._ssh_row = Adw.SwitchRow(title=t("sys_ssh_title"), subtitle=t("sys_ssh_desc"))
        self._ssh_row.set_sensitive(False)
        self._ssh_row.connect("notify::active", self._on_ssh_toggled)
        share_grp.add(self._ssh_row)

        users_row = Adw.ActionRow(title=t("sys_users_title"), subtitle=t("sys_users_desc"))
        btn_users = Gtk.Button(label=t("btn_open_settings"))
        btn_users.add_css_class("pill")
        btn_users.set_valign(Gtk.Align.CENTER)
        btn_users.connect("clicked", lambda _b: launch_detached(["gnome-control-center", "users"]))
        users_row.add_suffix(btn_users)
        share_grp.add(users_row)

        online_row = Adw.ActionRow(title=t("sys_online_title"), subtitle=t("sys_online_desc"))
        btn_online = Gtk.Button(label=t("sys_online_open"))
        btn_online.add_css_class("pill")
        btn_online.set_valign(Gtk.Align.CENTER)
        btn_online.connect("clicked", lambda _b: launch_detached(["gnome-control-center", "online-accounts"]))
        online_row.add_suffix(btn_online)
        share_grp.add(online_row)

        # 4. Atomic Recovery (rpm-ostree pin & rollback)
        rec_grp = Adw.PreferencesGroup(title=t("recovery_grp_title"), description=t("recovery_grp_desc"))
        root.append(rec_grp)

        self.rollback_current_row = Adw.ActionRow(title=t("rollback_current_title"), subtitle="...")
        self.btn_pin = Gtk.Button(label=t("recovery_pin_btn"))
        self.btn_pin.add_css_class("pill")
        self.btn_pin.set_valign(Gtk.Align.CENTER)
        self.btn_pin.set_sensitive(False)
        self.btn_pin.connect("clicked", self._on_pin_clicked)
        self.rollback_current_row.add_suffix(self.btn_pin)
        rec_grp.add(self.rollback_current_row)

        self.rollback_target_row = Adw.ActionRow(title=t("rollback_none_title"), subtitle=t("rollback_none_desc"))
        self.btn_rollback = Gtk.Button(label=t("rollback_btn"))
        self.btn_rollback.add_css_class("pill")
        self.btn_rollback.add_css_class("destructive-action")
        self.btn_rollback.set_valign(Gtk.Align.CENTER)
        self.btn_rollback.set_sensitive(False)
        self.btn_rollback.connect("clicked", self._on_rollback_clicked)
        self.rollback_target_row.add_suffix(self.btn_rollback)
        rec_grp.add(self.rollback_target_row)

        # 5. Shadowed Extensions Cleaner (hidden unless conflicts exist)
        self._shadow_grp = Adw.PreferencesGroup(title=t("ext_shadow_group_title"), description=t("ext_shadow_group_desc"))
        self._shadow_grp.set_visible(False)
        self._shadow_row = Adw.ActionRow(title=t("ext_shadow_row_title", count=0))
        btn_clean_ext = Gtk.Button(label=t("ext_shadow_remove_btn"))
        btn_clean_ext.add_css_class("pill")
        btn_clean_ext.add_css_class("destructive-action")
        btn_clean_ext.set_valign(Gtk.Align.CENTER)
        btn_clean_ext.connect("clicked", self._on_remove_shadowed_clicked)
        self._shadow_row.add_suffix(btn_clean_ext)
        self._shadow_grp.add(self._shadow_row)
        root.append(self._shadow_grp)

        self._refresh_async()

    def _notify(self, msg: str) -> None:
        if self._on_toast is not None:
            self._on_toast(msg)

    def _refresh_async(self) -> None:
        def _worker() -> None:
            dt = get_datetime_status()
            ssh_avail, ssh_active = get_sshd_enabled()
            ostree = list_ostree_deployments()
            shadowed = find_shadowed_extensions()

            def _apply() -> bool:
                self._tz_row.set_subtitle(dt.get("timezone") or "-")
                self._ssh_syncing = True
                try:
                    self._ssh_row.set_active(bool(ssh_active))
                    self._ssh_row.set_sensitive(bool(ssh_avail))
                finally:
                    self._ssh_syncing = False
                self._apply_ostree_ui(ostree)
                self._apply_shadowed_ui(shadowed)
                return False

            GLib.idle_add(_apply)

        threading.Thread(target=_worker, daemon=True).start()

    def _apply_ostree_ui(self, parsed: dict[str, Any]) -> None:
        self._ostree_info = parsed
        booted = parsed.get("booted")
        rollback = parsed.get("rollback")

        if booted:
            ver = booted.get("version") or "-"
            ts_str = format_ostree_timestamp(booted.get("timestamp"))
            pin_tag = f" • [{t('recovery_pinned_badge')}]" if booted.get("pinned") else ""
            sub = (f"{ver} • {ts_str}" if ts_str else ver) + pin_tag
            self.rollback_current_row.set_subtitle(sub)
            self.btn_pin.set_label(t("recovery_unpin_btn") if booted.get("pinned") else t("recovery_pin_btn"))
            self.btn_pin.set_sensitive(shutil.which("ostree") is not None)
        else:
            self.rollback_current_row.set_subtitle("-")
            self.btn_pin.set_sensitive(False)

        if rollback:
            ver = rollback.get("version") or "-"
            ts_str = format_ostree_timestamp(rollback.get("timestamp"))
            self.rollback_target_row.set_title(t("rollback_prev_title"))
            self.rollback_target_row.set_subtitle(f"{ver} • {ts_str}" if ts_str else ver)
            self.btn_rollback.set_sensitive(True)
        else:
            self.rollback_target_row.set_title(t("rollback_none_title"))
            self.rollback_target_row.set_subtitle(t("rollback_none_desc"))
            self.btn_rollback.set_sensitive(False)

    def _apply_shadowed_ui(self, uuids: list[str]) -> None:
        self._shadowed_uuids = list(uuids or [])
        if self._shadowed_uuids:
            self._shadow_row.set_title(t("ext_shadow_row_title", count=len(self._shadowed_uuids)))
            self._shadow_row.set_subtitle(", ".join(self._shadowed_uuids))
            self._shadow_grp.set_visible(True)
        else:
            self._shadow_grp.set_visible(False)

    def _on_ssh_toggled(self, sw: Adw.SwitchRow, _pspec: Any) -> None:
        if self._ssh_syncing:
            return
        want = bool(sw.get_active())
        sw.set_sensitive(False)

        def _worker() -> None:
            ok = set_sshd_enabled(want)

            def _done() -> bool:
                sw.set_sensitive(True)
                if ok:
                    self._notify(t("sys_ssh_updated"))
                else:
                    self._refresh_async()
                return False

            GLib.idle_add(_done)

        threading.Thread(target=_worker, daemon=True).start()

    def _on_pin_clicked(self, _btn: Gtk.Button) -> None:
        booted = self._ostree_info.get("booted")
        if not booted:
            return
        currently_pinned = bool(booted.get("pinned"))
        idx = int(booted.get("index", 0))
        ver = booted.get("version") or "-"

        def _do_pin() -> None:
            self.btn_pin.set_sensitive(False)

            def _worker() -> None:
                res = pin_ostree_deployment(idx, unpin=currently_pinned)

                def _done() -> bool:
                    self._refresh_async()
                    if res.returncode == 0:
                        self._notify(t("recovery_pin_done"))
                    return False

                GLib.idle_add(_done)

            threading.Thread(target=_worker, daemon=True).start()

        if currently_pinned:
            _do_pin()
        else:
            present_alert(
                self._parent_window,
                t("recovery_pin_confirm_title"),
                t("recovery_pin_confirm_body", version=ver),
                confirm_id="pin",
                confirm_label=t("recovery_pin_btn"),
                cancel_label=t("btn_cancel"),
                appearance=Adw.ResponseAppearance.SUGGESTED,
                on_confirm=_do_pin,
            )

    def _on_rollback_clicked(self, _btn: Gtk.Button) -> None:
        rollback = self._ostree_info.get("rollback")
        if not rollback:
            return
        ver = rollback.get("version") or t("rollback_prev_title")

        def _do_rollback() -> None:
            self.btn_rollback.set_sensitive(False)

            def _worker() -> None:
                res = rollback_ostree_deployment()

                def _done() -> bool:
                    self._refresh_async()
                    if res.returncode == 0:
                        present_alert(
                            self._parent_window,
                            t("rollback_success_title"),
                            t("rollback_success_body"),
                            confirm_id="reboot",
                            confirm_label=t("btn_reboot_now"),
                            cancel_label=t("btn_ok"),
                            appearance=Adw.ResponseAppearance.SUGGESTED,
                            on_confirm=lambda: launch_detached(["systemctl", "reboot"]),
                        )
                    elif res.returncode in (126, 127):
                        self._notify(t("rollback_cancelled"))
                    else:
                        present_alert(
                            self._parent_window,
                            t("rollback_failed_title"),
                            f"{t('rollback_failed_body')}\n\n{(res.stderr or res.stdout or '').strip()}",
                            cancel_label=t("btn_ok"),
                        )
                    return False

                GLib.idle_add(_done)

            threading.Thread(target=_worker, daemon=True).start()

        present_alert(
            self._parent_window,
            t("rollback_confirm_title"),
            t("rollback_confirm_body", version=ver),
            confirm_id="rollback",
            confirm_label=t("rollback_confirm_action"),
            cancel_label=t("btn_cancel"),
            appearance=Adw.ResponseAppearance.DESTRUCTIVE,
            on_confirm=_do_rollback,
        )

    def _on_remove_shadowed_clicked(self, _btn: Gtk.Button) -> None:
        if not self._shadowed_uuids:
            return
        listing = "\n".join(f"• {u}" for u in self._shadowed_uuids)

        def _do_clean() -> None:
            removed, _errs = remove_shadowed_extensions(self._shadowed_uuids)
            self._refresh_async()
            if removed:
                present_alert(
                    self._parent_window,
                    t("ext_shadow_relogin_title"),
                    t("ext_shadow_relogin_body"),
                    cancel_label=t("btn_ok"),
                )

        present_alert(
            self._parent_window,
            t("ext_shadow_dlg_title"),
            t("ext_shadow_dlg_body", uuids=listing),
            confirm_id="clean",
            confirm_label=t("ext_shadow_remove_btn"),
            cancel_label=t("btn_cancel"),
            appearance=Adw.ResponseAppearance.DESTRUCTIVE,
            on_confirm=_do_clean,
        )


class AboutPage(Gtk.ScrolledWindow):
    """Clean About Sadeem OS page (Sadeem emblem, editable device name, real hardware specs, copy specs)."""

    def __init__(
        self,
        *,
        parent_window: Optional[Gtk.Window] = None,
        on_toast: Optional[Callable[[str], None]] = None,
    ) -> None:
        super().__init__()
        self.set_vexpand(True)
        self.set_overlay_scrolling(False)
        self._parent_window = parent_window
        self._on_toast = on_toast
        self._specs: dict[str, str] = {}

        clamp = Adw.Clamp()
        clamp.set_maximum_size(760)
        clamp.set_tightening_threshold(520)
        self.set_child(clamp)

        root = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=20)
        root.set_valign(Gtk.Align.START)
        root.set_margin_top(24)
        root.set_margin_bottom(28)
        root.set_margin_start(20)
        root.set_margin_end(20)
        clamp.set_child(root)

        # Clean Sadeem emblem header (no GNOME donate banner!)
        hero = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=10)
        hero.set_halign(Gtk.Align.CENTER)
        hero.append(create_badge(["sadeem-system", "sadeem-logo", "computer-symbolic"], size=88, icon_size=48))
        title_lbl = Gtk.Label(label=t("about_banner_title"))
        title_lbl.add_css_class("title-1")
        sub_lbl = Gtk.Label(label=t("about_banner_desc"))
        sub_lbl.add_css_class("dim-label")
        hero.append(title_lbl)
        hero.append(sub_lbl)
        root.append(hero)

        # 1. Editable Device Identity
        id_grp = Adw.PreferencesGroup(title=t("about_device_grp"))
        root.append(id_grp)
        self._host_row = Adw.ActionRow(title=t("about_hostname_title"), subtitle="...")
        btn_rename = Gtk.Button(label=t("about_rename_btn"))
        btn_rename.add_css_class("pill")
        btn_rename.set_valign(Gtk.Align.CENTER)
        btn_rename.connect("clicked", self._on_rename_clicked)
        self._host_row.add_suffix(btn_rename)
        id_grp.add(self._host_row)

        # 2. Hardware Specifications + Copy Specifications
        specs_grp = Adw.PreferencesGroup(title=t("about_specs_grp"))
        self._copy_btn = Gtk.Button(label=t("about_copy_btn"))
        self._copy_btn.add_css_class("pill")
        self._copy_btn.connect("clicked", self._on_copy_clicked)
        specs_grp.set_header_suffix(self._copy_btn)
        root.append(specs_grp)

        self._spec_rows: dict[str, Adw.ActionRow] = {}
        for key, title_k in (
            ("os", "about_os_title"),
            ("cpu", "about_cpu_title"),
            ("gpu", "about_gpu_title"),
            ("memory", "about_mem_title"),
            ("disk", "about_disk_title"),
            ("kernel", "about_kernel_title"),
        ):
            r = Adw.ActionRow(title=t(title_k), subtitle="...")
            r.set_subtitle_selectable(True)
            specs_grp.add(r)
            self._spec_rows[key] = r

        self._load_specs_async()

    def _notify(self, msg: str) -> None:
        if self._on_toast is not None:
            self._on_toast(msg)

    def _load_specs_async(self) -> None:
        def _worker() -> None:
            specs = collect_hardware_specs()

            def _apply() -> bool:
                self._specs = specs
                self._host_row.set_subtitle(specs.get("hostname", "-"))
                for key, row in self._spec_rows.items():
                    row.set_subtitle(specs.get(key, "-"))
                return False

            GLib.idle_add(_apply)

        threading.Thread(target=_worker, daemon=True).start()

    def _on_rename_clicked(self, _btn: Gtk.Button) -> None:
        entry = Gtk.Entry()
        entry.set_text(self._specs.get("hostname", ""))

        def _handle(resp: str) -> None:
            if resp != "save":
                return
            new_name = entry.get_text().strip()
            try:
                ok, res_msg = set_device_hostname(new_name)
                if ok:
                    self._specs["hostname"] = res_msg
                    self._host_row.set_subtitle(res_msg)
                    self._notify(t("about_rename_ok"))
                else:
                    self._notify(res_msg or "Failed to update hostname")
            except ValueError as exc:
                self._notify(str(exc))

        if hasattr(Adw, "AlertDialog"):
            dlg = Adw.AlertDialog.new(t("about_rename_dlg_title"), t("about_rename_dlg_body"))
            dlg.set_extra_child(entry)
            dlg.add_response("cancel", t("btn_cancel"))
            dlg.add_response("save", t("btn_apply"))
            dlg.set_response_appearance("save", Adw.ResponseAppearance.SUGGESTED)
            dlg.set_default_response("save")
            dlg.connect("response", lambda _d, r: _handle(r))
            dlg.present(self._parent_window)
        else:
            dlg = Adw.MessageDialog(transient_for=self._parent_window, modal=True, heading=t("about_rename_dlg_title"), body=t("about_rename_dlg_body"))
            dlg.set_extra_child(entry)
            dlg.add_response("cancel", t("btn_cancel"))
            dlg.add_response("save", t("btn_apply"))
            dlg.connect("response", lambda _d, r: _handle(r))
            dlg.present()

    def _on_copy_clicked(self, _btn: Gtk.Button) -> None:
        lines = [
            f"{t('about_hostname_title')}: {self._specs.get('hostname', '-')}",
            f"{t('about_os_title')}: {self._specs.get('os', '-')}",
            f"{t('about_cpu_title')}: {self._specs.get('cpu', '-')}",
            f"{t('about_gpu_title')}: {self._specs.get('gpu', '-')}",
            f"{t('about_mem_title')}: {self._specs.get('memory', '-')}",
            f"{t('about_disk_title')}: {self._specs.get('disk', '-')}",
            f"{t('about_kernel_title')}: {self._specs.get('kernel', '-')}",
        ]
        display = Gdk.Display.get_default()
        if display is not None:
            clipboard = display.get_clipboard()
            clipboard.set("\n".join(lines))
            self._notify(t("about_copied"))
