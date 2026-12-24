# -*- coding: utf-8 -*-
"""Appearance & Personalization page: Dark/Light style, accent colors, wallpapers, themes, fonts, and lock clock."""

from __future__ import annotations

import hashlib
import os
from typing import Any, Callable, Optional

import gi

gi.require_version("Gtk", "4.0")
gi.require_version("Adw", "1")
from gi.repository import Adw, Gdk, GdkPixbuf, Gio, GLib, Gtk, Pango

from backends.theme_backend import (
    PRESET_HEXES,
    apply_wallpaper,
    build_live_css,
    compute_color_palette,
    detect_current_color,
    import_custom_wallpaper,
    list_installed_cursor_themes,
    list_installed_gtk_themes,
    list_installed_icon_themes,
    list_installed_shell_themes,
    list_system_wallpapers,
    rgb_to_hex,
    write_theme_files,
)
from i18n import t
from illustrations import build_visual_option_button, invalidate_accent_cache
from utils import (
    SignalRegistry,
    atomic_write_bytes,
    bind_string_combo_row,
    bind_switch_row,
    gsettings_has_key,
    launch_detached,
    open_gsettings,
    safe_icon,
    submit_bg,
)

WALLPAPER_THUMB_CACHE = os.path.expanduser("~/.cache/sadeem-system/wallpapers")


def _bind_font_dialog_row(
    iface_gs: Gio.Settings,
    key: str,
    title: str,
    *,
    signals: SignalRegistry,
) -> Adw.ActionRow:
    row = Adw.ActionRow(title=title)
    row.set_activatable(False)
    cur_font = iface_gs.get_string(key) or "Adwaita Sans 11"
    row.set_subtitle(cur_font)

    font_dlg = Gtk.FontDialog.new()
    btn = Gtk.FontDialogButton.new(font_dlg)
    btn.set_valign(Gtk.Align.CENTER)
    try:
        btn.set_font_desc(Pango.FontDescription.from_string(cur_font))
    except Exception:
        pass

    guard = {"busy": False}

    def _on_btn_changed(*_args: Any) -> None:
        if guard["busy"]:
            return
        desc = btn.get_font_desc()
        if desc is None:
            return
        val = desc.to_string()
        guard["busy"] = True
        try:
            if iface_gs.get_string(key) != val:
                iface_gs.set_string(key, val)
            row.set_subtitle(val)
        finally:
            guard["busy"] = False

    def _on_gs_changed(*_args: Any) -> None:
        if guard["busy"]:
            return
        val = iface_gs.get_string(key) or ""
        guard["busy"] = True
        try:
            row.set_subtitle(val)
            btn.set_font_desc(Pango.FontDescription.from_string(val))
        except Exception:
            pass
        finally:
            guard["busy"] = False

    btn.connect("notify::font-desc", _on_btn_changed)
    signals.connect(iface_gs, f"changed::{key}", _on_gs_changed)
    row.add_suffix(btn)
    return row


class AppearancePage(Gtk.Box):
    """Full Appearance page split cleanly into Style & Wallpapers and Themes, Fonts & Lock Screen tabs."""

    def __init__(
        self,
        *,
        signals: SignalRegistry,
        live_css_provider: Optional[Gtk.CssProvider] = None,
        on_toast: Optional[Callable[[str], None]] = None,
        parent_window: Optional[Gtk.Window] = None,
    ) -> None:
        super().__init__(orientation=Gtk.Orientation.VERTICAL, spacing=0)
        self.set_vexpand(True)
        self._signals = signals
        self._on_toast = on_toast
        self._parent_window = parent_window
        self._color_updating = False
        self._live_css_provider = live_css_provider

        iface_gs = open_gsettings("org.gnome.desktop.interface")

        self._stack = Adw.ViewStack()
        self._stack.set_vexpand(True)
        self._stack.add_named(self._wrap_scroll(self._build_style_tab(iface_gs)), "style")
        self._stack.add_named(self._wrap_scroll(self._build_themes_tab(iface_gs)), "themes")

        bar = Adw.ToggleGroup()
        bar.add_css_class("sadeem-segmented-bar")
        bar.set_halign(Gtk.Align.CENTER)
        bar.set_margin_top(12)
        bar.set_margin_bottom(4)
        bar.add(Adw.Toggle(
            name="style",
            label=t("app_tab_style"),
            icon_name=safe_icon(["applications-graphics-symbolic", "preferences-desktop-wallpaper-symbolic"]),
        ))
        bar.add(Adw.Toggle(
            name="themes",
            label=t("app_tab_themes"),
            icon_name=safe_icon(["preferences-desktop-theme-symbolic", "font-x-generic-symbolic"]),
        ))
        bar.set_active_name("style")
        bar.connect("notify::active-name", lambda g, _p: g.get_active_name() and self._stack.set_visible_child_name(g.get_active_name()))
        self._tab_bar = bar

        self.append(bar)
        self.append(self._stack)

        self.set_color(detect_current_color(), is_init=True)
        self._populate_wallpapers_async()

    def _select_subtab(self, subtab_name: str) -> bool:
        if subtab_name in ("style", "themes"):
            self._tab_bar.set_active_name(subtab_name)
            self._stack.set_visible_child_name(subtab_name)
            return True
        return False

    def _wrap_scroll(self, root: Gtk.Widget) -> Gtk.ScrolledWindow:
        sc = Gtk.ScrolledWindow()
        sc.set_vexpand(True)
        sc.set_overlay_scrolling(False)
        clamp = Adw.Clamp()
        clamp.set_maximum_size(720)
        clamp.set_tightening_threshold(520)
        clamp.set_child(root)
        sc.set_child(clamp)
        return sc

    def _build_style_tab(self, iface_gs: Optional[Gio.Settings]) -> Gtk.Box:
        root = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=20)
        root.set_valign(Gtk.Align.START)
        root.set_margin_top(18)
        root.set_margin_bottom(24)
        root.set_margin_start(18)
        root.set_margin_end(18)

        # 1. Dark / Light Visual Style Cards
        style_grp = Adw.PreferencesGroup(title=t("app_style_grp"), description=t("app_style_desc"))
        root.append(style_grp)

        style_cards_row = Adw.ActionRow()
        style_cards_row.set_activatable(False)
        cards_box = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=12, homogeneous=True)
        cards_box.set_margin_top(6)
        cards_box.set_margin_bottom(6)
        cards_box.set_hexpand(True)

        def _set_scheme(val: str) -> None:
            if iface_gs is not None and gsettings_has_key(iface_gs, "color-scheme"):
                if iface_gs.get_string("color-scheme") != val:
                    iface_gs.set_string("color-scheme", val)
            _sync_scheme_ui()

        btn_dark, art_dark = build_visual_option_button("theme_dark", t("app_style_dark"), lambda: _set_scheme("prefer-dark"))
        btn_light, art_light = build_visual_option_button("theme_light", t("app_style_light"), lambda: _set_scheme("default"))
        cards_box.append(btn_dark)
        cards_box.append(btn_light)
        style_cards_row.set_child(cards_box)
        style_grp.add(style_cards_row)
        self._style_arts = (art_dark, art_light)

        def _sync_scheme_ui(*_a: Any) -> None:
            cur = iface_gs.get_string("color-scheme") if (iface_gs is not None and gsettings_has_key(iface_gs, "color-scheme")) else "prefer-dark"
            is_dark = cur == "prefer-dark"
            sm = Adw.StyleManager.get_default()
            if sm is not None:
                sm.set_color_scheme(Adw.ColorScheme.FORCE_DARK if is_dark else Adw.ColorScheme.FORCE_LIGHT)
            if is_dark:
                btn_dark.add_css_class("selected")
                btn_light.remove_css_class("selected")
            else:
                btn_light.add_css_class("selected")
                btn_dark.remove_css_class("selected")

        _sync_scheme_ui()
        if iface_gs is not None and gsettings_has_key(iface_gs, "color-scheme"):
            self._signals.connect(iface_gs, "changed::color-scheme", _sync_scheme_ui)
        else:
            btn_dark.set_sensitive(False)
            btn_light.set_sensitive(False)

        # 2. Accent Colors + Inline Compact Custom Picker (centered, no #HEX description clutter)
        self.preset_group = Adw.PreferencesGroup(title=t("colors_presets_title"))
        self.restore_btn = Gtk.Button()
        restore_content = Adw.ButtonContent(
            icon_name=safe_icon(["object-rotate-left-symbolic", "view-refresh-symbolic"]),
            label=t("colors_reset"),
        )
        self.restore_btn.set_child(restore_content)
        self.restore_btn.add_css_class("flat")
        self.restore_btn.connect("clicked", lambda _b: self.set_color("#7a1c33"))
        self.preset_group.set_header_suffix(self.restore_btn)
        root.append(self.preset_group)

        preset_row = Adw.ActionRow()
        preset_row.set_activatable(False)
        palette_box = Gtk.Box(
            orientation=Gtk.Orientation.HORIZONTAL,
            spacing=8,
            halign=Gtk.Align.CENTER,
            margin_top=10,
            margin_bottom=10,
        )
        self.preset_buttons: list[tuple[Gtk.Button, str, Gtk.Image]] = []
        color_names = t("color_names") if isinstance(t("color_names"), list) else []
        for i, hex_code in enumerate(PRESET_HEXES):
            name = color_names[i] if i < len(color_names) else hex_code
            btn = Gtk.Button()
            btn.set_tooltip_text(name)
            btn.add_css_class("color-circle")
            btn.add_css_class(f"preset-color-{i}")
            btn.set_size_request(30, 30)
            btn.set_valign(Gtk.Align.CENTER)

            icon = Gtk.Image.new_from_icon_name(safe_icon(["object-select-symbolic", "emblem-ok-symbolic"]))
            icon.set_visible(False)
            icon.add_css_class("check-icon")
            btn.set_child(icon)
            btn.connect("clicked", lambda _b, h=hex_code: self.set_color(h))
            palette_box.append(btn)
            self.preset_buttons.append((btn, hex_code, icon))

        sep = Gtk.Separator(orientation=Gtk.Orientation.VERTICAL)
        sep.set_margin_start(4)
        sep.set_margin_end(2)
        palette_box.append(sep)

        color_dlg = Gtk.ColorDialog.new()
        color_dlg.set_with_alpha(False)
        self.color_dialog_btn = Gtk.ColorDialogButton.new(color_dlg)
        self.color_dialog_btn.add_css_class("sadeem-color-picker")
        self.color_dialog_btn.set_size_request(34, 30)
        self.color_dialog_btn.set_valign(Gtk.Align.CENTER)
        self.color_dialog_btn.set_halign(Gtk.Align.CENTER)
        self.color_dialog_btn.set_tooltip_text(t("colors_custom_title"))
        self.color_dialog_btn.connect("notify::rgba", self._on_color_dialog_changed)
        palette_box.append(self.color_dialog_btn)

        center_wrap = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, halign=Gtk.Align.CENTER, hexpand=True)
        center_wrap.append(palette_box)
        preset_row.set_child(center_wrap)
        self.preset_group.add(preset_row)

        # 3. Wallpaper Gallery + "Add Picture..."
        wall_grp = Adw.PreferencesGroup(
            title=t("wall_grp_title"),
            description=t("wall_grp_desc"),
        )
        add_wall_btn = Gtk.Button(label=t("wall_add_btn"))
        add_wall_btn.add_css_class("pill")
        add_wall_btn.connect("clicked", self._on_add_wallpaper_clicked)
        wall_grp.set_header_suffix(add_wall_btn)
        root.append(wall_grp)

        self._wall_flow = Gtk.FlowBox()
        self._wall_flow.set_selection_mode(Gtk.SelectionMode.NONE)
        self._wall_flow.set_homogeneous(True)
        self._wall_flow.set_min_children_per_line(3)
        self._wall_flow.set_max_children_per_line(4)
        self._wall_flow.set_row_spacing(8)
        self._wall_flow.set_column_spacing(8)
        self._wall_flow.set_margin_top(6)
        self._wall_flow.set_margin_bottom(6)
        self._wall_flow.set_margin_start(6)
        self._wall_flow.set_margin_end(6)

        wall_row = Adw.ActionRow()
        wall_row.set_activatable(False)
        wall_row.set_child(self._wall_flow)
        wall_grp.add(wall_row)
        return root

    def _build_themes_tab(self, iface_gs: Optional[Gio.Settings]) -> Gtk.Box:
        root = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=20)
        root.set_valign(Gtk.Align.START)
        root.set_margin_top(18)
        root.set_margin_bottom(24)
        root.set_margin_start(18)
        root.set_margin_end(18)

        # 1. Desktop Themes directly in clean PreferencesGroup (no collapsed ExpanderRow)
        themes_grp = Adw.PreferencesGroup(
            title=t("themes_exp_title"),
            description=t("themes_exp_desc"),
        )
        root.append(themes_grp)
        self._build_theme_selectors(themes_grp, iface_gs)

        # 2. Fonts & Scaling directly in clean PreferencesGroup
        fonts_grp = Adw.PreferencesGroup(
            title=t("fonts_exp_title"),
            description=t("fonts_exp_desc"),
        )
        root.append(fonts_grp)
        self._build_font_selectors(fonts_grp, iface_gs)

        # 3. Single clean Lock Screen & Adwaita Lock Clock Card
        lock_grp = Adw.PreferencesGroup(title=t("lockclock_exp_title"))
        root.append(lock_grp)

        lc_gs = open_gsettings("org.gnome.shell.extensions.adwaita-lock-clock")
        if lc_gs is not None and gsettings_has_key(lc_gs, "show-clock"):
            lc_enable_row = Adw.SwitchRow(title=t("lockclock_show_title"))
            bind_switch_row(lc_gs, "show-clock", lc_enable_row, signals=self._signals)
            lock_grp.add(lc_enable_row)

        lc_prefs_row = Adw.ActionRow(
            title=t("lockclock_card_title"),
            subtitle=t("lockclock_card_desc"),
        )
        btn_lc = Gtk.Button(label=t("lockclock_open_prefs_btn"))
        btn_lc.add_css_class("pill")
        btn_lc.set_valign(Gtk.Align.CENTER)

        def _open_lc_prefs(_b: Gtk.Button) -> None:
            if not launch_detached(["gnome-extensions", "prefs", "adwaita-lock-clock@saifeldin.osama"]):
                self._notify(t("lockclock_prefs_missing"))

        btn_lc.connect("clicked", _open_lc_prefs)
        lc_prefs_row.add_suffix(btn_lc)
        lock_grp.add(lc_prefs_row)
        return root

    def _notify(self, msg: str) -> None:
        if self._on_toast is not None:
            self._on_toast(msg)

    def _on_color_dialog_changed(self, btn: Gtk.ColorDialogButton, _pspec: Any) -> None:
        if self._color_updating:
            return
        rgba = btn.get_rgba()
        self.set_color(rgb_to_hex(rgba.red, rgba.green, rgba.blue))

    def set_color(self, hex_code: str, is_init: bool = False) -> None:
        pal = compute_color_palette(hex_code)
        hex_norm = pal["hex"]
        self.restore_btn.set_sensitive(hex_norm.lower() != "#7a1c33")

        self._color_updating = True
        rgba = Gdk.RGBA()
        rgba.parse(hex_norm)
        self.color_dialog_btn.set_rgba(rgba)
        self._color_updating = False

        for btn, h, icon in self.preset_buttons:
            selected = h.lower() == hex_norm.lower()
            if selected:
                btn.add_css_class("selected")
                icon.set_visible(True)
            else:
                btn.remove_css_class("selected")
                icon.set_visible(False)

        if self._live_css_provider is not None:
            self._live_css_provider.load_from_string(build_live_css(pal))

        if not is_init:
            write_theme_files(pal)
            invalidate_accent_cache()
            self._notify(t("colors_toast_applied"))

    def _populate_wallpapers_async(self) -> None:
        gen = getattr(self, "_wall_gen", 0) + 1
        self._wall_gen = gen

        def _load_one_thumb(path: str, target: Gtk.Picture) -> None:
            try:
                if getattr(self, "_wall_gen", 0) != gen:
                    return
                os.makedirs(WALLPAPER_THUMB_CACHE, exist_ok=True)
                try:
                    mtime = os.path.getmtime(path)
                except OSError:
                    mtime = 0.0
                digest = hashlib.sha1(f"{path}:{mtime:.2f}".encode("utf-8")).hexdigest()[:16]
                cache_png = os.path.join(WALLPAPER_THUMB_CACHE, f"{digest}.png")

                buf: Optional[bytes] = None
                if os.path.isfile(cache_png):
                    with open(cache_png, "rb") as f:
                        buf = f.read()
                else:
                    pb = GdkPixbuf.Pixbuf.new_from_file_at_scale(path, 260, 146, False)
                    ok, enc = pb.save_to_bufferv("png", [], [])
                    if ok and enc:
                        buf = bytes(enc)
                        atomic_write_bytes(cache_png, buf)
                if buf and getattr(self, "_wall_gen", 0) == gen:
                    tex = Gdk.Texture.new_from_bytes(GLib.Bytes.new(buf))
                    GLib.idle_add(lambda: (target.set_paintable(tex) if getattr(self, "_wall_gen", 0) == gen else None, False)[1])
            except Exception:
                pass

        def _discover() -> None:
            items = list_system_wallpapers()[:12]

            def _mount() -> bool:
                if getattr(self, "_wall_gen", 0) != gen:
                    return False
                child = self._wall_flow.get_first_child()
                while child is not None:
                    nxt = child.get_next_sibling()
                    self._wall_flow.remove(child)
                    child = nxt
                for w in items:
                    btn = Gtk.Button()
                    btn.add_css_class("flat")
                    btn.add_css_class("sadeem-wall-thumb")
                    btn.set_tooltip_text(w["name"])
                    frame = Gtk.AspectFrame(xalign=0.5, yalign=0.5, ratio=16.0 / 9.0, obey_child=False)
                    pic = Gtk.Picture()
                    pic.set_size_request(160, 90)
                    pic.set_can_shrink(True)
                    pic.set_content_fit(Gtk.ContentFit.COVER)
                    frame.set_child(pic)
                    btn.set_child(frame)
                    btn.connect("clicked", lambda _b, p=w["path"]: self._apply_wallpaper_path(p))
                    self._wall_flow.insert(btn, -1)
                    submit_bg(_load_one_thumb, w["path"], pic)
                return False

            GLib.idle_add(_mount)

        submit_bg(_discover)

    def _apply_wallpaper_path(self, path: str) -> None:
        if apply_wallpaper(path):
            self._notify(t("wall_applied_toast"))

    def _on_add_wallpaper_clicked(self, _btn: Gtk.Button) -> None:
        dlg = Gtk.FileDialog()
        dlg.set_title(t("wall_picker_title"))
        flt = Gtk.FileFilter()
        flt.add_pixbuf_formats()
        flts = Gio.ListStore.new(Gtk.FileFilter)
        flts.append(flt)
        dlg.set_filters(flts)

        def _done(d: Gtk.FileDialog, res: Gio.AsyncResult) -> None:
            try:
                gfile = d.open_finish(res)
                if gfile and gfile.get_path():
                    dest = import_custom_wallpaper(gfile.get_path())
                    if dest:
                        self._populate_wallpapers_async()
                        self._notify(t("wall_applied_toast"))
            except Exception:
                pass

        dlg.open(self._parent_window, None, _done)

    def _build_theme_selectors(self, grp: Adw.PreferencesGroup, iface_gs: Optional[Gio.Settings]) -> None:
        row_map: dict[str, Adw.ComboRow] = {}
        for key, title_k in (
            ("icon-theme", "theme_icons_title"),
            ("cursor-theme", "theme_cursor_title"),
            ("gtk-theme", "theme_gtk3_title"),
        ):
            row = Adw.ComboRow(title=t(title_k), model=Gtk.StringList.new(["..."]))
            row.set_sensitive(False)
            grp.add(row)
            row_map[key] = row

        shell_gs = open_gsettings("org.gnome.shell.extensions.user-theme")
        shell_row = Adw.ComboRow(title=t("theme_shell_title"), model=Gtk.StringList.new(["..."]))
        shell_row.set_sensitive(False)
        grp.add(shell_row)

        def _scan_themes() -> None:
            icons = list_installed_icon_themes()
            cursors = list_installed_cursor_themes()
            gtks = list_installed_gtk_themes()
            shells = list_installed_shell_themes()

            def _bind() -> bool:
                for key, choices in (("icon-theme", icons), ("cursor-theme", cursors), ("gtk-theme", gtks)):
                    r = row_map[key]
                    if iface_gs is not None and gsettings_has_key(iface_gs, key):
                        cur = iface_gs.get_string(key)
                        if cur and cur not in choices:
                            choices.append(cur)
                        r.set_model(Gtk.StringList.new(choices))
                        r.set_sensitive(True)
                        bind_string_combo_row(iface_gs, key, r, choices, signals=self._signals)
                if shell_gs is not None and gsettings_has_key(shell_gs, "name"):
                    cur = shell_gs.get_string("name") or "Default"
                    if cur not in shells:
                        shells.append(cur)
                    shell_row.set_model(Gtk.StringList.new(shells))
                    shell_row.set_sensitive(True)
                    bind_string_combo_row(shell_gs, "name", shell_row, shells, signals=self._signals)
                else:
                    shell_row.set_subtitle(t("theme_schema_na"))
                return False

            GLib.idle_add(_bind)

        submit_bg(_scan_themes)

    def _build_font_selectors(self, grp: Adw.PreferencesGroup, iface_gs: Optional[Gio.Settings]) -> None:
        if iface_gs is None:
            return
        for key, title_k in (
            ("font-name", "font_interface_title"),
            ("document-font-name", "font_document_title"),
            ("monospace-font-name", "font_mono_title"),
        ):
            if gsettings_has_key(iface_gs, key):
                grp.add(_bind_font_dialog_row(iface_gs, key, t(title_k), signals=self._signals))

        if gsettings_has_key(iface_gs, "text-scaling-factor"):
            adj = Gtk.Adjustment(value=1.0, lower=0.75, upper=1.60, step_increment=0.05, page_increment=0.10)
            scale_row = Adw.SpinRow(
                title=t("font_scale_title"),
                subtitle=t("font_scale_desc"),
                adjustment=adj,
                climb_rate=0.05,
                digits=2,
            )
            cur = float(iface_gs.get_double("text-scaling-factor"))
            scale_row.set_value(cur)
            guard = {"busy": False}

            def _on_spin(*_a: Any) -> None:
                if guard["busy"]:
                    return
                guard["busy"] = True
                try:
                    iface_gs.set_double("text-scaling-factor", round(float(scale_row.get_value()), 2))
                finally:
                    guard["busy"] = False

            def _on_gs(*_a: Any) -> None:
                if guard["busy"]:
                    return
                guard["busy"] = True
                try:
                    scale_row.set_value(float(iface_gs.get_double("text-scaling-factor")))
                finally:
                    guard["busy"] = False

            scale_row.connect("notify::value", _on_spin)
            self._signals.connect(iface_gs, "changed::text-scaling-factor", _on_gs)
            grp.add(scale_row)

        if gsettings_has_key(iface_gs, "font-antialiasing"):
            aa_row = Adw.ComboRow(
                title=t("font_aa_title"),
                model=Gtk.StringList.new([t("font_aa_none"), t("font_aa_gray"), t("font_aa_rgba")]),
            )
            bind_string_combo_row(iface_gs, "font-antialiasing", aa_row, ("none", "grayscale", "rgba"), signals=self._signals)
            grp.add(aa_row)

        if gsettings_has_key(iface_gs, "font-hinting"):
            hint_row = Adw.ComboRow(
                title=t("font_hint_title"),
                model=Gtk.StringList.new([t("font_hint_none"), t("font_hint_slight"), t("font_hint_medium"), t("font_hint_full")]),
            )
            bind_string_combo_row(iface_gs, "font-hinting", hint_row, ("none", "slight", "medium", "full"), signals=self._signals)
            grp.add(hint_row)
