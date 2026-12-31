# -*- coding: utf-8 -*-
"""Language, Calendar/Time, and Keyboard & Shortcuts unified page."""

from __future__ import annotations

from typing import Any, Callable, Optional

import gi

gi.require_version("Gtk", "4.0")
gi.require_version("Adw", "1")
from gi.repository import Adw, GLib, Gtk

from backends.input_backend import (
    COMMON_INPUT_LAYOUTS,
    KEYBINDING_SHORTCUTS,
    add_custom_keybinding,
    get_compose_key,
    get_input_sources,
    list_custom_keybindings,
    remove_custom_keybinding,
    set_compose_key,
    set_input_sources,
)
from backends.locale_backend import (
    SADEEM_CORE_LOCALES,
    get_current_user_language,
    get_region_locale,
    get_timedate_status,
    list_available_locales,
    list_timezones,
    request_session_logout,
    set_current_user_language,
    set_ntp_enabled,
    set_region_locale,
    set_system_timezone,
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

COMPOSE_OPTIONS = ("none", "ralt", "lwin", "rctrl", "caps")


class LanguagePage(Gtk.Box):
    """Language & Calendar + Keyboard & Shortcuts hub with calm segmented tab bar."""

    def __init__(
        self,
        *,
        signals: SignalRegistry,
        parent_window: Optional[Gtk.Window] = None,
        on_toast: Optional[Callable[[str], None]] = None,
    ) -> None:
        super().__init__(orientation=Gtk.Orientation.VERTICAL, spacing=0)
        self.set_vexpand(True)
        self._signals = signals
        self._parent_window = parent_window
        self._on_toast = on_toast
        self._syncing = False
        self._src_rows: list[Gtk.Widget] = []
        self._custom_sc_rows: list[Gtk.Widget] = []

        self._stack = Adw.ViewStack()
        self._stack.set_vexpand(True)
        self._stack.add_named(self._build_locale_calendar_tab(), "locale")
        self._stack.add_named(self._build_keyboard_tab(), "keyboard")

        switcher = Adw.ToggleGroup()
        switcher.add_css_class("sadeem-segmented-bar")
        switcher.set_halign(Gtk.Align.CENTER)
        switcher.set_margin_top(12)
        switcher.set_margin_bottom(4)
        switcher.add(Adw.Toggle(name="locale", label=t("lang_tab_locale"), icon_name=safe_icon(["preferences-desktop-locale-symbolic", "globe-symbolic"])))
        switcher.add(Adw.Toggle(name="keyboard", label=t("dev_tab_keyboard"), icon_name=safe_icon(["input-keyboard-symbolic"])))
        switcher.set_active_name("locale")
        switcher.connect("notify::active-name", lambda g, _p: g.get_active_name() and self._stack.set_visible_child_name(g.get_active_name()))
        self.append(switcher)
        self.append(self._stack)

        self._load_locale_and_time_async()

    def _notify(self, msg: str) -> None:
        if self._on_toast:
            self._on_toast(msg)

    def _wrap_scroll(self, inner: Gtk.Widget) -> Gtk.ScrolledWindow:
        sc = Gtk.ScrolledWindow()
        sc.set_vexpand(True)
        sc.set_overlay_scrolling(False)
        clamp = Adw.Clamp()
        clamp.set_maximum_size(720)
        clamp.set_tightening_threshold(520)
        clamp.set_child(inner)
        sc.set_child(clamp)
        return sc

    # ------------------------------------------------------------------
    # Tab 1: Language, Region Format & Date/Time
    # ------------------------------------------------------------------
    def _build_locale_calendar_tab(self) -> Gtk.ScrolledWindow:
        root = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=20)
        root.set_valign(Gtk.Align.START)
        root.set_margin_top(18)
        root.set_margin_bottom(24)
        root.set_margin_start(18)
        root.set_margin_end(18)

        loc_grp = Adw.PreferencesGroup(title=t("sys_locale_grp"))
        root.append(loc_grp)

        self._lang_row = Adw.ActionRow(title=t("lang_ui_title"), subtitle="...")
        self._lang_row.add_suffix(Gtk.Image.new_from_icon_name(safe_icon(["go-next-symbolic"])))
        self._lang_row.set_activatable(True)
        self._lang_row.connect("activated", lambda _r: self._open_searchable_locale_picker("lang"))
        loc_grp.add(self._lang_row)

        self._reg_row = Adw.ActionRow(title=t("lang_region_title"), subtitle="...")
        self._reg_row.add_suffix(Gtk.Image.new_from_icon_name(safe_icon(["go-next-symbolic"])))
        self._reg_row.set_activatable(True)
        self._reg_row.connect("activated", lambda _r: self._open_searchable_locale_picker("region"))
        loc_grp.add(self._reg_row)

        # Date & Time
        dt_grp = Adw.PreferencesGroup(title=t("sys_datetime_grp"))
        root.append(dt_grp)

        self._ntp_sw = Adw.SwitchRow(title=t("lang_ntp_title"), subtitle=t("lang_ntp_desc"))
        self._ntp_sw.connect("notify::active", self._on_ntp_toggled)
        dt_grp.add(self._ntp_sw)

        dt_gs = open_gsettings("org.gnome.desktop.datetime")
        auto_tz_sw = Adw.SwitchRow(title=t("lang_auto_tz_title"), subtitle=t("lang_auto_tz_desc"))
        if dt_gs is not None and gsettings_has_key(dt_gs, "automatic-timezone"):
            bind_switch_row(dt_gs, "automatic-timezone", auto_tz_sw, signals=self._signals)
        else:
            auto_tz_sw.set_sensitive(False)
        dt_grp.add(auto_tz_sw)

        self._tz_row = Adw.ActionRow(title=t("sys_tz_title"), subtitle="...")
        self._tz_row.add_suffix(Gtk.Image.new_from_icon_name(safe_icon(["go-next-symbolic"])))
        self._tz_row.set_activatable(True)
        self._tz_row.connect("activated", lambda _r: self._open_timezone_picker())
        dt_grp.add(self._tz_row)

        iface_gs = open_gsettings("org.gnome.desktop.interface")
        fmt_row = Adw.ComboRow(
            title=t("sys_clock_24h_title"),
            model=Gtk.StringList.new([t("clock_24h"), t("clock_12h")]),
        )
        if iface_gs is not None and gsettings_has_key(iface_gs, "clock-format"):
            bind_string_combo_row(iface_gs, "clock-format", fmt_row, ("24h", "12h"), signals=self._signals)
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
                bind_switch_row(iface_gs, key, sw, signals=self._signals)
            else:
                sw.set_sensitive(False)
            dt_grp.add(sw)

        return self._wrap_scroll(root)

    def _load_locale_and_time_async(self) -> None:
        def _worker() -> None:
            lang = get_current_user_language()
            reg = get_region_locale() or lang
            td = get_timedate_status()

            def _apply() -> bool:
                self._syncing = True
                try:
                    label_map = dict(SADEEM_CORE_LOCALES)
                    self._lang_row.set_subtitle(label_map.get(lang, lang))
                    self._reg_row.set_subtitle(label_map.get(reg, reg))
                    tz_val = td["timezone"]
                    self._tz_row.set_subtitle(t("tz_utc") if tz_val == "UTC" else tz_val)
                    self._ntp_sw.set_active(bool(td["ntp"]))
                    self._ntp_sw.set_sensitive(bool(td["can_ntp"]))
                finally:
                    self._syncing = False
                return False

            GLib.idle_add(_apply)

        submit_bg(_worker)

    def _on_ntp_toggled(self, sw: Adw.SwitchRow, _p: Any) -> None:
        if self._syncing:
            return
        want = bool(sw.get_active())
        sw.set_sensitive(False)

        def _worker() -> None:
            ok = set_ntp_enabled(want)

            def _done() -> bool:
                sw.set_sensitive(True)
                if ok:
                    self._notify(t("lang_ntp_updated"))
                else:
                    self._syncing = True
                    try:
                        sw.set_active(not want)
                    finally:
                        self._syncing = False
                    self._notify(t("lang_ntp_err"))
                return False

            GLib.idle_add(_done)

        submit_bg(_worker)

    def _open_searchable_locale_picker(self, target: str) -> None:
        dlg = Adw.Dialog() if hasattr(Adw, "Dialog") else None
        title = t("lang_ui_title") if target == "lang" else t("lang_region_title")
        box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=10)
        box.set_margin_top(12)
        box.set_margin_bottom(14)
        box.set_margin_start(14)
        box.set_margin_end(14)

        search_e = Gtk.SearchEntry()
        search_e.set_placeholder_text(t("lang_search_hint"))
        box.append(search_e)

        scroll = Gtk.ScrolledWindow()
        scroll.set_vexpand(True)
        listbox = Gtk.ListBox()
        listbox.add_css_class("boxed-list")
        listbox.set_selection_mode(Gtk.SelectionMode.NONE)
        scroll.set_child(listbox)
        box.append(scroll)

        row_entries: list[tuple[Adw.ActionRow, str]] = []

        def _populate(locales: list[tuple[str, str]]) -> bool:
            for code, lbl in locales:
                r = Adw.ActionRow()
                r.set_use_markup(False)
                r.set_title(lbl)
                r.set_subtitle(code)
                r.set_activatable(True)

                def _pick(_r: Any, c: str = code, l: str = lbl) -> None:
                    if target == "lang":
                        def _worker_lang() -> None:
                            ok, err = set_current_user_language(c)

                            def _done_lang() -> bool:
                                if ok:
                                    self._lang_row.set_subtitle(l)
                                    self._show_relogin_prompt()
                                else:
                                    self._notify(err or t("lang_save_err"))
                                return False

                            GLib.idle_add(_done_lang)

                        submit_bg(_worker_lang)
                    else:
                        def _worker_reg() -> None:
                            ok = set_region_locale(c)

                            def _done_reg() -> bool:
                                if ok:
                                    self._reg_row.set_subtitle(l)
                                    self._show_relogin_prompt()
                                else:
                                    self._notify(t("lang_save_err"))
                                return False

                            GLib.idle_add(_done_reg)

                        submit_bg(_worker_reg)
                    if dlg:
                        dlg.close()

                r.connect("activated", _pick)
                listbox.append(r)
                row_entries.append((r, f"{lbl} {code}".lower()))
            return False

        submit_bg(lambda: GLib.idle_add(_populate, list_available_locales()))

        def _filt(e: Gtk.SearchEntry, *_a: Any) -> None:
            q = (e.get_text() or "").strip().lower()
            for r, hay in row_entries:
                r.set_visible((not q) or (q in hay))

        search_e.connect("notify::text", _filt)

        if dlg is not None:
            dlg.set_title(title)
            dlg.set_content_width(460)
            dlg.set_content_height(540)
            tb = Adw.ToolbarView()
            tb.add_top_bar(Adw.HeaderBar())
            tb.set_content(box)
            dlg.set_child(tb)
            dlg.present(self._parent_window)
        else:
            legacy = Adw.MessageDialog(transient_for=self._parent_window, modal=True, heading=title)
            legacy.set_extra_child(box)
            legacy.add_response("close", t("btn_ok"))
            legacy.present()

    def _show_relogin_prompt(self) -> None:
        """Present a clear Libadwaita dialog prompting to log out now or stay in current session."""
        heading = t("lang_relogin_dialog_title")
        body = t("lang_relogin_dialog_body")
        cancel_lbl = t("lang_relogin_later_btn")
        logout_lbl = t("lang_relogin_logout_btn")

        def _on_resp(_d: Any, resp: str) -> None:
            if resp == "logout":
                submit_bg(request_session_logout)

        if hasattr(Adw, "AlertDialog"):
            adlg = Adw.AlertDialog.new(heading, body)
            adlg.add_response("cancel", cancel_lbl)
            adlg.add_response("logout", logout_lbl)
            adlg.set_response_appearance("logout", Adw.ResponseAppearance.SUGGESTED)
            adlg.set_default_response("logout")
            adlg.set_close_response("cancel")
            adlg.connect("response", _on_resp)
            adlg.present(self._parent_window)
        else:
            mdlg = Adw.MessageDialog(transient_for=self._parent_window, modal=True, heading=heading, body=body)
            mdlg.add_response("cancel", cancel_lbl)
            mdlg.add_response("logout", logout_lbl)
            mdlg.set_response_appearance("logout", Adw.ResponseAppearance.SUGGESTED)
            mdlg.set_default_response("logout")
            mdlg.set_close_response("cancel")
            mdlg.connect("response", _on_resp)
            mdlg.present()

    def _open_timezone_picker(self) -> None:
        dlg = Adw.Dialog() if hasattr(Adw, "Dialog") else None
        box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=10)
        box.set_margin_top(12)
        box.set_margin_bottom(14)
        box.set_margin_start(14)
        box.set_margin_end(14)

        search_e = Gtk.SearchEntry()
        search_e.set_placeholder_text(t("lang_tz_search_hint"))
        box.append(search_e)

        scroll = Gtk.ScrolledWindow()
        scroll.set_vexpand(True)
        listbox = Gtk.ListBox()
        listbox.add_css_class("boxed-list")
        listbox.set_selection_mode(Gtk.SelectionMode.NONE)
        scroll.set_child(listbox)
        box.append(scroll)

        tz_rows: list[tuple[Adw.ActionRow, str]] = []

        def _populate(zones: list[str]) -> bool:
            for z in zones:
                r = Adw.ActionRow()
                r.set_use_markup(False)
                r.set_title(z)
                r.set_activatable(True)

                def _pick(_r: Any, tz_name: str = z) -> None:
                    def _worker_tz() -> None:
                        ok = set_system_timezone(tz_name)

                        def _done_tz() -> bool:
                            if ok:
                                self._tz_row.set_subtitle(tz_name)
                                self._notify(t("lang_tz_updated"))
                            else:
                                self._notify(t("lang_tz_err"))
                            return False

                        GLib.idle_add(_done_tz)

                    submit_bg(_worker_tz)
                    if dlg:
                        dlg.close()

                r.connect("activated", _pick)
                listbox.append(r)
                tz_rows.append((r, z.lower()))
            return False

        submit_bg(lambda: GLib.idle_add(_populate, list_timezones()))

        def _filt(e: Gtk.SearchEntry, *_a: Any) -> None:
            q = (e.get_text() or "").strip().lower()
            for r, hay in tz_rows:
                r.set_visible((not q) or (q in hay))

        search_e.connect("notify::text", _filt)

        if dlg is not None:
            dlg.set_title(t("sys_tz_title"))
            dlg.set_content_width(440)
            dlg.set_content_height(540)
            tb = Adw.ToolbarView()
            tb.add_top_bar(Adw.HeaderBar())
            tb.set_content(box)
            dlg.set_child(tb)
            dlg.present(self._parent_window)
        else:
            legacy = Adw.MessageDialog(transient_for=self._parent_window, modal=True, heading=t("sys_tz_title"))
            legacy.set_extra_child(box)
            legacy.add_response("close", t("btn_ok"))
            legacy.present()

    # ------------------------------------------------------------------
    # Tab 2: Keyboard & Shortcuts (moved cleanly from devices_page.py)
    # ------------------------------------------------------------------
    def _build_keyboard_tab(self) -> Gtk.ScrolledWindow:
        root = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=20)
        root.set_valign(Gtk.Align.START)
        root.set_margin_top(18)
        root.set_margin_bottom(24)
        root.set_margin_start(18)
        root.set_margin_end(18)

        # 1. Input Sources
        self._src_grp = Adw.PreferencesGroup(title=t("dev_input_src_grp"))
        add_src_btn = Gtk.Button(label=t("dev_input_src_add"))
        add_src_btn.add_css_class("pill")
        add_src_btn.connect("clicked", lambda _b: self._open_add_input_source_dialog())
        self._src_grp.set_header_suffix(add_src_btn)
        root.append(self._src_grp)
        self._reload_input_sources()

        # Compose Key
        comp_grp = Adw.PreferencesGroup()
        root.append(comp_grp)
        comp_row = Adw.ComboRow(
            title=t("dev_compose_key"),
            model=Gtk.StringList.new([
                t("dev_compose_none"),
                t("dev_compose_ralt"),
                t("dev_compose_lwin"),
                t("dev_compose_rctrl"),
                t("dev_compose_caps"),
            ]),
        )
        cur_c = get_compose_key()
        comp_row.set_selected(COMPOSE_OPTIONS.index(cur_c) if cur_c in COMPOSE_OPTIONS else 0)
        comp_row.connect(
            "notify::selected",
            lambda r, _p: set_compose_key(COMPOSE_OPTIONS[int(r.get_selected())]),
        )
        comp_grp.add(comp_row)

        # 2. Shortcuts Viewer + Custom Shortcut Creator
        sc_grp = Adw.PreferencesGroup(title=t("dev_shortcuts_grp"))
        add_sc_btn = Gtk.Button(label=t("dev_shortcut_custom_add"))
        add_sc_btn.add_css_class("pill")
        add_sc_btn.connect("clicked", lambda _b: self._open_add_shortcut_dialog())
        sc_grp.set_header_suffix(add_sc_btn)
        root.append(sc_grp)

        for schema_id, key, title_key in KEYBINDING_SHORTCUTS:
            gs = open_gsettings(schema_id)
            accel = "-"
            if gs is not None and gsettings_has_key(gs, key):
                vals = gs.get_strv(key) or []
                accel = ", ".join(vals) if vals else "-"
            r = Adw.ActionRow()
            r.set_use_markup(False)
            r.set_title(t(title_key))
            r.set_subtitle(accel)
            sc_grp.add(r)

        self._custom_sc_grp = Adw.PreferencesGroup()
        root.append(self._custom_sc_grp)
        self._reload_custom_shortcuts()

        return self._wrap_scroll(root)

    def _reload_input_sources(self) -> None:
        for w in self._src_rows:
            self._src_grp.remove(w)
        self._src_rows.clear()
        srcs = get_input_sources()
        name_map = dict(COMMON_INPUT_LAYOUTS)
        for idx, (stype, code) in enumerate(srcs):
            r = Adw.ActionRow(title=name_map.get(code, code.upper()), subtitle=f"{stype}:{code}")
            if len(srcs) > 1:
                b_del = Gtk.Button(icon_name=safe_icon(["user-trash-symbolic", "edit-delete-symbolic"]))
                b_del.add_css_class("flat")
                b_del.set_valign(Gtk.Align.CENTER)
                b_del.connect("clicked", lambda _b, i=idx: self._remove_input_source(i))
                r.add_suffix(b_del)
            self._src_grp.add(r)
            self._src_rows.append(r)

    def _remove_input_source(self, idx: int) -> None:
        srcs = get_input_sources()
        if len(srcs) > 1 and 0 <= idx < len(srcs):
            srcs.pop(idx)
            set_input_sources(srcs)
            self._reload_input_sources()

    def _open_add_input_source_dialog(self) -> None:
        combo = Gtk.DropDown.new_from_strings([lbl for _c, lbl in COMMON_INPUT_LAYOUTS])

        def _handle(resp: str) -> None:
            if resp != "add":
                return
            code = COMMON_INPUT_LAYOUTS[int(combo.get_selected())][0]
            srcs = get_input_sources()
            if ("xkb", code) not in srcs:
                srcs.append(("xkb", code))
                set_input_sources(srcs)
                self._reload_input_sources()

        if hasattr(Adw, "AlertDialog"):
            dlg = Adw.AlertDialog.new(t("dev_input_src_add"), t("dev_input_src_hint"))
            dlg.set_extra_child(combo)
            dlg.add_response("cancel", t("btn_cancel"))
            dlg.add_response("add", t("btn_add"))
            dlg.set_response_appearance("add", Adw.ResponseAppearance.SUGGESTED)
            dlg.connect("response", lambda _d, r: _handle(r))
            dlg.present(self._parent_window)

    def _reload_custom_shortcuts(self) -> None:
        for w in self._custom_sc_rows:
            self._custom_sc_grp.remove(w)
        self._custom_sc_rows.clear()
        for sc in list_custom_keybindings():
            r = Adw.ActionRow()
            r.set_use_markup(False)
            r.set_title(sc["name"] or sc["command"])
            r.set_subtitle(f"{sc['binding']} • {sc['command']}")
            b_del = Gtk.Button(icon_name=safe_icon(["user-trash-symbolic", "edit-delete-symbolic"]))
            b_del.add_css_class("flat")
            b_del.set_valign(Gtk.Align.CENTER)
            b_del.connect("clicked", lambda _b, p=sc["path"]: (remove_custom_keybinding(p), self._reload_custom_shortcuts()))
            r.add_suffix(b_del)
            self._custom_sc_grp.add(r)
            self._custom_sc_rows.append(r)

    def _open_add_shortcut_dialog(self) -> None:
        bx = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=8)
        n_e = Gtk.Entry(placeholder_text=t("dev_shortcut_name"))
        c_e = Gtk.Entry(placeholder_text=t("dev_shortcut_cmd"))
        a_e = Gtk.Entry(placeholder_text=t("dev_shortcut_accel"))
        bx.append(n_e)
        bx.append(c_e)
        bx.append(a_e)

        def _handle(resp: str) -> None:
            if resp != "add":
                return
            if n_e.get_text().strip() and c_e.get_text().strip() and a_e.get_text().strip():
                add_custom_keybinding(n_e.get_text(), c_e.get_text(), a_e.get_text())
                self._reload_custom_shortcuts()

        if hasattr(Adw, "AlertDialog"):
            dlg = Adw.AlertDialog.new(t("dev_shortcut_custom_add"), "")
            dlg.set_extra_child(bx)
            dlg.add_response("cancel", t("btn_cancel"))
            dlg.add_response("add", t("btn_add"))
            dlg.set_response_appearance("add", Adw.ResponseAppearance.SUGGESTED)
            dlg.connect("response", lambda _d, r: _handle(r))
            dlg.present(self._parent_window)
