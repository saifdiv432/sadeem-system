# -*- coding: utf-8 -*-
"""Desktop & Windows page combining Sadeem Bar, Sadeem Menu, and GNOME Windows & Multitasking."""

from __future__ import annotations

import json
from typing import Any, Callable, Optional

import gi

gi.require_version("Gtk", "4.0")
gi.require_version("Adw", "1")
from gi.repository import Adw, Gio, GLib, Gtk

from i18n import is_rtl, t
from illustrations import build_illustration_widget, build_visual_option_button
from utils import (
    SADEEM_BAR_RESET_KEYS,
    SignalRegistry,
    bind_expander_row,
    bind_int_combo_row,
    bind_spin_row,
    bind_string_combo_row,
    bind_switch_row,
    build_page_header,
    gsettings_has_key,
    open_gsettings,
    open_sadeem_bar_settings,
    open_sadeem_menu_settings,
    present_alert,
    safe_icon,
)


def parse_button_layout(layout_str: str) -> dict[str, Any]:
    """Parse GNOME wm.preferences button-layout string into side, minimize, and maximize."""
    raw = str(layout_str or ":minimize,maximize,close")
    if ":" in raw:
        left_part, right_part = raw.split(":", 1)
    else:
        left_part, right_part = "", raw
    left_tokens = [tok.strip() for tok in left_part.split(",") if tok.strip()]
    right_tokens = [tok.strip() for tok in right_part.split(",") if tok.strip()]
    has_left_ctrl = any(tok in ("close", "minimize", "maximize") for tok in left_tokens)
    side = "left" if has_left_ctrl and not any(tok in ("close", "minimize", "maximize") for tok in right_tokens) else "right"
    all_tokens = set(left_tokens + right_tokens)
    return {
        "side": side,
        "minimize": "minimize" in all_tokens,
        "maximize": "maximize" in all_tokens,
    }


def format_button_layout(show_min: bool, show_max: bool, side: str) -> str:
    """Serialize window titlebar buttons back to GNOME button-layout syntax."""
    if side == "left":
        btns = ["close"]
        if show_max:
            btns.append("maximize")
        if show_min:
            btns.append("minimize")
        return ",".join(btns) + ":"
    btns = []
    if show_min:
        btns.append("minimize")
    if show_max:
        btns.append("maximize")
    btns.append("close")
    return ":" + ",".join(btns)


def _make_scale_row(
    title: str,
    subtitle: str,
    lower: float,
    upper: float,
    step: float,
    digits: int,
    fmt_fn: Callable[[float], str],
) -> tuple[Adw.ActionRow, Gtk.Scale, Gtk.Label]:
    row = Adw.ActionRow(title=title, subtitle=subtitle)
    row.set_activatable(False)
    box = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=10)
    box.set_valign(Gtk.Align.CENTER)
    adj = Gtk.Adjustment(value=lower, lower=lower, upper=upper, step_increment=step, page_increment=step * 4)
    scale = Gtk.Scale(orientation=Gtk.Orientation.HORIZONTAL, adjustment=adj, draw_value=False)
    scale.set_size_request(180, -1)
    scale.set_valign(Gtk.Align.CENTER)
    scale.set_digits(digits)
    ctrls = scale.observe_controllers()
    for idx in range(ctrls.get_n_items()):
        ctrl = ctrls.get_item(idx)
        if isinstance(ctrl, Gtk.EventControllerScroll):
            ctrl.set_propagation_phase(Gtk.PropagationPhase.NONE)
    lbl = Gtk.Label(label=fmt_fn(lower))
    lbl.set_width_chars(6)
    lbl.set_xalign(1.0)
    lbl.set_valign(Gtk.Align.CENTER)
    lbl.add_css_class("numeric")
    lbl.add_css_class("dim-label")
    box.append(scale)
    box.append(lbl)
    row.add_suffix(box)
    return row, scale, lbl


def _build_visual_card_group(
    settings: Any,
    key: str,
    title: str,
    description: str,
    options: tuple[tuple[str, str, str], ...],
    *,
    max_cols: int = 3,
    min_cols: int = 2,
    width: int = 148,
    height: int = 84,
    syncing: set[str],
    signals: SignalRegistry,
) -> tuple[Adw.PreferencesGroup, dict[str, Gtk.Button]]:
    """Build a Libadwaita PreferencesGroup containing animated SVG choice cards bound to a GSettings string key."""
    grp = Adw.PreferencesGroup(title=title, description=description)

    flow = Gtk.FlowBox()
    flow.set_selection_mode(Gtk.SelectionMode.NONE)
    flow.set_homogeneous(True)
    flow.set_row_spacing(10)
    flow.set_column_spacing(10)
    flow.set_min_children_per_line(min(len(options), min_cols))
    flow.set_max_children_per_line(max_cols)
    flow.set_margin_top(6)
    flow.set_margin_bottom(6)

    buttons: dict[str, Gtk.Button] = {}
    has_key = gsettings_has_key(settings, key) if settings is not None else False

    def _sync_selected(*_args: Any) -> None:
        current = str(settings.get_string(key) or "") if has_key else ""
        if current not in buttons and options:
            current = options[0][0]
        for val, btn in buttons.items():
            if val == current:
                btn.add_css_class("selected")
            else:
                btn.remove_css_class("selected")

    def _select_value(val: str) -> None:
        if not has_key or key in syncing:
            return
        syncing.add(key)
        try:
            if str(settings.get_string(key) or "") != val:
                settings.set_string(key, val)
        finally:
            syncing.discard(key)
        _sync_selected()

    for val, svg_kind, label_key in options:
        btn, _pic = build_visual_option_button(
            svg_kind,
            t(label_key),
            lambda v=val: _select_value(v),
            width=width,
            height=height,
        )
        btn.set_sensitive(has_key)
        buttons[val] = btn
        flow.append(btn)

    grp.add(flow)
    _sync_selected()
    if has_key:
        signals.connect(settings, f"changed::{key}", _sync_selected)

    return grp, buttons


def _bind_numeric_scale(
    settings: Gio.Settings,
    key: str,
    scale: Gtk.Scale,
    lbl: Gtk.Label,
    lower: float,
    upper: float,
    is_double: bool,
    fmt_fn: Callable[[float], str],
    syncing: set[str],
    signals: SignalRegistry,
) -> None:
    if not gsettings_has_key(settings, key):
        scale.set_sensitive(False)
        return

    state: dict[str, Any] = {"last_committed": None}
    debounce_key = f"scale:{id(settings)}:{key}"

    def _commit_val(val: float | int) -> None:
        syncing.add(debounce_key)
        state["last_committed"] = val
        try:
            if is_double:
                if abs(settings.get_double(key) - float(val)) > 0.004:
                    settings.set_double(key, float(val))
            else:
                if int(settings.get_int(key)) != int(val):
                    settings.set_int(key, int(val))
        finally:
            syncing.discard(debounce_key)

    def _sync_from_settings(*args: Any) -> None:
        if debounce_key in syncing:
            return
        if signals._timers.get(debounce_key):
            return
        raw = settings.get_double(key) if is_double else float(settings.get_int(key))
        val = max(lower, min(upper, raw))
        target_val: Any = round(val, 2) if is_double else int(round(val))
        if args and state["last_committed"] is not None:
            if is_double and abs(target_val - state["last_committed"]) <= 0.004:
                state["last_committed"] = None
                return
            if not is_double and target_val == state["last_committed"]:
                state["last_committed"] = None
                return
        state["last_committed"] = None

        syncing.add(debounce_key)
        try:
            cur_raw = float(scale.get_value())
            cur_val = round(cur_raw, 2) if is_double else int(round(cur_raw))
            needs_set = (abs(cur_val - target_val) > 0.004) if is_double else (cur_val != target_val)
            if needs_set:
                scale.set_value(val)
            lbl.set_text(fmt_fn(val))
        finally:
            syncing.discard(debounce_key)

    def _on_changed(*_args: Any) -> None:
        if debounce_key in syncing:
            return
        raw = float(scale.get_value())
        val: Any = round(max(lower, min(upper, raw)), 2) if is_double else int(round(max(lower, min(upper, raw))))
        lbl.set_text(fmt_fn(val))
        signals.schedule_debounce(debounce_key, 60, lambda v=val: _commit_val(v))

    _sync_from_settings()
    scale.connect("value-changed", _on_changed)
    signals.connect(settings, f"changed::{key}", _sync_from_settings)


def build_bar_page(
    settings: Optional[Gio.Settings] = None,
    *,
    signals: SignalRegistry,
    on_toast: Optional[Callable[[str], None]] = None,
) -> tuple[Gtk.Widget, dict[str, Any]]:
    """Build Sadeem Bar (org.sadeem.bar) page split into Shape & Position and Behavior & Interaction tabs."""
    if settings is None:
        settings = open_sadeem_bar_settings()
    if settings is None:
        page = Adw.PreferencesPage()
        missing_group = Adw.PreferencesGroup()
        missing_row = Adw.ActionRow(title=t("bar_schema_missing_title"), subtitle=t("bar_schema_missing_desc"))
        missing_row.add_prefix(Gtk.Image.new_from_icon_name(safe_icon(["dialog-warning-symbolic", "dialog-information-symbolic"])))
        missing_group.add(missing_row)
        page.add(missing_group)
        return page, {}

    syncing: set[str] = set()
    widgets: dict[str, Any] = {}

    shape_page = Adw.PreferencesPage()
    behavior_page = Adw.PreferencesPage()

    # Tab 1: Style & Position, Shape & Corners, Visible Items
    grp_layout = Adw.PreferencesGroup(title=t("bar_grp_layout"))
    shape_page.add(grp_layout)

    mode_row = Adw.ComboRow(
        title=t("bar_mode_title"),
        subtitle=t("bar_mode_desc"),
        model=Gtk.StringList.new([t("bar_mode_islands"), t("bar_mode_panel"), t("bar_mode_dock")]),
    )
    pos_row = Adw.ComboRow(
        title=t("bar_pos_title"),
        subtitle=t("bar_pos_desc"),
        model=Gtk.StringList.new([t("bar_pos_bottom"), t("bar_pos_top")]),
    )

    def _on_layout_mode_sync(mode_val: str) -> None:
        is_dock = mode_val == "dock"
        pos_row.set_sensitive(not is_dock)
        pos_token = f"strcombo:{id(settings)}:position"
        syncing.add(pos_token)
        try:
            if is_dock:
                pos_row.set_subtitle(t("bar_pos_dock_locked_desc"))
                if int(pos_row.get_selected()) != 0:
                    pos_row.set_selected(0)
            else:
                pos_row.set_subtitle(t("bar_pos_desc"))
                saved_pos = settings.get_string("position")
                idx = 1 if saved_pos == "top" else 0
                if int(pos_row.get_selected()) != idx:
                    pos_row.set_selected(idx)
        finally:
            syncing.discard(pos_token)

    bind_string_combo_row(settings, "position", pos_row, ("bottom", "top"), syncing=syncing, signals=signals)
    bind_string_combo_row(
        settings,
        "layout-mode",
        mode_row,
        ("islands", "panel", "dock"),
        syncing=syncing,
        signals=signals,
        on_sync=_on_layout_mode_sync,
    )
    grp_layout.add(mode_row)
    grp_layout.add(pos_row)
    widgets["layout-mode"] = mode_row
    widgets["position"] = pos_row

    margin_row, margin_scale, margin_lbl = _make_scale_row(
        t("bar_margin_title"), t("bar_margin_desc"), 0, 24, 1, 0, lambda v: f"{int(round(v))}px"
    )
    _bind_numeric_scale(settings, "floating-margin", margin_scale, margin_lbl, 0, 24, False, lambda v: f"{int(round(v))}px", syncing, signals)
    floating_row = Adw.SwitchRow(title=t("bar_floating_title"), subtitle=t("bar_floating_desc"))
    bind_switch_row(
        settings,
        "floating",
        floating_row,
        syncing=syncing,
        signals=signals,
        on_sync=lambda enabled: margin_row.set_sensitive(bool(enabled)),
    )
    grp_layout.add(floating_row)
    grp_layout.add(margin_row)
    widgets["floating"] = floating_row
    widgets["floating-margin"] = margin_scale
    widgets["floating-margin-row"] = margin_row

    # 2. Shape & Corners
    grp_shape = Adw.PreferencesGroup(title=t("bar_grp_shape"))
    shape_page.add(grp_shape)

    custom_rad_row, custom_rad_scale, custom_rad_lbl = _make_scale_row(
        t("bar_radius_custom_title"), t("bar_radius_custom_desc"), 0, 32, 1, 0, lambda v: f"{int(round(v))}px"
    )
    _bind_numeric_scale(settings, "corner-radius-custom", custom_rad_scale, custom_rad_lbl, 0, 32, False, lambda v: f"{int(round(v))}px", syncing, signals)
    radius_row = Adw.ComboRow(
        title=t("bar_radius_title"),
        subtitle=t("bar_radius_desc"),
        model=Gtk.StringList.new([t("bar_radius_sharp"), t("bar_radius_gnome"), t("bar_radius_pill"), t("bar_radius_custom")]),
    )

    def _on_radius_preset_sync(preset_val: str) -> None:
        is_custom = preset_val == "custom"
        custom_rad_row.set_sensitive(is_custom)
        custom_rad_row.set_visible(is_custom)

    bind_string_combo_row(
        settings,
        "corner-radius-preset",
        radius_row,
        ("sharp", "gnome", "pill", "custom"),
        syncing=syncing,
        signals=signals,
        on_sync=_on_radius_preset_sync,
    )
    grp_shape.add(radius_row)
    grp_shape.add(custom_rad_row)
    widgets["corner-radius-preset"] = radius_row
    widgets["corner-radius-custom"] = custom_rad_scale
    widgets["corner-radius-custom-row"] = custom_rad_row

    icon_row, icon_scale, icon_lbl = _make_scale_row(
        t("bar_icon_size_title"), t("bar_icon_size_desc"), 24, 56, 2, 0, lambda v: f"{int(round(v))}px"
    )
    _bind_numeric_scale(settings, "icon-size", icon_scale, icon_lbl, 24, 56, False, lambda v: f"{int(round(v))}px", syncing, signals)
    grp_shape.add(icon_row)
    widgets["icon-size"] = icon_scale

    op_row, op_scale, op_lbl = _make_scale_row(
        t("bar_opacity_title"), t("bar_opacity_desc"), 0.25, 1.0, 0.01, 2, lambda v: f"{int(round(v * 100))}%"
    )
    _bind_numeric_scale(settings, "opacity", op_scale, op_lbl, 0.25, 1.0, True, lambda v: f"{int(round(v * 100))}%", syncing, signals)
    grp_shape.add(op_row)
    widgets["opacity"] = op_scale

    ind_row = Adw.ComboRow(
        title=t("bar_indicator_title"),
        subtitle=t("bar_indicator_desc"),
        model=Gtk.StringList.new([t("bar_ind_dashes"), t("bar_ind_dot"), t("bar_ind_line")]),
    )
    bind_string_combo_row(settings, "indicator-style", ind_row, ("dashes", "dot", "line"), syncing=syncing, signals=signals)
    grp_shape.add(ind_row)
    widgets["indicator-style"] = ind_row

    # 3. Visible Items
    grp_items = Adw.PreferencesGroup(title=t("bar_grp_items"))
    shape_page.add(grp_items)
    for key, title_k, desc_k in (
        ("show-apps-button", "bar_show_apps_title", "bar_show_apps_desc"),
        ("show-trash", "bar_show_trash_title", "bar_show_trash_desc"),
        ("show-desktop", "bar_show_desktop_title", "bar_show_desktop_desc"),
    ):
        sw = Adw.SwitchRow(title=t(title_k), subtitle=t(desc_k))
        bind_switch_row(settings, key, sw, syncing=syncing, signals=signals)
        grp_items.add(sw)
        widgets[key] = sw

    # Tab 2: Behavior & Interaction
    grp_behavior = Adw.PreferencesGroup(title=t("bar_grp_behavior"))
    behavior_page.add(grp_behavior)

    vis_row = Adw.ComboRow(
        title=t("bar_vis_title"),
        subtitle=t("bar_vis_desc"),
        model=Gtk.StringList.new([t("bar_vis_always"), t("bar_vis_autohide"), t("bar_vis_dodge_max"), t("bar_vis_dodge_active")]),
    )
    bind_string_combo_row(settings, "visibility-mode", vis_row, ("always", "autohide", "dodge-maximized", "dodge-active"), syncing=syncing, signals=signals)
    grp_behavior.add(vis_row)
    widgets["visibility-mode"] = vis_row

    dyn_op_row = Adw.SwitchRow(title=t("bar_dyn_op_title"), subtitle=t("bar_dyn_op_desc"))
    bind_switch_row(settings, "dynamic-opacity", dyn_op_row, syncing=syncing, signals=signals)
    grp_behavior.add(dyn_op_row)
    widgets["dynamic-opacity"] = dyn_op_row

    click_row = Adw.ComboRow(
        title=t("bar_click_title"),
        subtitle=t("bar_click_desc"),
        model=Gtk.StringList.new([
            t("bar_click_cycle_min"),
            t("bar_click_cycle"),
            t("bar_click_minimize"),
            t("bar_click_overview"),
            t("bar_click_previews"),
        ]),
    )
    bind_string_combo_row(settings, "click-action", click_row, ("cycle-or-minimize", "cycle", "minimize", "overview", "previews"), syncing=syncing, signals=signals)
    grp_behavior.add(click_row)
    widgets["click-action"] = click_row

    mid_row = Adw.ComboRow(
        title=t("bar_mid_title"),
        subtitle=t("bar_mid_desc"),
        model=Gtk.StringList.new([t("bar_mid_new"), t("bar_mid_close"), t("bar_mid_none")]),
    )
    bind_string_combo_row(settings, "middle-click-action", mid_row, ("new-window", "close", "none"), syncing=syncing, signals=signals)
    grp_behavior.add(mid_row)
    widgets["middle-click-action"] = mid_row

    scroll_row = Adw.ComboRow(
        title=t("bar_scroll_title"),
        subtitle=t("bar_scroll_desc"),
        model=Gtk.StringList.new([t("bar_scroll_cycle"), t("bar_scroll_ws"), t("bar_scroll_none")]),
    )
    bind_string_combo_row(settings, "scroll-action", scroll_row, ("cycle-windows", "switch-workspace", "none"), syncing=syncing, signals=signals)
    grp_behavior.add(scroll_row)
    widgets["scroll-action"] = scroll_row

    isolate_row = Adw.SwitchRow(title=t("bar_isolate_ws_title"), subtitle=t("bar_isolate_ws_desc"))
    bind_switch_row(settings, "isolate-workspaces", isolate_row, syncing=syncing, signals=signals)
    grp_behavior.add(isolate_row)
    widgets["isolate-workspaces"] = isolate_row

    grp_corner, corner_buttons = _build_visual_card_group(
        settings,
        "hide-corner-mode",
        t("bar_corner_mode_title"),
        t("bar_corner_mode_desc"),
        (
            ("none", "bar_corner_none", "bar_corner_none"),
            ("clock", "bar_corner_clock", "bar_corner_clock"),
            ("system-island", "bar_corner_system", "bar_corner_system"),
        ),
        max_cols=3,
        min_cols=3,
        width=180,
        height=100,
        syncing=syncing,
        signals=signals,
    )
    behavior_page.add(grp_corner)
    widgets["hide-corner-mode"] = corner_buttons

    # 5. Window Previews & Multi-Monitor
    grp_previews_mon = Adw.PreferencesGroup(title=t("bar_grp_previews_mon"))
    behavior_page.add(grp_previews_mon)

    previews_row = Adw.SwitchRow(title=t("bar_previews_title"), subtitle=t("bar_previews_desc"))
    bind_switch_row(settings, "window-previews", previews_row, syncing=syncing, signals=signals)
    grp_previews_mon.add(previews_row)
    widgets["window-previews"] = previews_row

    isolate_mon_row = Adw.SwitchRow(title=t("bar_isolate_mon_title"), subtitle=t("bar_isolate_mon_desc"))
    bind_switch_row(settings, "isolate-monitors", isolate_mon_row, syncing=syncing, signals=signals)

    multi_mon_row = Adw.ComboRow(
        title=t("bar_multi_mon_title"),
        subtitle=t("bar_multi_mon_desc"),
        model=Gtk.StringList.new([t("bar_multi_primary"), t("bar_multi_all")]),
    )
    bind_string_combo_row(
        settings,
        "multi-monitor-mode",
        multi_mon_row,
        ("primary", "all"),
        syncing=syncing,
        signals=signals,
        on_sync=lambda mode_val: isolate_mon_row.set_sensitive(mode_val == "all"),
    )
    grp_previews_mon.add(multi_mon_row)
    grp_previews_mon.add(isolate_mon_row)
    widgets["multi-monitor-mode"] = multi_mon_row
    widgets["isolate-monitors"] = isolate_mon_row

    # 6. Reset
    grp_reset = Adw.PreferencesGroup(title=t("bar_grp_reset"))
    behavior_page.add(grp_reset)
    reset_row = Adw.ActionRow(title=t("bar_reset_title"), subtitle=t("bar_reset_desc"))
    btn_reset = Gtk.Button(label=t("bar_reset_btn"))
    btn_reset.set_valign(Gtk.Align.CENTER)
    btn_reset.add_css_class("pill")

    def _do_reset_bar(*_args: Any) -> None:
        signals.clear_timers()
        for k in SADEEM_BAR_RESET_KEYS:
            if gsettings_has_key(settings, k):
                settings.reset(k)
        if on_toast:
            on_toast(t("bar_reset_toast"))

    btn_reset.connect("clicked", _do_reset_bar)
    reset_row.add_suffix(btn_reset)
    grp_reset.add(reset_row)
    widgets["reset-btn"] = btn_reset

    return _wrap_segmented_tabs([
        ("shape", t("bar_tab_shape"), safe_icon(["view-grid-symbolic", "preferences-desktop-display-symbolic"]), shape_page),
        ("behavior", t("bar_tab_behavior"), safe_icon(["preferences-system-symbolic", "input-mouse-symbolic"]), behavior_page),
    ]), widgets


def _wrap_segmented_tabs(tabs: list[tuple[str, str, str, Gtk.Widget]]) -> Gtk.Box:
    """Wrap subpage widgets with a calm Adw.ToggleGroup segmented bar and ViewStack."""
    root = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=0)
    root.set_vexpand(True)

    stack = Adw.ViewStack()
    stack.set_vexpand(True)

    bar = Adw.ToggleGroup()
    bar.add_css_class("sadeem-segmented-bar")
    bar.set_halign(Gtk.Align.CENTER)
    bar.set_margin_top(12)
    bar.set_margin_bottom(4)

    for name, label, icon_name, child in tabs:
        stack.add_named(child, name)
        bar.add(Adw.Toggle(name=name, label=label, icon_name=icon_name))

    valid_names = {name for name, _, _, _ in tabs}
    if tabs:
        bar.set_active_name(tabs[0][0])
    bar.connect("notify::active-name", lambda g, _p: g.get_active_name() and stack.set_visible_child_name(g.get_active_name()))

    def _select_subtab(subtab_name: str) -> bool:
        if subtab_name in valid_names:
            bar.set_active_name(subtab_name)
            stack.set_visible_child_name(subtab_name)
            return True
        return False

    root._select_subtab = _select_subtab  # type: ignore[attr-defined]
    root._subtab_bar = bar  # type: ignore[attr-defined]
    root._subtab_stack = stack  # type: ignore[attr-defined]

    root.append(bar)
    root.append(stack)
    return root


def _bind_disabled_smart_group(
    settings: Gio.Settings,
    group_id: str,
    switch_row: Adw.SwitchRow,
    syncing: set[str],
    signals: SignalRegistry,
) -> None:
    token = f"smart:{group_id}"

    def _from_settings(*_args: Any) -> None:
        if token in syncing:
            return
        syncing.add(token)
        try:
            disabled = set(settings.get_strv("disabled-smart-groups") or [])
            val = group_id not in disabled
            if bool(switch_row.get_active()) != val:
                switch_row.set_active(val)
        finally:
            syncing.discard(token)

    def _from_widget(*_args: Any) -> None:
        if token in syncing:
            return
        syncing.add(token)
        try:
            enabled = bool(switch_row.get_active())
            curr = list(settings.get_strv("disabled-smart-groups") or [])
            if enabled:
                nxt = [gid for gid in curr if gid != group_id]
                try:
                    cfg = json.loads(settings.get_string("layout-config") or "{}")
                    if isinstance(cfg, dict) and isinstance(cfg.get("removed_groups"), list) and group_id in cfg["removed_groups"]:
                        cfg["removed_groups"] = [g for g in cfg["removed_groups"] if g != group_id]
                        settings.set_string("layout-config", json.dumps(cfg))
                except Exception:
                    pass
            else:
                nxt = curr if group_id in curr else (curr + [group_id])
            if nxt != curr:
                settings.set_strv("disabled-smart-groups", nxt)
        finally:
            syncing.discard(token)

    _from_settings()
    switch_row.connect("notify::active", _from_widget)
    signals.connect(settings, "changed::disabled-smart-groups", _from_settings)


def build_menu_page(
    settings: Optional[Gio.Settings] = None,
    *,
    signals: SignalRegistry,
    parent_window: Optional[Gtk.Window] = None,
    on_toast: Optional[Callable[[str], None]] = None,
) -> Gtk.Widget:
    """Build Sadeem Menu (org.sadeem.menu) page split into Appearance & Dimensions and Content & Shortcuts tabs."""
    if settings is None:
        settings = open_sadeem_menu_settings()
    if settings is None:
        page = Adw.PreferencesPage()
        missing_group = Adw.PreferencesGroup()
        missing_row = Adw.ActionRow(title=t("menu_schema_missing_title"), subtitle=t("menu_schema_missing_desc"))
        missing_row.add_prefix(Gtk.Image.new_from_icon_name(safe_icon(["dialog-warning-symbolic", "dialog-information-symbolic"])))
        missing_group.add(missing_row)
        page.add(missing_group)
        return page

    syncing: set[str] = set()
    app_page = Adw.PreferencesPage()
    content_page = Adw.PreferencesPage()

    # Tab 1: Dimensions & Appearance
    grp_layout, layout_buttons = _build_visual_card_group(
        settings,
        "menu-layout",
        t("menu_layout_title"),
        t("menu_layout_desc"),
        (
            ("board", "menu_layout_board", "menu_layout_board"),
            ("grid", "menu_layout_grid", "menu_layout_grid"),
            ("classic", "menu_layout_classic", "menu_layout_classic"),
            ("compact", "menu_layout_compact", "menu_layout_compact"),
            ("fullscreen", "menu_layout_fullscreen", "menu_layout_fullscreen"),
        ),
        max_cols=3,
        min_cols=2,
        width=172,
        height=96,
        syncing=syncing,
        signals=signals,
    )
    app_page.add(grp_layout)

    grp_app = Adw.PreferencesGroup(title=t("menu_grp_appearance"))
    app_page.add(grp_app)

    width_adj = Gtk.Adjustment(value=1140, lower=440, upper=1800, step_increment=20, page_increment=100)
    width_row = Adw.SpinRow(title=t("menu_width_title"), subtitle=t("menu_width_desc"), adjustment=width_adj, climb_rate=10, digits=0)
    bind_spin_row(settings, "menu-width", width_row, 440, 1800, syncing=syncing, signals=signals)
    grp_app.add(width_row)

    height_adj = Gtk.Adjustment(value=680, lower=380, upper=1020, step_increment=20, page_increment=80)
    height_row = Adw.SpinRow(title=t("menu_height_title"), subtitle=t("menu_height_desc"), adjustment=height_adj, climb_rate=10, digits=0)
    bind_spin_row(settings, "menu-height", height_row, 380, 1020, syncing=syncing, signals=signals)
    grp_app.add(height_row)

    def _sync_dim_sensitivity(*_a: Any) -> None:
        is_full = gsettings_has_key(settings, "menu-layout") and settings.get_string("menu-layout") == "fullscreen"
        width_row.set_sensitive(not is_full)
        height_row.set_sensitive(not is_full)

    _sync_dim_sensitivity()
    if gsettings_has_key(settings, "menu-layout"):
        signals.connect(settings, "changed::menu-layout", _sync_dim_sensitivity)

    raw_sizes = t("menu_icon_sizes")
    size_labels = [str(s) for s in raw_sizes[:5]] if isinstance(raw_sizes, list) and len(raw_sizes) >= 5 else ["XS", "S", "M", "L", "XL"]
    icon_row = Adw.ComboRow(title=t("menu_icon_size_title"), subtitle=t("menu_icon_size_desc"), model=Gtk.StringList.new(size_labels))
    bind_int_combo_row(settings, "icon-size-level", icon_row, 5, syncing=syncing, signals=signals)
    grp_app.add(icon_row)

    op_row, op_scale, op_lbl = _make_scale_row(
        t("menu_opacity_title"), t("menu_opacity_desc"), 10, 100, 1, 0, lambda v: f"{int(round(v))}%"
    )
    _bind_numeric_scale(settings, "menu-opacity", op_scale, op_lbl, 10, 100, False, lambda v: f"{int(round(v))}%", syncing, signals)
    grp_app.add(op_row)

    grp_reset_app = Adw.PreferencesGroup(title=t("menu_grp_reset"))
    app_page.add(grp_reset_app)

    reset_app_row = Adw.ActionRow(title=t("menu_reset_appearance_title"), subtitle=t("menu_reset_appearance_desc"))
    btn_reset_app = Gtk.Button(label=t("menu_reset_appearance_btn"))
    btn_reset_app.set_valign(Gtk.Align.CENTER)
    btn_reset_app.add_css_class("pill")

    def _do_reset_app() -> None:
        for k in ("menu-layout", "menu-width", "menu-height", "icon-size-level", "menu-opacity"):
            if gsettings_has_key(settings, k):
                settings.reset(k)
        if on_toast:
            on_toast(t("menu_reset_appearance_toast"))

    btn_reset_app.connect(
        "clicked",
        lambda _b: present_alert(
            parent_window,
            t("menu_reset_appearance_dlg_title"),
            t("menu_reset_appearance_dlg_body"),
            confirm_id="reset",
            confirm_label=t("menu_reset_confirm_btn"),
            cancel_label=t("btn_cancel"),
            appearance=Adw.ResponseAppearance.SUGGESTED,
            on_confirm=_do_reset_app,
        ),
    )
    reset_app_row.add_suffix(btn_reset_app)
    grp_reset_app.add(reset_app_row)

    # Tab 2: Content & Sections, System & Shortcuts
    grp_content = Adw.PreferencesGroup(title=t("menu_grp_content"))
    content_page.add(grp_content)

    sidebar_row = Adw.SwitchRow(title=t("menu_sidebar_title"), subtitle=t("menu_sidebar_desc"))
    bind_switch_row(settings, "show-all-apps-sidebar", sidebar_row, syncing=syncing, signals=signals)
    grp_content.add(sidebar_row)

    auto_cat_exp = Adw.ExpanderRow(title=t("menu_auto_cat_title"), subtitle=t("menu_auto_cat_desc"), show_enable_switch=True)
    smart_children = []
    for sid, tkey in (
        ("sadeem", "menu_smart_sadeem"),
        ("office", "menu_smart_office"),
        ("games", "menu_smart_games"),
        ("social", "menu_smart_social"),
    ):
        s_row = Adw.SwitchRow(title=t(tkey))
        _bind_disabled_smart_group(settings, sid, s_row, syncing, signals)
        auto_cat_exp.add_row(s_row)
        smart_children.append(s_row)
    bind_expander_row(settings, "auto-categorize", auto_cat_exp, smart_children, syncing=syncing, signals=signals)
    grp_content.add(auto_cat_exp)

    most_exp = Adw.ExpanderRow(title=t("menu_most_used_title"), subtitle=t("menu_most_used_desc"), show_enable_switch=True)
    most_row = Adw.SpinRow(
        title=t("menu_section_count_title"),
        subtitle=t("menu_section_count_desc"),
        adjustment=Gtk.Adjustment(value=3, lower=1, upper=4, step_increment=1, page_increment=1),
        climb_rate=1.0,
        digits=0,
    )
    bind_spin_row(settings, "most-used-count", most_row, 1, 4, syncing=syncing, signals=signals)
    most_exp.add_row(most_row)
    bind_expander_row(settings, "show-most-used", most_exp, [most_row], syncing=syncing, signals=signals)
    grp_content.add(most_exp)

    recent_exp = Adw.ExpanderRow(title=t("menu_recent_title"), subtitle=t("menu_recent_desc"), show_enable_switch=True)
    recent_row = Adw.SpinRow(
        title=t("menu_section_count_title"),
        subtitle=t("menu_section_count_desc"),
        adjustment=Gtk.Adjustment(value=3, lower=1, upper=4, step_increment=1, page_increment=1),
        climb_rate=1.0,
        digits=0,
    )
    bind_spin_row(settings, "recently-installed-count", recent_row, 1, 4, syncing=syncing, signals=signals)
    recent_exp.add_row(recent_row)
    bind_expander_row(settings, "show-recently-installed", recent_exp, [recent_row], syncing=syncing, signals=signals)
    grp_content.add(recent_exp)

    grp_sys = Adw.PreferencesGroup(title=t("menu_grp_system"))
    content_page.add(grp_sys)
    power_row = Adw.SwitchRow(title=t("menu_power_title"), subtitle=t("menu_power_desc"))
    bind_switch_row(settings, "show-power-buttons", power_row, syncing=syncing, signals=signals)
    grp_sys.add(power_row)
    super_row = Adw.SwitchRow(title=t("menu_super_title"), subtitle=t("menu_super_desc"))
    bind_switch_row(settings, "bind-super-key", super_row, syncing=syncing, signals=signals)
    grp_sys.add(super_row)

    grp_reset_lay = Adw.PreferencesGroup(title=t("menu_grp_reset"))
    content_page.add(grp_reset_lay)

    reset_lay_row = Adw.ActionRow(title=t("menu_reset_layout_title"), subtitle=t("menu_reset_layout_desc"))
    btn_reset_lay = Gtk.Button(label=t("menu_reset_layout_btn"))
    btn_reset_lay.set_valign(Gtk.Align.CENTER)
    btn_reset_lay.add_css_class("pill")
    btn_reset_lay.add_css_class("destructive-action")

    def _do_reset_lay() -> None:
        settings.set_string("layout-config", "{}")
        if on_toast:
            on_toast(t("menu_reset_layout_toast"))

    btn_reset_lay.connect(
        "clicked",
        lambda _b: present_alert(
            parent_window,
            t("menu_reset_layout_dlg_title"),
            t("menu_reset_layout_dlg_body"),
            confirm_id="reset",
            confirm_label=t("menu_reset_confirm_btn"),
            cancel_label=t("btn_cancel"),
            appearance=Adw.ResponseAppearance.DESTRUCTIVE,
            on_confirm=_do_reset_lay,
        ),
    )
    reset_lay_row.add_suffix(btn_reset_lay)
    grp_reset_lay.add(reset_lay_row)

    outer = _wrap_segmented_tabs([
        ("appearance", t("menu_tab_appearance"), safe_icon(["view-app-grid-symbolic", "preferences-desktop-appearance-symbolic"]), app_page),
        ("content", t("menu_tab_content"), safe_icon(["view-list-symbolic", "preferences-desktop-keyboard-shortcuts-symbolic"]), content_page),
    ])
    outer._menu_widgets = {"menu-layout": layout_buttons}  # type: ignore[attr-defined]
    return outer


def build_windows_page(*, signals: SignalRegistry) -> Adw.PreferencesPage:
    """Build Windows & Multitasking preferences page."""
    page = Adw.PreferencesPage()

    wm_gs = open_gsettings("org.gnome.desktop.wm.preferences")
    mutter_gs = open_gsettings("org.gnome.mutter")
    iface_gs = open_gsettings("org.gnome.desktop.interface")

    # 1. Titlebar & Window Controls
    grp_tb = Adw.PreferencesGroup(title=t("win_grp_titlebar"))
    page.add(grp_tb)

    min_row = Adw.SwitchRow(title=t("win_show_min_title"), subtitle=t("win_show_min_desc"))
    max_row = Adw.SwitchRow(title=t("win_show_max_title"), subtitle=t("win_show_max_desc"))
    side_row = Adw.ComboRow(
        title=t("win_btn_side_title"),
        subtitle=t("win_btn_side_desc"),
        model=Gtk.StringList.new([t("win_side_right"), t("win_side_left")]),
    )

    if wm_gs is not None and gsettings_has_key(wm_gs, "button-layout"):
        guard = {"busy": False}

        def _sync_buttons(*_a: Any) -> None:
            if guard["busy"]:
                return
            guard["busy"] = True
            try:
                parsed = parse_button_layout(wm_gs.get_string("button-layout"))
                min_row.set_active(parsed["minimize"])
                max_row.set_active(parsed["maximize"])
                # In RTL locales GTK mirrors `:minimize,maximize,close` to the physical LEFT edge
                visual_left = (parsed["side"] == "right") if is_rtl() else (parsed["side"] == "left")
                side_row.set_selected(1 if visual_left else 0)
            finally:
                guard["busy"] = False

        def _apply_buttons(*_a: Any) -> None:
            if guard["busy"]:
                return
            guard["busy"] = True
            try:
                visual_left = int(side_row.get_selected()) == 1
                side = ("right" if visual_left else "left") if is_rtl() else ("left" if visual_left else "right")
                new_val = format_button_layout(min_row.get_active(), max_row.get_active(), side)
                if wm_gs.get_string("button-layout") != new_val:
                    wm_gs.set_string("button-layout", new_val)
            finally:
                guard["busy"] = False

        _sync_buttons()
        min_row.connect("notify::active", _apply_buttons)
        max_row.connect("notify::active", _apply_buttons)
        side_row.connect("notify::selected", _apply_buttons)
        signals.connect(wm_gs, "changed::button-layout", _sync_buttons)
    else:
        min_row.set_sensitive(False)
        max_row.set_sensitive(False)
        side_row.set_sensitive(False)

    grp_tb.add(min_row)
    grp_tb.add(max_row)
    grp_tb.add(side_row)

    center_row = Adw.SwitchRow(title=t("win_center_title"), subtitle=t("win_center_desc"))
    if mutter_gs is not None:
        bind_switch_row(mutter_gs, "center-new-windows", center_row, signals=signals)
    else:
        center_row.set_sensitive(False)
    grp_tb.add(center_row)

    dbl_row = Adw.ComboRow(
        title=t("win_dblclick_title"),
        subtitle=t("win_dblclick_desc"),
        model=Gtk.StringList.new([t("win_dbl_toggle_max"), t("win_dbl_min"), t("win_dbl_none")]),
    )
    if wm_gs is not None:
        bind_string_combo_row(wm_gs, "action-double-click-titlebar", dbl_row, ("toggle-maximize", "minimize", "none"), signals=signals)
    else:
        dbl_row.set_sensitive(False)
    grp_tb.add(dbl_row)

    # 2. Multitasking & Visual Cards
    grp_mt = Adw.PreferencesGroup(title=t("win_grp_multitasking"))
    page.add(grp_mt)

    hc_row = Adw.SwitchRow(title=t("win_hotcorner_title"), subtitle=t("win_hotcorner_desc"))
    hc_row.add_prefix(build_illustration_widget("hot_corner", width=88, height=52))
    if iface_gs is not None:
        bind_switch_row(iface_gs, "enable-hot-corners", hc_row, signals=signals)
    else:
        hc_row.set_sensitive(False)
    grp_mt.add(hc_row)

    tile_row = Adw.SwitchRow(title=t("win_tiling_title"), subtitle=t("win_tiling_desc"))
    tile_row.add_prefix(build_illustration_widget("edge_tiling", width=88, height=52))
    if mutter_gs is not None:
        bind_switch_row(mutter_gs, "edge-tiling", tile_row, signals=signals)
    else:
        tile_row.set_sensitive(False)
    grp_mt.add(tile_row)

    num_ws_row = Adw.SpinRow(
        title=t("win_ws_fixed_count_title"),
        subtitle=t("win_ws_fixed_count_desc"),
        adjustment=Gtk.Adjustment(value=4, lower=1, upper=12, step_increment=1, page_increment=2),
        climb_rate=1.0,
        digits=0,
    )
    if wm_gs is not None:
        bind_spin_row(wm_gs, "num-workspaces", num_ws_row, 1, 12, signals=signals)
    else:
        num_ws_row.set_sensitive(False)

    dyn_ws_row = Adw.SwitchRow(title=t("win_ws_dynamic_title"), subtitle=t("win_ws_dynamic_desc"))
    if mutter_gs is not None:
        bind_switch_row(
            mutter_gs,
            "dynamic-workspaces",
            dyn_ws_row,
            signals=signals,
            on_sync=lambda is_dyn: num_ws_row.set_sensitive(not bool(is_dyn)),
        )
    else:
        dyn_ws_row.set_sensitive(False)
    grp_mt.add(dyn_ws_row)
    grp_mt.add(num_ws_row)

    grp_ws_mon = Adw.PreferencesGroup(title=t("win_ws_monitors_title"), description=t("win_ws_monitors_desc"))
    page.add(grp_ws_mon)
    ws_mon_cards_row = Adw.ActionRow()
    ws_mon_cards_row.set_activatable(False)
    ws_box = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=12, homogeneous=True)
    ws_box.set_margin_top(6)
    ws_box.set_margin_bottom(6)

    def _set_ws_only_primary(only_prim: bool) -> None:
        if mutter_gs is not None and gsettings_has_key(mutter_gs, "workspaces-only-on-primary"):
            if bool(mutter_gs.get_boolean("workspaces-only-on-primary")) != only_prim:
                mutter_gs.set_boolean("workspaces-only-on-primary", only_prim)
        _sync_ws_mon_cards()

    btn_prim, _ = build_visual_option_button("ws_primary", t("win_ws_primary_only"), lambda: _set_ws_only_primary(True))
    btn_all, _ = build_visual_option_button("ws_all", t("win_ws_all_displays"), lambda: _set_ws_only_primary(False))
    ws_box.append(btn_prim)
    ws_box.append(btn_all)
    ws_mon_cards_row.set_child(ws_box)
    grp_ws_mon.add(ws_mon_cards_row)

    def _sync_ws_mon_cards(*_a: Any) -> None:
        only_prim = bool(mutter_gs.get_boolean("workspaces-only-on-primary")) if (mutter_gs is not None and gsettings_has_key(mutter_gs, "workspaces-only-on-primary")) else True
        if only_prim:
            btn_prim.add_css_class("selected")
            btn_all.remove_css_class("selected")
        else:
            btn_all.add_css_class("selected")
            btn_prim.remove_css_class("selected")

    _sync_ws_mon_cards()
    if mutter_gs is not None and gsettings_has_key(mutter_gs, "workspaces-only-on-primary"):
        signals.connect(mutter_gs, "changed::workspaces-only-on-primary", _sync_ws_mon_cards)
    else:
        btn_prim.set_sensitive(False)
        btn_all.set_sensitive(False)

    return page
