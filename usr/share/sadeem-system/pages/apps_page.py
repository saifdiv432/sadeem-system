# -*- coding: utf-8 -*-
"""Apps, Startup (.config/autostart), Notifications, and Simplified Flatpak Permissions page."""

from __future__ import annotations

import threading
from typing import Any, Callable, Optional

import gi

gi.require_version("Gtk", "4.0")
gi.require_version("Adw", "1")
from gi.repository import Adw, Gio, GLib, Gtk

from backends.apps_backend import (
    DEFAULT_APP_ROLES,
    get_apps_for_role,
    get_flatpak_permissions,
    list_installed_flatpaks,
    list_notification_apps,
    set_default_app_for_mimes,
    set_flatpak_permission,
)
from backends.autostart_backend import (
    add_autostart_app,
    add_autostart_from_app_info,
    list_autostart_entries,
    remove_user_autostart,
    set_autostart_enabled,
)
from i18n import t
from utils import (
    SignalRegistry,
    bind_switch_row,
    build_page_header,
    open_gsettings,
    safe_icon,
)


class AppsPage(Gtk.ScrolledWindow):
    """Unified Apps, Autostart, Notifications, and Flatpak Permissions settings page."""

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
        self._autostart_rows: list[Gtk.Widget] = []
        self._flatpaks: list[dict[str, str]] = []
        self._fp_syncing = False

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
                ["view-app-grid-symbolic", "applications-other-symbolic"],
                t("apps_banner_title"),
                t("apps_banner_desc"),
            )
        )

        # 1. Default Applications
        def_grp = Adw.PreferencesGroup(title=t("apps_defaults_grp"), description=t("apps_defaults_desc"))
        root.append(def_grp)
        for title_k, primary_mime, all_mimes in DEFAULT_APP_ROLES:
            candidates, sel_idx = get_apps_for_role(primary_mime)
            labels = [app.get_display_name() or app.get_id() or "?" for app in candidates] or ["-"]
            row = Adw.ComboRow(title=t(title_k), model=Gtk.StringList.new(labels))
            if candidates:
                row.set_selected(sel_idx)
                state = {"busy": False}

                def _on_sel(r: Adw.ComboRow, _pspec: Any, cands=candidates, mimes=all_mimes, st=state) -> None:
                    if st["busy"]:
                        return
                    idx = int(r.get_selected())
                    if 0 <= idx < len(cands):
                        st["busy"] = True
                        try:
                            if set_default_app_for_mimes(cands[idx], mimes):
                                self._notify(t("apps_default_saved"))
                        finally:
                            st["busy"] = False

                row.connect("notify::selected", _on_sel)
            else:
                row.set_sensitive(False)
            def_grp.add(row)

        # 2. Startup Applications (~/.config/autostart)
        self._auto_grp = Adw.PreferencesGroup(title=t("apps_autostart_grp"), description=t("apps_autostart_desc"))
        add_btn = Gtk.Button(label=t("apps_autostart_add"))
        add_btn.add_css_class("pill")
        add_btn.connect("clicked", lambda _b: self._open_add_autostart_dialog())
        self._auto_grp.set_header_suffix(add_btn)
        root.append(self._auto_grp)
        self._reload_autostart_list()

        # 3. Notifications
        notif_grp = Adw.PreferencesGroup(title=t("apps_notif_grp"))
        root.append(notif_grp)
        notif_gs = open_gsettings("org.gnome.desktop.notifications")

        dnd_row = Adw.SwitchRow(title=t("apps_notif_dnd_title"), subtitle=t("apps_notif_dnd_desc"))
        lock_notif_row = Adw.SwitchRow(title=t("apps_notif_lock_title"), subtitle=t("apps_notif_lock_desc"))
        if notif_gs is not None:
            bind_switch_row(notif_gs, "show-banners", dnd_row, inverted=True, signals=signals)
            bind_switch_row(notif_gs, "show-in-lock-screen", lock_notif_row, signals=signals)
        else:
            dnd_row.set_sensitive(False)
            lock_notif_row.set_sensitive(False)
        notif_grp.add(dnd_row)
        notif_grp.add(lock_notif_row)

        app_notif_exp = Adw.ExpanderRow(title=t("apps_notif_per_app"))
        notif_apps = list_notification_apps()
        for entry in notif_apps[:25]:
            sw = Adw.SwitchRow(title=entry["name"])
            bind_switch_row(entry["settings"], "enable", sw, signals=signals)
            app_notif_exp.add_row(sw)
        if not notif_apps:
            app_notif_exp.set_sensitive(False)
        notif_grp.add(app_notif_exp)

        # 4. Simplified Flatpak Permissions
        self._fp_grp = Adw.PreferencesGroup(title=t("apps_flatpak_grp"), description=t("apps_flatpak_desc"))
        root.append(self._fp_grp)

        self._fp_combo = Adw.ComboRow(title=t("apps_flatpak_select"), model=Gtk.StringList.new([t("apps_flatpak_none")]))
        self._fp_combo.set_sensitive(False)
        self._fp_combo.connect("notify::selected", self._on_flatpak_app_selected)
        self._fp_grp.add(self._fp_combo)

        self._fp_net_row = Adw.SwitchRow(title=t("apps_flatpak_net"), subtitle=t("apps_flatpak_net_desc"))
        self._fp_home_row = Adw.SwitchRow(title=t("apps_flatpak_home"), subtitle=t("apps_flatpak_home_desc"))
        self._fp_gpu_row = Adw.SwitchRow(title=t("apps_flatpak_gpu"), subtitle=t("apps_flatpak_gpu_desc"))
        for perm_key, sw in (("network", self._fp_net_row), ("home", self._fp_home_row), ("gpu", self._fp_gpu_row)):
            sw.set_sensitive(False)
            sw.connect("notify::active", self._on_flatpak_perm_toggled, perm_key)
            self._fp_grp.add(sw)

        self._load_flatpaks_async()

    def _notify(self, msg: str) -> None:
        if self._on_toast is not None:
            self._on_toast(msg)

    def _reload_autostart_list(self) -> None:
        for w in self._autostart_rows:
            self._auto_grp.remove(w)
        self._autostart_rows.clear()

        entries = list_autostart_entries()
        if not entries:
            empty = Adw.ActionRow(title=t("apps_autostart_empty"))
            empty.set_sensitive(False)
            self._auto_grp.add(empty)
            self._autostart_rows.append(empty)
            return

        for entry in entries:
            src_lbl = t("apps_autostart_user") if entry["source"] == "user" else t("apps_autostart_sys")
            sub = f"{src_lbl} • {entry['exec']}"
            sw = Adw.SwitchRow(title=entry["name"], subtitle=sub)
            sw.set_active(bool(entry["enabled"]))

            guard = {"busy": False}

            def _on_toggle(r: Adw.SwitchRow, _pspec: Any, fn=entry["filename"], st=guard) -> None:
                if st["busy"]:
                    return
                st["busy"] = True
                try:
                    set_autostart_enabled(fn, r.get_active())
                finally:
                    st["busy"] = False

            sw.connect("notify::active", _on_toggle)

            if entry.get("is_user_only"):
                del_btn = Gtk.Button(icon_name=safe_icon(["user-trash-symbolic", "edit-delete-symbolic"]))
                del_btn.add_css_class("flat")
                del_btn.set_valign(Gtk.Align.CENTER)
                del_btn.set_tooltip_text(t("btn_remove"))

                def _on_delete(_b: Gtk.Button, fn=entry["filename"]) -> None:
                    remove_user_autostart(fn)
                    self._reload_autostart_list()

                del_btn.connect("clicked", _on_delete)
                sw.add_suffix(del_btn)

            self._auto_grp.add(sw)
            self._autostart_rows.append(sw)

    def _open_add_autostart_dialog(self) -> None:
        dlg = Adw.Dialog() if hasattr(Adw, "Dialog") else None
        if dlg is None:
            self._open_legacy_add_autostart_dialog()
            return

        dlg.set_title(t("apps_autostart_picker_title"))
        dlg.set_content_width(480)
        dlg.set_content_height(560)

        toolbar = Adw.ToolbarView()
        hbar = Adw.HeaderBar()
        toolbar.add_top_bar(hbar)

        root_box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=10)
        root_box.set_margin_top(12)
        root_box.set_margin_bottom(14)
        root_box.set_margin_start(14)
        root_box.set_margin_end(14)

        search_e = Gtk.SearchEntry()
        search_e.set_placeholder_text(t("apps_autostart_search"))
        root_box.append(search_e)

        scroll = Gtk.ScrolledWindow()
        scroll.set_vexpand(True)
        listbox = Gtk.ListBox()
        listbox.add_css_class("boxed-list")
        listbox.set_selection_mode(Gtk.SelectionMode.NONE)
        scroll.set_child(listbox)
        root_box.append(scroll)

        app_rows: list[tuple[Adw.ActionRow, str]] = []
        apps = [a for a in Gio.AppInfo.get_all() if a.should_show()]
        apps.sort(key=lambda a: (a.get_display_name() or a.get_name() or "").lower())
        for app_info in apps:
            name = app_info.get_display_name() or app_info.get_name() or "?"
            desc = app_info.get_description() or (app_info.get_id() or "")
            row = Adw.ActionRow(title=name, subtitle=desc)
            gicon = app_info.get_icon()
            if gicon is not None:
                img = Gtk.Image.new_from_gicon(gicon)
            else:
                img = Gtk.Image.new_from_icon_name("application-x-executable-symbolic")
            img.set_pixel_size(28)
            row.add_prefix(img)

            btn_add = Gtk.Button(label=t("apps_autostart_add_row_btn"))
            btn_add.add_css_class("pill")
            btn_add.set_valign(Gtk.Align.CENTER)

            def _pick(_b: Gtk.Button, ai: Gio.AppInfo = app_info) -> None:
                try:
                    add_autostart_from_app_info(ai)
                    self._reload_autostart_list()
                    self._notify(t("apps_autostart_added"))
                    dlg.close()
                except Exception as exc:
                    self._notify(str(exc))

            btn_add.connect("clicked", _pick)
            row.add_suffix(btn_add)
            listbox.append(row)
            app_rows.append((row, f"{name} {desc} {app_info.get_id() or ''}".lower()))

        def _filter(entry: Gtk.SearchEntry, *_a: Any) -> None:
            q = (entry.get_text() or "").strip().lower()
            for r, hay in app_rows:
                r.set_visible((not q) or (q in hay))

        search_e.connect("notify::text", _filter)

        # Collapsed advanced section only for custom commands
        adv_grp = Adw.PreferencesGroup()
        adv_exp = Adw.ExpanderRow(title=t("apps_autostart_custom_exp"))
        adv_box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=8)
        adv_box.set_margin_top(8)
        adv_box.set_margin_bottom(8)
        adv_box.set_margin_start(12)
        adv_box.set_margin_end(12)
        name_e = Gtk.Entry(placeholder_text=t("apps_autostart_dlg_name"))
        cmd_e = Gtk.Entry(placeholder_text=t("apps_autostart_dlg_cmd"))
        btn_custom = Gtk.Button(label=t("btn_add"))
        btn_custom.add_css_class("suggested-action")
        btn_custom.add_css_class("pill")

        def _add_custom(_b: Gtk.Button) -> None:
            nm = name_e.get_text().strip()
            cm = cmd_e.get_text().strip()
            if not nm or not cm:
                return
            try:
                add_autostart_app(nm, cm)
                self._reload_autostart_list()
                self._notify(t("apps_autostart_added"))
                dlg.close()
            except Exception as exc:
                self._notify(str(exc))

        btn_custom.connect("clicked", _add_custom)
        adv_box.append(name_e)
        adv_box.append(cmd_e)
        adv_box.append(btn_custom)
        adv_row = Adw.PreferencesRow()
        adv_row.set_child(adv_box)
        adv_exp.add_row(adv_row)
        adv_grp.add(adv_exp)
        root_box.append(adv_grp)

        toolbar.set_content(root_box)
        dlg.set_child(toolbar)
        dlg.present(self._parent_window)

    def _open_legacy_add_autostart_dialog(self) -> None:
        box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=10)
        box.set_margin_top(6)
        name_e = Gtk.Entry(placeholder_text=t("apps_autostart_dlg_name"))
        cmd_e = Gtk.Entry(placeholder_text=t("apps_autostart_dlg_cmd"))
        box.append(name_e)
        box.append(cmd_e)
        dlg = Adw.MessageDialog(transient_for=self._parent_window, modal=True, heading=t("apps_autostart_picker_title"))
        dlg.set_extra_child(box)
        dlg.add_response("cancel", t("btn_cancel"))
        dlg.add_response("add", t("btn_add"))
        dlg.connect("response", lambda _d, r: (add_autostart_app(name_e.get_text().strip(), cmd_e.get_text().strip()), self._reload_autostart_list()) if r == "add" else None)
        dlg.present()

    def _load_flatpaks_async(self) -> None:
        def _worker() -> None:
            apps = list_installed_flatpaks()
            GLib.idle_add(self._apply_flatpaks_list, apps)

        threading.Thread(target=_worker, daemon=True).start()

    def _apply_flatpaks_list(self, apps: list[dict[str, str]]) -> bool:
        self._flatpaks = apps
        if not apps:
            self._fp_combo.set_model(Gtk.StringList.new([t("apps_flatpak_none")]))
            self._fp_combo.set_sensitive(False)
            return False
        labels = [f"{a['name']} ({a['id']})" for a in apps]
        self._fp_combo.set_model(Gtk.StringList.new(labels))
        self._fp_combo.set_sensitive(True)
        self._fp_combo.set_selected(0)
        self._refresh_selected_flatpak_perms()
        return False

    def _selected_flatpak_id(self) -> Optional[str]:
        idx = int(self._fp_combo.get_selected())
        if 0 <= idx < len(self._flatpaks):
            return self._flatpaks[idx]["id"]
        return None

    def _on_flatpak_app_selected(self, *_args: Any) -> None:
        self._refresh_selected_flatpak_perms()

    def _refresh_selected_flatpak_perms(self) -> None:
        aid = self._selected_flatpak_id()
        if not aid:
            return
        for sw in (self._fp_net_row, self._fp_home_row, self._fp_gpu_row):
            sw.set_sensitive(False)

        def _worker() -> None:
            perms = get_flatpak_permissions(aid)
            GLib.idle_add(self._apply_flatpak_perms_ui, aid, perms)

        threading.Thread(target=_worker, daemon=True).start()

    def _apply_flatpak_perms_ui(self, aid: str, perms: dict[str, bool]) -> bool:
        if self._selected_flatpak_id() != aid:
            return False
        self._fp_syncing = True
        try:
            self._fp_net_row.set_active(bool(perms.get("network")))
            self._fp_home_row.set_active(bool(perms.get("home")))
            self._fp_gpu_row.set_active(bool(perms.get("gpu")))
            for sw in (self._fp_net_row, self._fp_home_row, self._fp_gpu_row):
                sw.set_sensitive(True)
        finally:
            self._fp_syncing = False
        return False

    def _on_flatpak_perm_toggled(self, sw: Adw.SwitchRow, _pspec: Any, perm_key: str) -> None:
        if self._fp_syncing:
            return
        aid = self._selected_flatpak_id()
        if not aid:
            return
        desired = bool(sw.get_active())

        def _worker() -> None:
            ok = set_flatpak_permission(aid, perm_key, desired)

            def _done() -> bool:
                self._notify(t("apps_flatpak_updated") if ok else t("apps_flatpak_err"))
                if not ok:
                    self._refresh_selected_flatpak_perms()
                return False

            GLib.idle_add(_done)

        threading.Thread(target=_worker, daemon=True).start()
