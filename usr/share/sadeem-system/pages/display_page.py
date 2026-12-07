# -*- coding: utf-8 -*-
"""Displays & Night Light page backed by org.gnome.Mutter.DisplayConfig and plugins.color."""

from __future__ import annotations

import threading
from typing import Any, Callable, Optional

import gi

gi.require_version("Gtk", "4.0")
gi.require_version("Adw", "1")
from gi.repository import Adw, GLib, Gtk

from backends.display_backend import apply_display_config, get_display_state
from i18n import t
from utils import (
    SignalRegistry,
    bind_switch_row,
    gsettings_has_key,
    open_gsettings,
    safe_icon,
    submit_bg,
)

TRANSFORM_VALUES = (0, 1, 3, 2)


class DisplayPage(Gtk.ScrolledWindow):
    """Display resolution, refresh rate, scale, orientation, and Night Light page."""

    def __init__(
        self,
        *,
        signals: SignalRegistry,
        on_toast: Optional[Callable[[str], None]] = None,
    ) -> None:
        super().__init__()
        self.set_vexpand(True)
        self.set_overlay_scrolling(False)
        self._signals = signals
        self._on_toast = on_toast
        self._state: dict[str, Any] = {"serial": 0, "monitors": [], "logical_monitors": []}
        self._mon_groups: list[Gtk.Widget] = []
        self._mon_controls: list[dict[str, Any]] = []

        clamp = Adw.Clamp()
        clamp.set_maximum_size(720)
        clamp.set_tightening_threshold(520)
        self.set_child(clamp)

        self._root = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=20)
        self._root.set_valign(Gtk.Align.START)
        self._root.set_margin_top(18)
        self._root.set_margin_bottom(24)
        self._root.set_margin_start(18)
        self._root.set_margin_end(18)
        clamp.set_child(self._root)

        # Monitors container
        self._hdr_grp = Adw.PreferencesGroup(title=t("disp_grp_monitors"))
        btn_refresh = Gtk.Button(label=t("disp_refresh_btn"))
        btn_refresh.add_css_class("pill")
        btn_refresh.connect("clicked", lambda _b: self._refresh_displays_async())
        self._hdr_grp.set_header_suffix(btn_refresh)
        self._root.append(self._hdr_grp)

        self._monitors_box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=14)
        self._root.append(self._monitors_box)

        self._apply_btn = Gtk.Button(label=t("disp_apply_btn"))
        self._apply_btn.add_css_class("pill")
        self._apply_btn.set_halign(Gtk.Align.END)
        self._apply_btn.set_visible(True)
        self._apply_btn.set_sensitive(False)
        self._dirty = False
        self._syncing_controls = False
        self._apply_btn.connect("clicked", self._on_apply_clicked)
        self._root.append(self._apply_btn)

        # Night Light group
        nl_grp = Adw.PreferencesGroup(title=t("disp_nl_grp"))
        self._root.append(nl_grp)
        color_gs = open_gsettings("org.gnome.settings-daemon.plugins.color")

        nl_enable = Adw.SwitchRow(title=t("disp_nl_enable"), subtitle=t("disp_nl_enable_desc"))
        nl_sched = Adw.SwitchRow(title=t("disp_nl_sched"))
        nl_temp_row = Adw.ActionRow(title=t("disp_nl_temp"))
        nl_temp_row.set_activatable(False)

        temp_adj = Gtk.Adjustment(value=2700, lower=1700, upper=6500, step_increment=100, page_increment=300)
        temp_scale = Gtk.Scale(orientation=Gtk.Orientation.HORIZONTAL, adjustment=temp_adj, draw_value=False)
        temp_scale.set_size_request(190, -1)
        temp_scale.set_valign(Gtk.Align.CENTER)
        temp_lbl = Gtk.Label(label="2700K")
        temp_lbl.set_width_chars(6)
        temp_lbl.add_css_class("numeric")
        tbox = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=8)
        tbox.append(temp_scale)
        tbox.append(temp_lbl)
        nl_temp_row.add_suffix(tbox)

        if color_gs is not None and gsettings_has_key(color_gs, "night-light-enabled"):
            bind_switch_row(
                color_gs,
                "night-light-enabled",
                nl_enable,
                signals=signals,
                on_sync=lambda on: (nl_sched.set_sensitive(on), nl_temp_row.set_sensitive(on)),
            )
            bind_switch_row(color_gs, "night-light-schedule-automatic", nl_sched, signals=signals)
            guard = {"busy": False}

            def _sync_temp(*_a: Any) -> None:
                if guard["busy"]:
                    return
                guard["busy"] = True
                try:
                    val = int(color_gs.get_uint("night-light-temperature"))
                    temp_scale.set_value(max(1700, min(6500, val)))
                    temp_lbl.set_text(f"{val}K")
                finally:
                    guard["busy"] = False

            def _on_temp(sc: Gtk.Scale, *_a: Any) -> None:
                if guard["busy"]:
                    return
                val = int(round(sc.get_value()))
                temp_lbl.set_text(f"{val}K")
                signals.schedule_debounce(
                    "nl-temp",
                    80,
                    lambda v=val: color_gs.set_uint("night-light-temperature", v),
                )

            _sync_temp()
            temp_scale.connect("value-changed", _on_temp)
            signals.connect(color_gs, "changed::night-light-temperature", _sync_temp)
        else:
            nl_enable.set_sensitive(False)
            nl_sched.set_sensitive(False)
            nl_temp_row.set_sensitive(False)

        nl_grp.add(nl_enable)
        nl_grp.add(nl_sched)
        nl_grp.add(nl_temp_row)

        self._refresh_displays_async()

    def _notify(self, msg: str) -> None:
        if self._on_toast:
            self._on_toast(msg)

    def _refresh_displays_async(self) -> None:
        submit_bg(lambda: GLib.idle_add(self._render_monitors, get_display_state()))

    def _set_dirty(self, dirty: bool) -> None:
        self._dirty = bool(dirty)
        self._apply_btn.set_sensitive(self._dirty)
        if self._dirty:
            self._apply_btn.add_css_class("suggested-action")
        else:
            self._apply_btn.remove_css_class("suggested-action")

    def _on_control_changed(self, *_a: Any) -> None:
        if not self._syncing_controls:
            self._set_dirty(True)

    def _render_monitors(self, st: dict[str, Any]) -> bool:
        self._state = st
        child = self._monitors_box.get_first_child()
        while child is not None:
            nxt = child.get_next_sibling()
            self._monitors_box.remove(child)
            child = nxt
        self._mon_controls.clear()

        mons = st.get("monitors") or []
        if not mons:
            grp = Adw.PreferencesGroup()
            r = Adw.ActionRow(title=t("disp_none"))
            r.set_sensitive(False)
            grp.add(r)
            self._monitors_box.append(grp)
            self._apply_btn.set_visible(False)
            self._set_dirty(False)
            return False

        self._syncing_controls = True
        try:
            for mon in mons:
                grp = Adw.PreferencesGroup(title=t("disp_monitor_name", name=mon["display_name"]))
                modes = mon.get("modes") or []
                cur_mode_id = mon.get("current_mode_id", "")

                # Group modes by resolution
                res_map: dict[str, list[dict[str, Any]]] = {}
                for m in modes:
                    res_map.setdefault(m["resolution"], []).append(m)

                def _res_sort_key(res_str: str) -> tuple[int, int]:
                    try:
                        parts = res_str.split("x", 1)
                        return (int(parts[0]), int(parts[1]))
                    except (ValueError, IndexError):
                        return (0, 0)

                res_list = sorted(res_map.keys(), key=_res_sort_key, reverse=True)

                cur_mode = next((m for m in modes if m["id"] == cur_mode_id), modes[0] if modes else None)
                cur_res = cur_mode["resolution"] if cur_mode else (res_list[0] if res_list else "")

                res_row = Adw.ComboRow(title=t("disp_resolution"), model=Gtk.StringList.new(res_list or ["-"]))
                if cur_res in res_list:
                    res_row.set_selected(res_list.index(cur_res))

                rr_row = Adw.ComboRow(title=t("disp_refresh"))
                scale_row = Adw.ComboRow(title=t("disp_scale"))
                ori_row = Adw.ComboRow(
                    title=t("disp_orientation"),
                    model=Gtk.StringList.new([t("disp_ori_normal"), t("disp_ori_left"), t("disp_ori_right"), t("disp_ori_flipped")]),
                )
                cur_t = int(mon.get("transform", 0))
                ori_row.set_selected(TRANSFORM_VALUES.index(cur_t) if cur_t in TRANSFORM_VALUES else 0)

                state_ref: dict[str, Any] = {"modes_for_res": [], "scales_for_mode": [1.0]}

                def _sync_scales_for_rate(*_a: Any, rr_c=rr_row, sc_c=scale_row, sref=state_ref, init_sc=mon.get("scale", 1.0)) -> None:
                    was_syncing = self._syncing_controls
                    self._syncing_controls = True
                    try:
                        m_list = sref["modes_for_res"]
                        m_idx = int(rr_c.get_selected())
                        chosen_m = m_list[m_idx] if 0 <= m_idx < len(m_list) else None
                        prev_scales = sref.get("scales_for_mode") or [1.0]
                        prev_idx = int(sc_c.get_selected())
                        target_sc = (
                            prev_scales[prev_idx]
                            if (not was_syncing and 0 <= prev_idx < len(prev_scales))
                            else float(init_sc)
                        )
                        scales = chosen_m["scales"] if chosen_m else [1.0]
                        sref["scales_for_mode"] = scales
                        sc_labels = [f"{int(round(s * 100))}%" for s in scales]
                        sc_c.set_model(Gtk.StringList.new(sc_labels))
                        sc_idx = min(range(len(scales)), key=lambda j: abs(scales[j] - target_sc)) if scales else 0
                        sc_c.set_selected(sc_idx)
                    finally:
                        self._syncing_controls = was_syncing
                    if not was_syncing:
                        self._set_dirty(True)

                def _sync_rates_and_scales(*_a: Any, rm=res_map, rl=res_list, rr_c=rr_row, rc=res_row, sref=state_ref, init_id=cur_mode_id, sync_sc=_sync_scales_for_rate) -> None:
                    was_syncing = self._syncing_controls
                    self._syncing_controls = True
                    try:
                        sel_i = int(rc.get_selected())
                        sel_res = rl[sel_i] if 0 <= sel_i < len(rl) else ""
                        m_list = sorted(rm.get(sel_res, []), key=lambda x: -x["refresh"])
                        sref["modes_for_res"] = m_list
                        rr_labels = [f"{m['refresh']:.2f} Hz" for m in m_list] or ["-"]
                        rr_c.set_model(Gtk.StringList.new(rr_labels))
                        m_idx = next((idx for idx, m in enumerate(m_list) if m["id"] == init_id), 0)
                        rr_c.set_selected(m_idx)
                        sync_sc()
                    finally:
                        self._syncing_controls = was_syncing
                    if not was_syncing:
                        self._set_dirty(True)

                _sync_rates_and_scales()
                res_row.connect("notify::selected", _sync_rates_and_scales)
                rr_row.connect("notify::selected", _sync_scales_for_rate)
                scale_row.connect("notify::selected", self._on_control_changed)
                ori_row.connect("notify::selected", self._on_control_changed)

                grp.add(res_row)
                grp.add(rr_row)
                grp.add(scale_row)
                grp.add(ori_row)
                self._monitors_box.append(grp)
                self._mon_controls.append({
                    "mon": mon,
                    "state_ref": state_ref,
                    "rr_row": rr_row,
                    "scale_row": scale_row,
                    "ori_row": ori_row,
                })
        finally:
            self._syncing_controls = False

        self._apply_btn.set_visible(True)
        self._set_dirty(False)
        return False

    def _on_apply_clicked(self, _btn: Gtk.Button) -> None:
        updated: list[dict[str, Any]] = []
        for ctrl in self._mon_controls:
            mon = dict(ctrl["mon"])
            m_list = ctrl["state_ref"]["modes_for_res"]
            rr_i = int(ctrl["rr_row"].get_selected())
            if 0 <= rr_i < len(m_list):
                mon["selected_mode_id"] = m_list[rr_i]["id"]
            scales = ctrl["state_ref"]["scales_for_mode"]
            sc_i = int(ctrl["scale_row"].get_selected())
            if 0 <= sc_i < len(scales):
                mon["selected_scale"] = scales[sc_i]
            ori_i = int(ctrl["ori_row"].get_selected())
            mon["selected_transform"] = TRANSFORM_VALUES[ori_i] if 0 <= ori_i < len(TRANSFORM_VALUES) else 0
            updated.append(mon)

        serial = int(self._state.get("serial") or 0)

        def _worker() -> None:
            ok, err = apply_display_config(serial, updated)

            def _done() -> bool:
                if ok:
                    self._notify(t("disp_applied"))
                    self._refresh_displays_async()
                else:
                    self._notify(f"{t('disp_failed')}: {err}" if err else t("disp_failed"))
                return False

            GLib.idle_add(_done)

        threading.Thread(target=_worker, daemon=True).start()
