# -*- coding: utf-8 -*-
"""Installed Applications explorer, Default Apps, Startup (.config/autostart), Notifications, and App Details modal."""

from __future__ import annotations

import threading
from typing import Any, Callable, Optional

import gi

gi.require_version("Gtk", "4.0")
gi.require_version("Adw", "1")
from gi.repository import Adw, Gio, GLib, Gtk

from backends.apps_backend import (
    DEFAULT_APP_ROLES,
    find_notification_settings_for_app,
    get_apps_for_role,
    get_flatpak_permissions,
    list_installed_desktop_apps,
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
    launch_detached,
    open_gsettings,
    open_sadeem_store,
    safe_icon,
    submit_bg,
)


def _safe_action_row(title: str, subtitle: str = "") -> Adw.ActionRow:
    r = Adw.ActionRow()
    r.set_use_markup(False)
    r.set_title(title)
    if subtitle:
        r.set_subtitle(subtitle)
    return r


class AppsPage(Gtk.ScrolledWindow):
    """Unified Installed Apps, Defaults, Autostart, and Notifications page."""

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
        self._installed_items: list[dict[str, Any]] = []
        self._installed_rows: list[tuple[Adw.ActionRow, str, int]] = []
        self._show_all_row: Optional[Adw.ActionRow] = None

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

        # 1. Installed Applications (no nested scrollbox: live count + first 6 + Show All (X) subpage)
        self._inst_grp = Adw.PreferencesGroup(title=t("apps_installed_grp"), description=t("apps_installed_desc"))
        root.append(self._inst_grp)

        self._inst_search = Gtk.SearchEntry()
        self._inst_search.set_placeholder_text(t("apps_installed_search"))
        self._inst_search.connect("notify::text", self._filter_installed_apps)
        search_row = Adw.ActionRow()
        search_row.set_activatable(False)
        search_row.set_child(self._inst_search)
        self._inst_search.set_margin_top(6)
        self._inst_search.set_margin_bottom(6)
        self._inst_search.set_margin_start(6)
        self._inst_search.set_margin_end(6)
        self._inst_grp.add(search_row)
        self._load_installed_apps_async()

        # 2. Default Applications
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

        # 3. Startup Applications (~/.config/autostart)
        self._auto_grp = Adw.PreferencesGroup(title=t("apps_autostart_grp"), description=t("apps_autostart_desc"))
        add_btn = Gtk.Button(label=t("apps_autostart_add"))
        add_btn.add_css_class("pill")
        add_btn.connect("clicked", lambda _b: self._open_add_autostart_dialog())
        self._auto_grp.set_header_suffix(add_btn)
        root.append(self._auto_grp)
        self._reload_autostart_list()

        # 4. Notifications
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
        notif_grp.add(app_notif_exp)

        def _load_notifs() -> None:
            notif_apps = list_notification_apps()

            def _apply_n() -> bool:
                for entry in notif_apps[:25]:
                    sw = Adw.SwitchRow()
                    sw.set_use_markup(False)
                    sw.set_title(entry["name"])
                    bind_switch_row(entry["settings"], "enable", sw, signals=signals)
                    app_notif_exp.add_row(sw)
                if not notif_apps:
                    app_notif_exp.set_sensitive(False)
                return False

            GLib.idle_add(_apply_n)

        submit_bg(_load_notifs)

    def _notify(self, msg: str) -> None:
        if self._on_toast is not None:
            self._on_toast(msg)

    def _load_installed_apps_async(self) -> None:
        def _worker() -> None:
            flatpaks = list_installed_flatpaks()
            items = list_installed_desktop_apps(flatpaks)
            GLib.idle_add(self._render_installed_apps, items)

        submit_bg(_worker)

    def _make_app_row(self, item: dict[str, Any]) -> Adw.ActionRow:
        src_txt = t("apps_type_flatpak") if item["is_flatpak"] else t("apps_type_system")
        sub = f"{src_txt} • {item['description']}" if item["description"] else src_txt
        row = _safe_action_row(item["name"], sub)
        gicon = item.get("gicon")
        img = Gtk.Image.new_from_gicon(gicon) if gicon is not None else Gtk.Image.new_from_icon_name("application-x-executable-symbolic")
        img.set_pixel_size(32)
        row.add_prefix(img)
        chev = Gtk.Image.new_from_icon_name(safe_icon(["go-next-symbolic"]))
        chev.add_css_class("dim-label")
        row.add_suffix(chev)
        row.set_activatable(True)
        row.connect("activated", lambda _r, app_dict=item: self._open_app_details_dialog(app_dict))
        return row

    def _render_installed_apps(self, items: list[dict[str, Any]]) -> bool:
        for row, _hay, _idx in self._installed_rows:
            self._inst_grp.remove(row)
        self._installed_rows.clear()
        if self._show_all_row is not None:
            self._inst_grp.remove(self._show_all_row)
            self._show_all_row = None

        self._installed_items = list(items)
        total = len(items)
        self._inst_grp.set_title(t("apps_installed_count", count=total))

        for idx, item in enumerate(items):
            row = self._make_app_row(item)
            self._inst_grp.add(row)
            self._installed_rows.append((row, f"{item['name']} {item['id']} {item['description']}".lower(), idx))

        if total > 6:
            all_row = _safe_action_row(t("apps_show_all_btn", count=total))
            all_row.add_prefix(Gtk.Image.new_from_icon_name(safe_icon(["view-app-grid-symbolic", "application-x-executable-symbolic"])))
            all_row.add_suffix(Gtk.Image.new_from_icon_name(safe_icon(["go-next-symbolic"])))
            all_row.set_activatable(True)
            all_row.connect("activated", lambda _r: self._open_all_apps_dialog())
            self._inst_grp.add(all_row)
            self._show_all_row = all_row

        self._filter_installed_apps(self._inst_search)
        return False

    def _filter_installed_apps(self, entry: Gtk.SearchEntry, *_args: Any) -> None:
        q = (entry.get_text() or "").strip().lower()
        for row, hay, idx in self._installed_rows:
            if not q:
                row.set_visible(idx < 6)
            else:
                row.set_visible(q in hay)
        if self._show_all_row is not None:
            self._show_all_row.set_visible(not q and len(self._installed_items) > 6)

    def _open_all_apps_dialog(self) -> None:
        total = len(self._installed_items)
        root_box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=12)
        root_box.set_margin_top(12)
        root_box.set_margin_bottom(16)
        root_box.set_margin_start(14)
        root_box.set_margin_end(14)

        search_e = Gtk.SearchEntry()
        search_e.set_placeholder_text(t("apps_installed_search"))
        root_box.append(search_e)

        scroll = Gtk.ScrolledWindow()
        scroll.set_vexpand(True)
        listbox = Gtk.ListBox()
        listbox.add_css_class("boxed-list")
        listbox.set_selection_mode(Gtk.SelectionMode.NONE)
        scroll.set_child(listbox)
        root_box.append(scroll)

        rows: list[tuple[Adw.ActionRow, str]] = []
        for item in self._installed_items:
            row = self._make_app_row(item)
            listbox.append(row)
            rows.append((row, f"{item['name']} {item['id']} {item['description']}".lower()))

        def _filt(e: Gtk.SearchEntry, *_a: Any) -> None:
            q = (e.get_text() or "").strip().lower()
            for r, h in rows:
                r.set_visible((not q) or (q in h))

        search_e.connect("notify::text", _filt)

        if hasattr(Adw, "Dialog"):
            dlg = Adw.Dialog()
            dlg.set_title(t("apps_installed_count", count=total))
            dlg.set_content_width(520)
            dlg.set_content_height(600)
            tb = Adw.ToolbarView()
            tb.add_top_bar(Adw.HeaderBar())
            tb.set_content(root_box)
            dlg.set_child(tb)
            dlg.present(self._parent_window)
        else:
            legacy = Adw.MessageDialog(transient_for=self._parent_window, modal=True, heading=t("apps_installed_count", count=total))
            legacy.set_extra_child(root_box)
            legacy.add_response("close", t("btn_ok"))
            legacy.present()

    def _open_app_details_dialog(self, item: dict[str, Any]) -> None:
        box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=16)
        box.set_margin_top(16)
        box.set_margin_bottom(20)
        box.set_margin_start(18)
        box.set_margin_end(18)

        # Clean header summary (icon + title)
        top_box = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=14)
        top_box.set_valign(Gtk.Align.CENTER)
        gicon = item.get("gicon")
        img = Gtk.Image.new_from_gicon(gicon) if gicon is not None else Gtk.Image.new_from_icon_name("application-x-executable-symbolic")
        img.set_pixel_size(48)
        top_box.append(img)

        tbox = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=2)
        tbox.set_valign(Gtk.Align.CENTER)
        tbox.set_hexpand(True)
        nlbl = Gtk.Label(label=item["name"], xalign=0, wrap=True)
        nlbl.add_css_class("title-2")
        dlbl = Gtk.Label(label=item["description"] or item["id"], xalign=0, wrap=True)
        dlbl.add_css_class("dim-label")
        tbox.append(nlbl)
        tbox.append(dlbl)
        top_box.append(tbox)
        box.append(top_box)

        meta_grp = Adw.PreferencesGroup()
        r_id = _safe_action_row(t("apps_detail_id"), item["id"])
        r_id.set_subtitle_selectable(True)
        r_type = _safe_action_row(
            t("apps_detail_type"),
            t("apps_type_flatpak") if item["is_flatpak"] else t("apps_type_system"),
        )
        meta_grp.add(r_id)
        meta_grp.add(r_type)
        box.append(meta_grp)

        # Per-app notifications + Flatpak permissions
        ctrl_grp = Adw.PreferencesGroup(title=t("apps_detail_perms"))
        box.append(ctrl_grp)

        dlg_signals = SignalRegistry()
        dlg_alive = {"open": True}

        notif_gs = find_notification_settings_for_app(item["id"])
        if notif_gs is not None:
            nsw = Adw.SwitchRow(title=t("apps_detail_notif"))
            bind_switch_row(notif_gs, "enable", nsw, signals=dlg_signals)
            ctrl_grp.add(nsw)

        if item["is_flatpak"] and item.get("flatpak_id"):
            fid = item["flatpak_id"]
            fp_sync = {"busy": True}
            net_sw = Adw.SwitchRow(title=t("apps_flatpak_net"), subtitle=t("apps_flatpak_net_desc"))
            home_sw = Adw.SwitchRow(title=t("apps_flatpak_home"), subtitle=t("apps_flatpak_home_desc"))
            gpu_sw = Adw.SwitchRow(title=t("apps_flatpak_gpu"), subtitle=t("apps_flatpak_gpu_desc"))
            for sw in (net_sw, home_sw, gpu_sw):
                sw.set_sensitive(False)
                ctrl_grp.add(sw)

            def _toggle(sw: Adw.SwitchRow, _p: Any, perm_key: str) -> None:
                if fp_sync["busy"]:
                    return
                want = bool(sw.get_active())

                def _w() -> None:
                    ok = set_flatpak_permission(fid, perm_key, want)

                    def _done() -> bool:
                        if not ok and dlg_alive["open"]:
                            fp_sync["busy"] = True
                            try:
                                sw.set_active(not want)
                            finally:
                                fp_sync["busy"] = False
                        self._notify(t("apps_flatpak_updated") if ok else t("apps_flatpak_err"))
                        return False

                    GLib.idle_add(_done)

                submit_bg(_w)

            net_sw.connect("notify::active", _toggle, "network")
            home_sw.connect("notify::active", _toggle, "home")
            gpu_sw.connect("notify::active", _toggle, "gpu")

            def _load_perms() -> None:
                perms = get_flatpak_permissions(fid)

                def _apply() -> bool:
                    if not dlg_alive["open"]:
                        return False
                    fp_sync["busy"] = True
                    try:
                        net_sw.set_active(bool(perms.get("network")))
                        home_sw.set_active(bool(perms.get("home")))
                        gpu_sw.set_active(bool(perms.get("gpu")))
                        for sw in (net_sw, home_sw, gpu_sw):
                            sw.set_sensitive(True)
                    finally:
                        fp_sync["busy"] = False
                    return False

                GLib.idle_add(_apply)

            submit_bg(_load_perms)
        elif notif_gs is None:
            info_r = _safe_action_row(t("apps_detail_no_perms"))
            info_r.set_sensitive(False)
            ctrl_grp.add(info_r)

        # Action bar: Open App + Manage in Sadeem Store
        act_box = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=10)
        act_box.set_halign(Gtk.Align.CENTER)

        btn_open = Gtk.Button(label=t("apps_detail_launch"))
        btn_open.add_css_class("pill")
        btn_open.add_css_class("suggested-action")

        def _launch(_b: Gtk.Button) -> None:
            try:
                item["app_info"].launch([], None)
                self._notify(t("apps_detail_launched"))
            except Exception as exc:
                self._notify(str(exc))

        btn_open.connect("clicked", _launch)
        act_box.append(btn_open)

        btn_store = Gtk.Button(label=t("apps_detail_store"))
        btn_store.add_css_class("pill")
        btn_store.connect("clicked", lambda _b: open_sadeem_store("updates") or launch_detached(["sadeem-store"]))
        act_box.append(btn_store)
        box.append(act_box)

        def _cleanup_dlg(*_a: Any) -> None:
            dlg_alive["open"] = False
            dlg_signals.cleanup()

        if hasattr(Adw, "Dialog"):
            dlg = Adw.Dialog()
            dlg.set_title(item["name"])
            dlg.set_content_width(470)
            dlg.set_content_height(520)
            tb = Adw.ToolbarView()
            tb.add_top_bar(Adw.HeaderBar())
            sc = Gtk.ScrolledWindow()
            sc.set_child(box)
            tb.set_content(sc)
            dlg.set_child(tb)
            dlg.connect("closed", _cleanup_dlg)
            dlg.present(self._parent_window)
        else:
            legacy = Adw.MessageDialog(transient_for=self._parent_window, modal=True, heading=item["name"])
            legacy.set_extra_child(box)
            legacy.add_response("close", t("btn_ok"))
            legacy.connect("response", _cleanup_dlg)
            legacy.connect("close-request", lambda *_a: (_cleanup_dlg(), False)[1])
            legacy.present()

    def _reload_autostart_list(self) -> None:
        submit_bg(lambda: GLib.idle_add(self._apply_autostart_entries, list_autostart_entries()))

    def _apply_autostart_entries(self, entries: list[dict[str, Any]]) -> bool:
        for w in self._autostart_rows:
            self._auto_grp.remove(w)
        self._autostart_rows.clear()

        if not entries:
            empty = _safe_action_row(t("apps_autostart_empty"))
            empty.set_sensitive(False)
            self._auto_grp.add(empty)
            self._autostart_rows.append(empty)
            return False

        for entry in entries:
            src_lbl = t("apps_autostart_user") if entry["source"] == "user" else t("apps_autostart_sys")
            sub = f"{src_lbl} • {entry['exec']}"
            sw = Adw.SwitchRow()
            sw.set_use_markup(False)
            sw.set_title(entry["name"])
            sw.set_subtitle(sub)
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
        return False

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
            row = _safe_action_row(name, desc)
            gicon = app_info.get_icon()
            img = Gtk.Image.new_from_gicon(gicon) if gicon is not None else Gtk.Image.new_from_icon_name("application-x-executable-symbolic")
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
        name_e = Gtk.Entry(placeholder_text=t("apps_autostart_dlg_name"))
        cmd_e = Gtk.Entry(placeholder_text=t("apps_autostart_dlg_cmd"))
        box.append(name_e)
        box.append(cmd_e)

        def _handle(resp: str) -> None:
            if resp != "add":
                return
            nm = name_e.get_text().strip()
            cm = cmd_e.get_text().strip()
            if nm and cm:
                add_autostart_app(nm, cm)
                self._reload_autostart_list()
                self._notify(t("apps_autostart_added"))

        dlg = Adw.MessageDialog(transient_for=self._parent_window, modal=True, heading=t("apps_autostart_dlg_title"))
        dlg.set_extra_child(box)
        dlg.add_response("cancel", t("btn_cancel"))
        dlg.add_response("add", t("btn_add"))
        dlg.connect("response", lambda _d, r: _handle(r))
        dlg.present()
