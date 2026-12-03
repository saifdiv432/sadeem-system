# -*- coding: utf-8 -*-
"""Devices & Peripherals page: Mouse & Touchpad (with illustrations & test dialog), Keyboard & Shortcuts, Printers."""

from __future__ import annotations

import threading
from typing import Any, Callable, Optional

import gi

gi.require_version("Gtk", "4.0")
gi.require_version("Adw", "1")
from gi.repository import Adw, GLib, Gtk

from backends.input_backend import (
    COMMON_INPUT_LAYOUTS,
    KEYBINDING_SHORTCUTS,
    add_custom_keybinding,
    delete_printer,
    get_compose_key,
    get_input_sources,
    list_cups_printers,
    list_custom_keybindings,
    remove_custom_keybinding,
    set_compose_key,
    set_default_printer,
    set_input_sources,
)
from i18n import is_rtl, t
from illustrations import build_illustration_widget, build_visual_option_button
from utils import (
    SignalRegistry,
    bind_string_combo_row,
    bind_switch_row,
    build_page_header,
    gsettings_has_key,
    launch_detached,
    open_gsettings,
    safe_icon,
)

COMPOSE_OPTIONS = ("none", "ralt", "lwin", "rctrl", "caps")


class DevicesPage(Gtk.Box):
    """Unified Devices & Peripherals hub (Mouse & Touchpad, Keyboard & Shortcuts, Printers)."""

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
        self._src_rows: list[Gtk.Widget] = []
        self._custom_sc_rows: list[Gtk.Widget] = []
        self._printer_rows: list[Gtk.Widget] = []

        self._stack = Adw.ViewStack()
        self._stack.set_vexpand(True)

        p_mouse = self._stack.add_titled(self._build_mouse_touchpad_tab(), "mouse", t("dev_tab_mouse"))
        p_mouse.set_icon_name(safe_icon(["input-mouse-symbolic"]))
        p_kbd = self._stack.add_titled(self._build_keyboard_tab(), "keyboard", t("dev_tab_keyboard"))
        p_kbd.set_icon_name(safe_icon(["input-keyboard-symbolic"]))
        p_prt = self._stack.add_titled(self._build_printers_tab(), "printers", t("dev_tab_printers"))
        p_prt.set_icon_name(safe_icon(["printer-symbolic"]))

        switcher = Adw.ViewSwitcher()
        switcher.set_stack(self._stack)
        switcher.set_policy(Adw.ViewSwitcherPolicy.WIDE)
        switcher.set_halign(Gtk.Align.CENTER)
        switcher.set_margin_top(10)
        switcher.set_margin_bottom(4)
        self.append(switcher)
        self.append(self._stack)

    def _notify(self, msg: str) -> None:
        if self._on_toast:
            self._on_toast(msg)

    def _wrap_scroll(self, inner: Gtk.Widget) -> Gtk.ScrolledWindow:
        sc = Gtk.ScrolledWindow()
        sc.set_vexpand(True)
        sc.set_overlay_scrolling(False)
        clamp = Adw.Clamp()
        clamp.set_maximum_size(820)
        clamp.set_tightening_threshold(560)
        clamp.set_child(inner)
        sc.set_child(clamp)
        return sc

    # ------------------------------------------------------------------
    # Tab 1: Mouse & Touchpad
    # ------------------------------------------------------------------
    def _build_mouse_touchpad_tab(self) -> Gtk.ScrolledWindow:
        root = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=18)
        root.set_valign(Gtk.Align.START)
        root.set_margin_top(16)
        root.set_margin_bottom(28)
        root.set_margin_start(20)
        root.set_margin_end(20)

        root.append(
            build_page_header(
                ["input-mouse-symbolic", "input-touchpad-symbolic"],
                t("dev_tab_mouse"),
                t("nav_devices_desc"),
            )
        )

        mouse_gs = open_gsettings("org.gnome.desktop.peripherals.mouse")
        tp_gs = open_gsettings("org.gnome.desktop.peripherals.touchpad")

        # Mouse Group + "Test Your Settings" button
        m_grp = Adw.PreferencesGroup(title=t("dev_mouse_grp"))
        test_btn = Gtk.Button(label=t("dev_test_btn"))
        test_btn.add_css_class("pill")
        test_btn.add_css_class("suggested-action")
        test_btn.connect("clicked", lambda _b: self._open_test_settings_dialog())
        m_grp.set_header_suffix(test_btn)
        root.append(m_grp)

        prim_row = Adw.ComboRow(
            title=t("dev_primary_btn"),
            model=Gtk.StringList.new([t("dev_primary_left"), t("dev_primary_right")]),
        )
        if mouse_gs is not None and gsettings_has_key(mouse_gs, "left-handed"):
            guard_p = {"busy": False}

            def _sync_p(*_a: Any) -> None:
                if guard_p["busy"]:
                    return
                guard_p["busy"] = True
                try:
                    prim_row.set_selected(1 if mouse_gs.get_boolean("left-handed") else 0)
                finally:
                    guard_p["busy"] = False

            def _on_p(*_a: Any) -> None:
                if guard_p["busy"]:
                    return
                guard_p["busy"] = True
                try:
                    mouse_gs.set_boolean("left-handed", int(prim_row.get_selected()) == 1)
                finally:
                    guard_p["busy"] = False

            _sync_p()
            prim_row.connect("notify::selected", _on_p)
            self._signals.connect(mouse_gs, "changed::left-handed", _sync_p)
        else:
            prim_row.set_sensitive(False)
        m_grp.add(prim_row)

        spd_row = Adw.ActionRow(title=t("dev_pointer_speed"))
        spd_row.set_activatable(False)
        spd_scale = Gtk.Scale(
            orientation=Gtk.Orientation.HORIZONTAL,
            adjustment=Gtk.Adjustment(value=0.0, lower=-1.0, upper=1.0, step_increment=0.1, page_increment=0.2),
            draw_value=False,
        )
        spd_scale.set_size_request(190, -1)
        spd_scale.set_valign(Gtk.Align.CENTER)
        spd_row.add_suffix(spd_scale)
        if mouse_gs is not None and gsettings_has_key(mouse_gs, "speed"):
            spd_scale.set_value(float(mouse_gs.get_double("speed")))
            spd_scale.connect(
                "value-changed",
                lambda sc: self._signals.schedule_debounce(
                    "mouse-spd", 50, lambda v=round(float(sc.get_value()), 2): mouse_gs.set_double("speed", v)
                ),
            )
        else:
            spd_row.set_sensitive(False)
        m_grp.add(spd_row)

        accel_row = Adw.ComboRow(
            title=t("dev_mouse_accel"),
            model=Gtk.StringList.new([t("dev_accel_default"), t("dev_accel_flat")]),
        )
        if mouse_gs is not None:
            bind_string_combo_row(mouse_gs, "accel-profile", accel_row, ("default", "flat"), signals=self._signals)
        else:
            accel_row.set_sensitive(False)
        m_grp.add(accel_row)

        # Scroll Direction Illustrated Cards (shared natural-scroll on mouse & touchpad)
        sdir_grp = Adw.PreferencesGroup(title=t("dev_scroll_dir_grp"))
        root.append(sdir_grp)
        sdir_row = Adw.ActionRow()
        sdir_row.set_activatable(False)
        sdir_box = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=12, homogeneous=True)
        sdir_box.set_margin_top(6)
        sdir_box.set_margin_bottom(6)

        def _set_natural(nat: bool) -> None:
            if tp_gs is not None and gsettings_has_key(tp_gs, "natural-scroll"):
                tp_gs.set_boolean("natural-scroll", nat)
            if mouse_gs is not None and gsettings_has_key(mouse_gs, "natural-scroll"):
                mouse_gs.set_boolean("natural-scroll", nat)
            _sync_natural()

        btn_nat, _ = build_visual_option_button("scroll_natural", t("dev_scroll_natural"), lambda: _set_natural(True))
        btn_trad, _ = build_visual_option_button("scroll_traditional", t("dev_scroll_traditional"), lambda: _set_natural(False))
        sdir_box.append(btn_nat)
        sdir_box.append(btn_trad)
        sdir_row.set_child(sdir_box)
        sdir_grp.add(sdir_row)

        def _sync_natural(*_a: Any) -> None:
            nat = True
            if tp_gs is not None and gsettings_has_key(tp_gs, "natural-scroll"):
                nat = bool(tp_gs.get_boolean("natural-scroll"))
            elif mouse_gs is not None and gsettings_has_key(mouse_gs, "natural-scroll"):
                nat = bool(mouse_gs.get_boolean("natural-scroll"))
            if nat:
                btn_nat.add_css_class("selected")
                btn_trad.remove_css_class("selected")
            else:
                btn_trad.add_css_class("selected")
                btn_nat.remove_css_class("selected")

        _sync_natural()
        if tp_gs is not None:
            self._signals.connect(tp_gs, "changed::natural-scroll", _sync_natural)

        # Touchpad Group
        tp_grp = Adw.PreferencesGroup(title=t("dev_touchpad_grp"))
        root.append(tp_grp)

        tp_enable = Adw.SwitchRow(title=t("dev_tp_enable"))
        if tp_gs is not None and gsettings_has_key(tp_gs, "send-events"):
            tp_enable.set_active(tp_gs.get_string("send-events") == "enabled")
            tp_enable.connect(
                "notify::active",
                lambda r, _p: tp_gs.set_string("send-events", "enabled" if r.get_active() else "disabled"),
            )
        else:
            tp_enable.set_sensitive(False)
        tp_grp.add(tp_enable)

        dwt_row = Adw.SwitchRow(title=t("dev_tp_dwt"), subtitle=t("dev_tp_dwt_desc"))
        tap_row = Adw.SwitchRow(title=t("dev_tp_tap"))
        tap_row.add_prefix(build_illustration_widget("tap", width=76, height=48))
        if tp_gs is not None:
            bind_switch_row(tp_gs, "disable-while-typing", dwt_row, signals=self._signals)
            bind_switch_row(tp_gs, "tap-to-click", tap_row, signals=self._signals)
        else:
            dwt_row.set_sensitive(False)
            tap_row.set_sensitive(False)
        tp_grp.add(dwt_row)
        tp_grp.add(tap_row)

        # Secondary Click visual cards
        sec_grp = Adw.PreferencesGroup(title=t("dev_tp_sec_grp"))
        root.append(sec_grp)
        sec_row = Adw.ActionRow()
        sec_row.set_activatable(False)
        sec_box = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=12, homogeneous=True)
        sec_box.set_margin_top(6)
        sec_box.set_margin_bottom(6)

        def _set_click_method(method: str) -> None:
            if tp_gs is not None and gsettings_has_key(tp_gs, "click-method"):
                tp_gs.set_string("click-method", method)
            _sync_click_method()

        btn_sf, _ = build_visual_option_button("secondary_fingers", t("dev_tp_sec_fingers"), lambda: _set_click_method("fingers"))
        btn_sa, _ = build_visual_option_button("secondary_areas", t("dev_tp_sec_areas"), lambda: _set_click_method("areas"))
        sec_box.append(btn_sf)
        sec_box.append(btn_sa)
        sec_row.set_child(sec_box)
        sec_grp.add(sec_row)

        def _sync_click_method(*_a: Any) -> None:
            cm = tp_gs.get_string("click-method") if (tp_gs is not None and gsettings_has_key(tp_gs, "click-method")) else "fingers"
            if cm == "areas":
                btn_sa.add_css_class("selected")
                btn_sf.remove_css_class("selected")
            else:
                btn_sf.add_css_class("selected")
                btn_sa.remove_css_class("selected")

        _sync_click_method()
        if tp_gs is not None:
            self._signals.connect(tp_gs, "changed::click-method", _sync_click_method)

        # Touchpad Scroll Method visual cards
        tsm_grp = Adw.PreferencesGroup(title=t("dev_tp_scroll_grp"))
        root.append(tsm_grp)
        tsm_row = Adw.ActionRow()
        tsm_row.set_activatable(False)
        tsm_box = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=12, homogeneous=True)
        tsm_box.set_margin_top(6)
        tsm_box.set_margin_bottom(6)

        def _set_scroll_method(two_finger: bool) -> None:
            if tp_gs is not None:
                tp_gs.set_boolean("two-finger-scrolling-enabled", two_finger)
                tp_gs.set_boolean("edge-scrolling-enabled", not two_finger)
            _sync_scroll_method()

        btn_s2, _ = build_visual_option_button("scroll_two", t("dev_tp_scroll_two"), lambda: _set_scroll_method(True))
        btn_se, _ = build_visual_option_button("scroll_edge", t("dev_tp_scroll_edge"), lambda: _set_scroll_method(False))
        tsm_box.append(btn_s2)
        tsm_box.append(btn_se)
        tsm_row.set_child(tsm_box)
        tsm_grp.add(tsm_row)

        def _sync_scroll_method(*_a: Any) -> None:
            two = bool(tp_gs.get_boolean("two-finger-scrolling-enabled")) if (tp_gs is not None and gsettings_has_key(tp_gs, "two-finger-scrolling-enabled")) else True
            if two:
                btn_s2.add_css_class("selected")
                btn_se.remove_css_class("selected")
            else:
                btn_se.add_css_class("selected")
                btn_s2.remove_css_class("selected")

        _sync_scroll_method()
        if tp_gs is not None:
            self._signals.connect(tp_gs, "changed::two-finger-scrolling-enabled", _sync_scroll_method)

        return self._wrap_scroll(root)

    def _open_test_settings_dialog(self) -> None:
        box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=14)
        box.set_margin_top(12)
        box.set_margin_bottom(12)
        box.set_margin_start(12)
        box.set_margin_end(12)

        hint = Gtk.Label(label=t("dev_test_click_hint"), wrap=True)
        box.append(hint)

        click_btn = Gtk.Button(label=t("dev_test_btn"))
        click_btn.add_css_class("suggested-action")
        click_btn.add_css_class("pill")
        click_lbl = Gtk.Label(label="-")
        click_lbl.add_css_class("dim-label")

        gest = Gtk.GestureClick()
        gest.connect(
            "pressed",
            lambda _g, n_press, _x, _y: click_lbl.set_text(
                t("dev_test_click_double") if n_press >= 2 else t("dev_test_click_single")
            ),
        )
        click_btn.add_controller(gest)
        box.append(click_btn)
        box.append(click_lbl)

        sc_track = Gtk.ScrolledWindow()
        sc_track.set_size_request(340, 140)
        sc_inner = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=6)
        for i in range(1, 21):
            sc_inner.append(Gtk.Label(label=f"{t('dev_test_scroll_hint')} • {i}"))
        sc_track.set_child(sc_inner)
        box.append(sc_track)

        if hasattr(Adw, "Dialog"):
            dlg = Adw.Dialog()
            dlg.set_title(t("dev_test_title"))
            dlg.set_content_width(420)
            dlg.set_content_height(380)
            tb = Adw.ToolbarView()
            tb.add_top_bar(Adw.HeaderBar())
            tb.set_content(box)
            dlg.set_child(tb)
            dlg.present(self._parent_window)
        else:
            dlg = Adw.MessageDialog(transient_for=self._parent_window, modal=True, heading=t("dev_test_title"))
            dlg.set_extra_child(box)
            dlg.add_response("close", t("btn_ok"))
            dlg.present()

    # ------------------------------------------------------------------
    # Tab 2: Keyboard & Shortcuts
    # ------------------------------------------------------------------
    def _build_keyboard_tab(self) -> Gtk.ScrolledWindow:
        root = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=18)
        root.set_valign(Gtk.Align.START)
        root.set_margin_top(16)
        root.set_margin_bottom(28)
        root.set_margin_start(20)
        root.set_margin_end(20)

        root.append(
            build_page_header(
                ["input-keyboard-symbolic", "preferences-desktop-keyboard-shortcuts-symbolic"],
                t("dev_tab_keyboard"),
                t("dev_kbd_grp"),
            )
        )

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

        rtl = is_rtl()
        for schema_id, key, lbl_en, lbl_ar in KEYBINDING_SHORTCUTS:
            gs = open_gsettings(schema_id)
            accel = "-"
            if gs is not None and gsettings_has_key(gs, key):
                vals = gs.get_strv(key) or []
                accel = ", ".join(vals) if vals else "-"
            r = Adw.ActionRow()
            r.set_use_markup(False)
            r.set_title(lbl_ar if rtl else lbl_en)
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

    # ------------------------------------------------------------------
    # Tab 3: Printers (CUPS)
    # ------------------------------------------------------------------
    def _build_printers_tab(self) -> Gtk.ScrolledWindow:
        root = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=18)
        root.set_valign(Gtk.Align.START)
        root.set_margin_top(16)
        root.set_margin_bottom(28)
        root.set_margin_start(20)
        root.set_margin_end(20)

        root.append(
            build_page_header(
                ["printer-symbolic"],
                t("dev_tab_printers"),
                t("dev_printers_grp"),
            )
        )

        self._prt_grp = Adw.PreferencesGroup(title=t("dev_printers_grp"))
        add_p_btn = Gtk.Button(label=t("dev_printer_add"))
        add_p_btn.add_css_class("pill")
        add_p_btn.connect(
            "clicked",
            lambda _b: launch_detached(["system-config-printer"]) or launch_detached(["xdg-open", "http://localhost:631/admin"]),
        )
        self._prt_grp.set_header_suffix(add_p_btn)
        root.append(self._prt_grp)

        self._reload_printers_async()
        return self._wrap_scroll(root)

    def _reload_printers_async(self) -> None:
        def _worker() -> None:
            prts = list_cups_printers()
            GLib.idle_add(self._apply_printers, prts)

        threading.Thread(target=_worker, daemon=True).start()

    def _apply_printers(self, prts: list[dict[str, Any]]) -> bool:
        for w in self._printer_rows:
            self._prt_grp.remove(w)
        self._printer_rows.clear()
        if not prts:
            empty = Adw.ActionRow(title=t("dev_printers_empty"))
            empty.set_sensitive(False)
            self._prt_grp.add(empty)
            self._printer_rows.append(empty)
            return False
        for p in prts:
            sub = f"{t('dev_printer_default')} • {p['status']}" if p["is_default"] else p["status"]
            r = Adw.ActionRow(title=p["name"], subtitle=sub)
            r.add_prefix(Gtk.Image.new_from_icon_name(safe_icon(["printer-symbolic"])))
            btns = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=6)
            btns.set_valign(Gtk.Align.CENTER)
            if not p["is_default"]:
                b_def = Gtk.Button(label=t("dev_printer_set_def"))
                b_def.add_css_class("pill")
                b_def.connect("clicked", lambda _b, n=p["name"]: self._run_printer_op(lambda: set_default_printer(n)))
                btns.append(b_def)
            b_del = Gtk.Button(icon_name=safe_icon(["user-trash-symbolic", "edit-delete-symbolic"]))
            b_del.add_css_class("flat")
            b_del.connect("clicked", lambda _b, n=p["name"]: self._run_printer_op(lambda: delete_printer(n)))
            btns.append(b_del)
            r.add_suffix(btns)
            self._prt_grp.add(r)
            self._printer_rows.append(r)
        return False

    def _run_printer_op(self, fn: Callable[[], Any]) -> None:
        threading.Thread(
            target=lambda: (fn(), GLib.idle_add(lambda: (self._reload_printers_async(), False)[1])),
            daemon=True,
        ).start()
