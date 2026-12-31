# -*- coding: utf-8 -*-
"""Users & Remote Access page (`system`) + About Sadeem & Atomic Recovery page (`about`)."""

from __future__ import annotations

import os
import shutil
from typing import Any, Callable, Optional

import gi

gi.require_version("Gtk", "4.0")
gi.require_version("GdkPixbuf", "2.0")
gi.require_version("Adw", "1")
from gi.repository import Adw, Gdk, GdkPixbuf, Gio, GLib, Gtk

from backends.system_backend import (
    collect_hardware_specs,
    find_shadowed_extensions,
    format_ostree_timestamp,
    get_sshd_enabled,
    list_ostree_deployments,
    pin_ostree_deployment,
    remove_shadowed_extensions,
    rollback_ostree_deployment,
    set_device_hostname,
    set_sshd_enabled,
    validate_hostname,
)
from backends.users_backend import (
    create_local_user,
    delete_local_user,
    get_rdp_enabled,
    list_face_avatars,
    list_local_users,
    set_rdp_enabled,
    set_user_account_type,
    set_user_automatic_login,
    set_user_icon_file,
    change_current_user_password_pam,
    set_user_password_stdin,
    set_user_real_name,
)
from i18n import t
from utils import (
    SignalRegistry,
    launch_detached,
    present_alert,
    safe_icon,
    submit_bg,
)


def _safe_row(title: str, subtitle: str = "") -> Adw.ActionRow:
    r = Adw.ActionRow()
    r.set_use_markup(False)
    r.set_title(title)
    if subtitle:
        r.set_subtitle(subtitle)
    return r


class SystemPage(Gtk.ScrolledWindow):
    """Users (AccountsService D-Bus) & Remote Access (SSH, RDP, Online Accounts)."""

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
        self._ssh_syncing = False
        self._rdp_syncing = False
        self._users: list[dict[str, Any]] = []
        self._selected_uid: Optional[int] = None
        self._user_rows: list[Gtk.Widget] = []
        self._detail_syncing = False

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

        # 1. Local Users List (org.freedesktop.Accounts)
        self._users_grp = Adw.PreferencesGroup(title=t("usr_grp_title"), description=t("usr_grp_desc"))
        btn_add_usr = Gtk.Button(label=t("usr_add_btn"))
        btn_add_usr.add_css_class("pill")
        btn_add_usr.connect("clicked", lambda _b: self._open_add_user_dialog())
        self._users_grp.set_header_suffix(btn_add_usr)
        root.append(self._users_grp)

        # 2. Selected User Management Group
        self._detail_grp = Adw.PreferencesGroup(title=t("usr_selected_grp"))
        self._detail_grp.set_visible(False)
        root.append(self._detail_grp)

        self._name_entry_row = Adw.EntryRow(title=t("usr_fullname_title"))
        self._name_entry_row.set_show_apply_button(True)
        self._name_entry_row.connect("apply", self._on_apply_realname)
        self._detail_grp.add(self._name_entry_row)

        self._avatar_row = _safe_row(t("usr_avatar_title"), t("usr_avatar_desc"))
        self._avatar_row.add_suffix(Gtk.Image.new_from_icon_name(safe_icon(["go-next-symbolic"])))
        self._avatar_row.set_activatable(True)
        self._avatar_row.connect("activated", lambda _r: self._open_avatar_picker())
        self._detail_grp.add(self._avatar_row)

        self._admin_sw = Adw.SwitchRow(title=t("usr_admin_title"), subtitle=t("usr_admin_desc"))
        self._admin_sw.connect("notify::active", self._on_admin_toggled)
        self._detail_grp.add(self._admin_sw)

        self._autologin_sw = Adw.SwitchRow(title=t("usr_autologin_title"), subtitle=t("usr_autologin_desc"))
        self._autologin_sw.connect("notify::active", self._on_autologin_toggled)
        self._detail_grp.add(self._autologin_sw)

        self._pw_row = _safe_row(t("usr_password_title"), t("usr_password_desc"))
        self._pw_row.add_suffix(Gtk.Image.new_from_icon_name(safe_icon(["go-next-symbolic"])))
        self._pw_row.set_activatable(True)
        self._pw_row.connect("activated", lambda _r: self._open_password_dialog())
        self._detail_grp.add(self._pw_row)

        self._del_user_row = Adw.ActionRow()
        self._del_user_row.set_activatable(False)
        self._btn_del_usr = Gtk.Button(label=t("usr_delete_btn"))
        self._btn_del_usr.add_css_class("pill")
        self._btn_del_usr.add_css_class("destructive-action")
        self._btn_del_usr.set_valign(Gtk.Align.CENTER)
        self._btn_del_usr.connect("clicked", lambda _b: self._on_delete_user_clicked())
        self._del_user_row.add_suffix(self._btn_del_usr)
        self._del_user_row.set_title(t("usr_delete_title"))
        self._detail_grp.add(self._del_user_row)

        # 3. Remote Access (SSH + RDP + Cloud Accounts)
        share_grp = Adw.PreferencesGroup(title=t("sys_sharing_grp"))
        root.append(share_grp)

        self._ssh_row = Adw.SwitchRow(title=t("sys_ssh_title"), subtitle=t("sys_ssh_desc"))
        self._ssh_row.set_sensitive(False)
        self._ssh_row.connect("notify::active", self._on_ssh_toggled)
        share_grp.add(self._ssh_row)

        self._rdp_row = Adw.SwitchRow(title=t("usr_rdp_title"), subtitle=t("usr_rdp_desc"))
        self._rdp_row.set_sensitive(False)
        self._rdp_row.connect("notify::active", self._on_rdp_toggled)
        share_grp.add(self._rdp_row)

        online_row = _safe_row(t("sys_online_title"), t("sys_online_desc"))
        btn_online = Gtk.Button(label=t("sys_online_open"))
        btn_online.add_css_class("pill")
        btn_online.set_valign(Gtk.Align.CENTER)
        btn_online.connect("clicked", lambda _b: launch_detached(["gnome-control-center", "online-accounts"]))
        online_row.add_suffix(btn_online)
        share_grp.add(online_row)

        self._refresh_async()

    def _notify(self, msg: str) -> None:
        if self._on_toast is not None:
            self._on_toast(msg)

    def _selected_user(self) -> Optional[dict[str, Any]]:
        for u in self._users:
            if u["uid"] == self._selected_uid:
                return u
        return self._users[0] if self._users else None

    def _refresh_async(self) -> None:
        def _worker() -> None:
            users = list_local_users()
            ssh_avail, ssh_active = get_sshd_enabled()
            rdp_avail, rdp_active = get_rdp_enabled()

            def _apply() -> bool:
                self._users = users
                if users and (self._selected_uid is None or not any(u["uid"] == self._selected_uid for u in users)):
                    self._selected_uid = users[0]["uid"]
                self._render_users_list()

                self._ssh_syncing = True
                self._rdp_syncing = True
                try:
                    self._ssh_row.set_active(bool(ssh_active))
                    self._ssh_row.set_sensitive(bool(ssh_avail))
                    self._rdp_row.set_active(bool(rdp_active))
                    self._rdp_row.set_sensitive(bool(rdp_avail))
                finally:
                    self._ssh_syncing = False
                    self._rdp_syncing = False
                return False

            GLib.idle_add(_apply)

        submit_bg(_worker)

    def _render_users_list(self) -> None:
        for w in self._user_rows:
            self._users_grp.remove(w)
        self._user_rows.clear()

        if not self._users:
            r = _safe_row(t("usr_empty"))
            r.set_sensitive(False)
            self._users_grp.add(r)
            self._user_rows.append(r)
            self._detail_grp.set_visible(False)
            return

        for u in self._users:
            role_lbl = t("usr_role_admin") if u["is_admin"] else t("usr_role_std")
            cur_tag = f" • {t('usr_current_badge')}" if u["is_current"] else ""
            row = _safe_row(u["real_name"], f"@{u['username']} • {role_lbl}{cur_tag}")
            img = None
            if u["icon_file"] and os.path.isfile(u["icon_file"]):
                try:
                    pb = GdkPixbuf.Pixbuf.new_from_file_at_scale(u["icon_file"], 36, 36, True)
                    ok, buf = pb.save_to_bufferv("png", [], [])
                    if ok and buf:
                        img = Gtk.Image.new_from_paintable(Gdk.Texture.new_from_bytes(GLib.Bytes.new(buf)))
                        img.set_pixel_size(36)
                except Exception:
                    img = None
            if img is None:
                img = Gtk.Image.new_from_icon_name(safe_icon(["avatar-default-symbolic"]))
                img.set_pixel_size(28)
            row.add_prefix(img)

            if u["uid"] == self._selected_uid:
                chk = Gtk.Image.new_from_icon_name(safe_icon(["object-select-symbolic", "emblem-ok-symbolic"]))
                row.add_suffix(chk)

            row.set_activatable(True)
            row.connect("activated", lambda _r, uid=u["uid"]: self._select_user(uid))
            self._users_grp.add(row)
            self._user_rows.append(row)

        self._sync_selected_user_panel()

    def _select_user(self, uid: int) -> None:
        self._selected_uid = uid
        self._render_users_list()

    def _sync_selected_user_panel(self) -> None:
        u = self._selected_user()
        if u is None:
            self._detail_grp.set_visible(False)
            return
        self._detail_grp.set_visible(True)
        self._detail_grp.set_description(f"@{u['username']}")
        self._detail_syncing = True
        try:
            self._name_entry_row.set_text(u["real_name"])
            self._admin_sw.set_active(bool(u["is_admin"]))
            self._admin_sw.set_sensitive(not bool(u["is_current"]))
            self._autologin_sw.set_active(bool(u["automatic_login"]))
            self._btn_del_usr.set_sensitive(not bool(u["is_current"]))
        finally:
            self._detail_syncing = False

    def _on_apply_realname(self, entry_row: Adw.EntryRow) -> None:
        u = self._selected_user()
        if not u:
            return
        new_name = entry_row.get_text().strip()
        if not new_name:
            return
        entry_row.set_sensitive(False)

        def _worker() -> None:
            ok, err = set_user_real_name(u["path"], new_name)

            def _done() -> bool:
                entry_row.set_sensitive(True)
                self._refresh_async()
                self._notify(t("usr_updated_toast") if ok else (err or t("usr_update_err")))
                return False

            GLib.idle_add(_done)

        submit_bg(_worker)

    def _on_admin_toggled(self, sw: Adw.SwitchRow, _p: Any) -> None:
        if self._detail_syncing:
            return
        u = self._selected_user()
        if not u or u["is_current"]:
            return
        want = bool(sw.get_active())
        sw.set_sensitive(False)

        def _worker() -> None:
            ok, err = set_user_account_type(u["path"], want)

            def _done() -> bool:
                sw.set_sensitive(True)
                if not ok:
                    self._detail_syncing = True
                    try:
                        sw.set_active(not want)
                    finally:
                        self._detail_syncing = False
                    self._notify(err or t("usr_update_err"))
                else:
                    self._notify(t("usr_updated_toast"))
                self._refresh_async()
                return False

            GLib.idle_add(_done)

        submit_bg(_worker)

    def _on_autologin_toggled(self, sw: Adw.SwitchRow, _p: Any) -> None:
        if self._detail_syncing:
            return
        u = self._selected_user()
        if not u:
            return
        want = bool(sw.get_active())
        sw.set_sensitive(False)

        def _worker() -> None:
            ok, err = set_user_automatic_login(u["path"], want)

            def _done() -> bool:
                sw.set_sensitive(True)
                if not ok:
                    self._detail_syncing = True
                    try:
                        sw.set_active(not want)
                    finally:
                        self._detail_syncing = False
                    self._notify(err or t("usr_update_err"))
                else:
                    self._notify(t("usr_updated_toast"))
                self._refresh_async()
                return False

            GLib.idle_add(_done)

        submit_bg(_worker)

    def _open_avatar_picker(self) -> None:
        u = self._selected_user()
        if not u:
            return
        dlg = Adw.Dialog() if hasattr(Adw, "Dialog") else None
        flow = Gtk.FlowBox()
        flow.set_selection_mode(Gtk.SelectionMode.NONE)
        flow.set_homogeneous(True)
        flow.set_min_children_per_line(4)
        flow.set_max_children_per_line(5)
        flow.set_row_spacing(8)
        flow.set_column_spacing(8)

        for fpath in list_face_avatars():
            btn = Gtk.Button()
            btn.add_css_class("flat")
            btn.add_css_class("sadeem-visual-card")
            try:
                pb = GdkPixbuf.Pixbuf.new_from_file_at_scale(fpath, 64, 64, True)
                ok, buf = pb.save_to_bufferv("png", [], [])
                if ok and buf:
                    pic = Gtk.Picture.new_for_paintable(Gdk.Texture.new_from_bytes(GLib.Bytes.new(buf)))
                    pic.set_size_request(56, 56)
                    btn.set_child(pic)
            except Exception:
                continue
            btn.connect(
                "clicked",
                lambda _b, p=fpath: (
                    submit_bg(
                        lambda: (
                            set_user_icon_file(u["path"], p),
                            GLib.idle_add(lambda: (self._refresh_async(), self._notify(t("usr_updated_toast")), False)[-1]),
                        )
                    ),
                    dlg.close() if dlg else None,
                ),
            )
            flow.insert(btn, -1)

        if dlg is not None:
            dlg.set_title(t("usr_avatar_title"))
            dlg.set_content_width(420)
            dlg.set_content_height(440)
            tb = Adw.ToolbarView()
            tb.add_top_bar(Adw.HeaderBar())
            sc = Gtk.ScrolledWindow()
            sc.set_child(flow)
            flow.set_margin_top(14)
            flow.set_margin_bottom(14)
            flow.set_margin_start(14)
            flow.set_margin_end(14)
            tb.set_content(sc)
            dlg.set_child(tb)
            dlg.present(self._parent_window)

    def _open_password_dialog(self) -> None:
        u = self._selected_user()
        if not u:
            return
        is_self = (u.get("username") == os.environ.get("USER")) or (int(u.get("uid", -1)) == os.getuid())
        grp = Adw.PreferencesGroup()
        pw_cur = Adw.PasswordEntryRow(title=t("usr_pw_current")) if is_self else None
        if pw_cur is not None:
            grp.add(pw_cur)
        pw1 = Adw.PasswordEntryRow(title=t("usr_pw_new"))
        pw2 = Adw.PasswordEntryRow(title=t("usr_pw_confirm"))
        grp.add(pw1)
        grp.add(pw2)

        def _handle(resp: str) -> None:
            if resp != "save":
                return
            p1, p2 = pw1.get_text(), pw2.get_text()
            if not p1 or p1 != p2:
                self._notify(t("usr_pw_mismatch"))
                return
            if is_self and pw_cur is not None:
                cur_p = pw_cur.get_text()
                if not cur_p:
                    self._notify(t("usr_pw_mismatch"))
                    return
                submit_bg(
                    lambda: (
                        lambda res: GLib.idle_add(
                            lambda: (self._notify(t("usr_updated_toast") if res[0] else (res[1] or t("usr_pw_err"))), False)[1]
                        )
                    )(change_current_user_password_pam(cur_p, p1))
                )
            else:
                submit_bg(
                    lambda: (
                        lambda res: GLib.idle_add(
                            lambda: (self._notify(t("usr_updated_toast") if res[0] else (res[1] or t("usr_pw_err"))), False)[1]
                        )
                    )(set_user_password_stdin(u["username"], p1))
                )

        if hasattr(Adw, "AlertDialog"):
            dlg = Adw.AlertDialog.new(t("usr_password_title"), f"@{u['username']}")
            dlg.set_extra_child(grp)
            dlg.add_response("cancel", t("btn_cancel"))
            dlg.add_response("save", t("btn_apply"))
            dlg.set_response_appearance("save", Adw.ResponseAppearance.SUGGESTED)
            dlg.connect("response", lambda _d, r: _handle(r))
            dlg.present(self._parent_window)

    def _open_add_user_dialog(self) -> None:
        grp = Adw.PreferencesGroup()
        real_e = Adw.EntryRow(title=t("usr_fullname_title"))
        user_e = Adw.EntryRow(title=t("usr_username_title"))
        type_r = Adw.ComboRow(
            title=t("usr_type_title"),
            model=Gtk.StringList.new([t("usr_role_std"), t("usr_role_admin")]),
        )
        pw_e = Adw.PasswordEntryRow(title=t("usr_pw_new"))
        for w in (real_e, user_e, type_r, pw_e):
            grp.add(w)

        def _handle(resp: str) -> None:
            if resp != "add":
                return
            uname = user_e.get_text().strip()
            rname = real_e.get_text().strip() or uname
            is_adm = int(type_r.get_selected()) == 1
            pw = pw_e.get_text()

            def _w() -> None:
                try:
                    ok, msg = create_local_user(uname, rname, is_adm, pw)
                except ValueError as exc:
                    ok, msg = False, str(exc)
                GLib.idle_add(
                    lambda: (
                        self._refresh_async(),
                        self._notify(t("usr_created_toast") if ok else (msg or t("usr_create_err"))),
                        False,
                    )[-1]
                )

            submit_bg(_w)

        if hasattr(Adw, "AlertDialog"):
            dlg = Adw.AlertDialog.new(t("usr_add_btn"), t("usr_add_desc"))
            dlg.set_extra_child(grp)
            dlg.add_response("cancel", t("btn_cancel"))
            dlg.add_response("add", t("btn_add"))
            dlg.set_response_appearance("add", Adw.ResponseAppearance.SUGGESTED)
            dlg.connect("response", lambda _d, r: _handle(r))
            dlg.present(self._parent_window)

    def _on_delete_user_clicked(self) -> None:
        u = self._selected_user()
        if not u or u["is_current"]:
            return

        def _do_del() -> None:
            def _w() -> None:
                try:
                    ok, msg = delete_local_user(u["uid"], remove_files=False)
                except ValueError as exc:
                    ok, msg = False, str(exc)
                GLib.idle_add(
                    lambda: (
                        self._refresh_async(),
                        self._notify(t("usr_deleted_toast") if ok else msg),
                        False,
                    )[-1]
                )

            submit_bg(_w)

        present_alert(
            self._parent_window,
            t("usr_delete_confirm_title"),
            t("usr_delete_confirm_body", username=u["username"]),
            confirm_id="delete",
            confirm_label=t("usr_delete_btn"),
            cancel_label=t("btn_cancel"),
            appearance=Adw.ResponseAppearance.DESTRUCTIVE,
            on_confirm=_do_del,
        )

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
                    self._ssh_syncing = True
                    try:
                        sw.set_active(not want)
                    finally:
                        self._ssh_syncing = False
                    self._notify(t("sys_ssh_err"))
                    self._refresh_async()
                return False

            GLib.idle_add(_done)

        submit_bg(_worker)

    def _on_rdp_toggled(self, sw: Adw.SwitchRow, _pspec: Any) -> None:
        if self._rdp_syncing:
            return
        want = bool(sw.get_active())
        sw.set_sensitive(False)

        def _worker() -> None:
            ok = set_rdp_enabled(want)

            def _done() -> bool:
                sw.set_sensitive(True)
                if ok:
                    self._notify(t("usr_rdp_updated"))
                else:
                    self._rdp_syncing = True
                    try:
                        sw.set_active(not want)
                    finally:
                        self._rdp_syncing = False
                    self._notify(t("usr_rdp_err"))
                    self._refresh_async()
                return False

            GLib.idle_add(_done)

        submit_bg(_worker)


class AboutPage(Gtk.ScrolledWindow):
    """About Sadeem OS & Atomic Recovery page (hostname, specs, rpm-ostree pin/rollback, shadowed ext cleaner)."""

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
        self._ostree_info: dict[str, Any] = {"booted": None, "staged": None, "rollback": None, "deployments": []}
        self._shadowed_uuids: list[str] = []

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

        # 1. Editable Device Identity
        id_grp = Adw.PreferencesGroup(title=t("about_device_grp"))
        root.append(id_grp)
        self._host_row = _safe_row(t("about_hostname_title"), "...")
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
            r = _safe_row(t(title_k), "...")
            r.set_subtitle_selectable(True)
            specs_grp.add(r)
            self._spec_rows[key] = r

        # 3. Atomic Recovery (rpm-ostree pin & rollback)
        rec_grp = Adw.PreferencesGroup(title=t("recovery_grp_title"), description=t("recovery_grp_desc"))
        root.append(rec_grp)

        self.rollback_current_row = _safe_row(t("rollback_current_title"), "...")
        self.btn_pin = Gtk.Button(label=t("recovery_pin_btn"))
        self.btn_pin.add_css_class("pill")
        self.btn_pin.set_valign(Gtk.Align.CENTER)
        self.btn_pin.set_sensitive(False)
        self.btn_pin.connect("clicked", self._on_pin_clicked)
        self.rollback_current_row.add_suffix(self.btn_pin)
        rec_grp.add(self.rollback_current_row)

        self.rollback_target_row = _safe_row(t("rollback_none_title"), t("rollback_none_desc"))
        self.btn_rollback = Gtk.Button(label=t("rollback_btn"))
        self.btn_rollback.add_css_class("pill")
        self.btn_rollback.add_css_class("destructive-action")
        self.btn_rollback.set_valign(Gtk.Align.CENTER)
        self.btn_rollback.set_sensitive(False)
        self.btn_rollback.connect("clicked", self._on_rollback_clicked)
        self.rollback_target_row.add_suffix(self.btn_rollback)
        rec_grp.add(self.rollback_target_row)

        # 4. Shadowed Extensions Cleaner (hidden unless conflicts exist)
        self._shadow_grp = Adw.PreferencesGroup(title=t("ext_shadow_group_title"), description=t("ext_shadow_group_desc"))
        self._shadow_grp.set_visible(False)
        self._shadow_row = _safe_row(t("ext_shadow_row_title", count=0))
        btn_clean_ext = Gtk.Button(label=t("ext_shadow_remove_btn"))
        btn_clean_ext.add_css_class("pill")
        btn_clean_ext.add_css_class("destructive-action")
        btn_clean_ext.set_valign(Gtk.Align.CENTER)
        btn_clean_ext.connect("clicked", self._on_remove_shadowed_clicked)
        self._shadow_row.add_suffix(btn_clean_ext)
        self._shadow_grp.add(self._shadow_row)
        root.append(self._shadow_grp)

        self._load_all_async()

    def _notify(self, msg: str) -> None:
        if self._on_toast is not None:
            self._on_toast(msg)

    def _load_all_async(self) -> None:
        def _worker() -> None:
            specs = collect_hardware_specs()
            ostree = list_ostree_deployments()
            shadowed = find_shadowed_extensions()

            def _apply() -> bool:
                self._specs = specs
                self._host_row.set_subtitle(specs.get("hostname", "-"))
                for key, row in self._spec_rows.items():
                    row.set_subtitle(specs.get(key, "-"))
                self._apply_ostree_ui(ostree)
                self._apply_shadowed_ui(shadowed)
                return False

            GLib.idle_add(_apply)

        submit_bg(_worker)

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
                    self.btn_pin.set_sensitive(True)
                    self._load_all_async()
                    if res.returncode == 0:
                        self._notify(t("recovery_pin_done"))
                    elif res.returncode in (126, 127):
                        self._notify(t("rollback_cancelled"))
                    else:
                        err = (res.stderr or res.stdout or "").strip()
                        self._notify(err or t("recovery_pin_err"))
                    return False

                GLib.idle_add(_done)

            submit_bg(_worker)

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
                    self._load_all_async()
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

            submit_bg(_worker)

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
            uuids = list(self._shadowed_uuids)

            def _worker() -> None:
                removed, errs = remove_shadowed_extensions(uuids)

                def _done() -> bool:
                    self._load_all_async()
                    err_lines = "\n".join(f"• {u}: {e}" for u, e in errs)
                    if removed and not errs:
                        present_alert(
                            self._parent_window,
                            t("ext_shadow_relogin_title"),
                            t("ext_shadow_relogin_body"),
                            cancel_label=t("btn_ok"),
                        )
                    elif removed and errs:
                        self._notify(t("ext_shadow_err", count=len(errs)))
                        present_alert(
                            self._parent_window,
                            t("ext_shadow_relogin_title"),
                            f"{t('ext_shadow_relogin_body')}\n\n{err_lines}",
                            cancel_label=t("btn_ok"),
                        )
                    elif errs:
                        self._notify(t("ext_shadow_err", count=len(errs)))
                        present_alert(
                            self._parent_window,
                            t("ext_shadow_err_title"),
                            err_lines,
                            cancel_label=t("btn_ok"),
                        )
                    return False

                GLib.idle_add(_done)

            submit_bg(_worker)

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

    def _on_rename_clicked(self, _btn: Gtk.Button) -> None:
        entry = Gtk.Entry()
        entry.set_text(self._specs.get("hostname", ""))

        def _handle(resp: str) -> None:
            if resp != "save":
                return
            new_name = entry.get_text().strip()
            try:
                validate_hostname(new_name)
            except ValueError as exc:
                self._notify(str(exc))
                return

            def _worker() -> None:
                try:
                    ok, res_msg = set_device_hostname(new_name)
                except ValueError as exc:
                    ok, res_msg = False, str(exc)

                def _done() -> bool:
                    if ok:
                        self._specs["hostname"] = res_msg
                        self._host_row.set_subtitle(res_msg)
                        self._notify(t("about_rename_ok"))
                    else:
                        self._notify(res_msg or t("about_rename_err"))
                    return False

                GLib.idle_add(_done)

            submit_bg(_worker)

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
