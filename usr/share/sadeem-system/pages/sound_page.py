# -*- coding: utf-8 -*-
"""Sound settings page: Output/Input devices, volume, balance, over-amplification, per-app streams, alerts."""

from __future__ import annotations

import threading
from typing import Any, Callable, Optional

import gi

gi.require_version("Gtk", "4.0")
gi.require_version("Adw", "1")
from gi.repository import Adw, GLib, Gtk

from backends.sound_backend import (
    get_default_sink_and_source,
    has_pactl,
    list_app_streams,
    list_cards,
    list_sinks,
    list_sources,
    play_speaker_test_channel,
    set_app_stream_volume,
    set_card_profile,
    set_default_sink,
    set_default_source,
    set_sink_mute,
    set_sink_volume_and_balance,
    set_source_mute,
    set_source_volume,
)
from i18n import t
from utils import SignalRegistry, bind_switch_row, gsettings_has_key, open_gsettings, submit_bg


class SoundPage(Gtk.ScrolledWindow):
    """Full Audio Output, Input, Per-App Streams, Over-Amplification, and Alerts page."""

    def __init__(self, *, signals: SignalRegistry, on_toast: Optional[Callable[[str], None]] = None) -> None:
        super().__init__()
        self.set_vexpand(True)
        self.set_overlay_scrolling(False)
        self._signals = signals
        self._on_toast = on_toast
        self._syncing = False
        self._sinks: list[dict[str, Any]] = []
        self._sources: list[dict[str, Any]] = []
        self._cards: dict[str, dict[str, Any]] = {}
        self._cur_profiles: list[dict[str, Any]] = []
        self._cur_card_name: str = ""
        self._unclamped_out_vol: Optional[int] = None
        self._app_rows: list[Gtk.Widget] = []
        self._app_adjs: list[Gtk.Adjustment] = []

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

        snd_gs = open_gsettings("org.gnome.desktop.sound")
        max_vol = 150.0 if (snd_gs is not None and gsettings_has_key(snd_gs, "allow-volume-above-100-percent") and snd_gs.get_boolean("allow-volume-above-100-percent")) else 100.0

        # 1. Output
        out_grp = Adw.PreferencesGroup(title=t("snd_out_grp"))
        root.append(out_grp)

        self._out_combo = Adw.ComboRow(title=t("snd_out_device"))
        self._out_combo.connect("notify::selected", self._on_out_device_changed)
        out_grp.add(self._out_combo)

        self._profile_combo = Adw.ComboRow(title=t("snd_profile_title"), subtitle=t("snd_profile_desc"))
        self._profile_combo.connect("notify::selected", self._on_profile_changed)
        self._profile_combo.set_visible(False)
        out_grp.add(self._profile_combo)

        test_row = Adw.ActionRow(title=t("snd_test_title"), subtitle=t("snd_test_desc"))
        test_box = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=8)
        test_box.set_direction(Gtk.TextDirection.LTR)
        test_box.set_valign(Gtk.Align.CENTER)
        b_tl = Gtk.Button(label=t("snd_test_left"))
        b_tl.add_css_class("pill")
        b_tl.connect("clicked", lambda _b: play_speaker_test_channel("left"))
        b_tr = Gtk.Button(label=t("snd_test_right"))
        b_tr.add_css_class("pill")
        b_tr.connect("clicked", lambda _b: play_speaker_test_channel("right"))
        test_box.append(b_tl)
        test_box.append(b_tr)
        test_row.add_suffix(test_box)
        out_grp.add(test_row)

        self._out_adj = Gtk.Adjustment(value=50, lower=0, upper=max_vol, step_increment=2, page_increment=10)
        self._out_scale = Gtk.Scale(orientation=Gtk.Orientation.HORIZONTAL, adjustment=self._out_adj, draw_value=False)
        self._out_scale.set_size_request(190, -1)
        self._out_scale.set_valign(Gtk.Align.CENTER)
        self._out_lbl = Gtk.Label(label="50%")
        self._out_lbl.set_width_chars(5)
        self._out_lbl.add_css_class("numeric")
        out_vol_row = Adw.ActionRow(title=t("snd_out_vol"))
        out_vol_row.set_activatable(False)
        vb = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=8)
        vb.append(self._out_scale)
        vb.append(self._out_lbl)
        out_vol_row.add_suffix(vb)
        self._out_scale.connect("value-changed", self._on_out_volume_changed)
        out_grp.add(out_vol_row)

        self._out_mute_row = Adw.SwitchRow(title=t("snd_out_mute"))
        self._out_mute_row.connect("notify::active", self._on_out_mute_toggled)
        out_grp.add(self._out_mute_row)

        self._bal_adj = Gtk.Adjustment(value=0.0, lower=-1.0, upper=1.0, step_increment=0.1, page_increment=0.25)
        self._bal_scale = Gtk.Scale(orientation=Gtk.Orientation.HORIZONTAL, adjustment=self._bal_adj, draw_value=False)
        self._bal_scale.set_direction(Gtk.TextDirection.LTR)
        self._bal_scale.set_size_request(190, -1)
        self._bal_scale.set_valign(Gtk.Align.CENTER)
        self._bal_scale.add_mark(0.0, Gtk.PositionType.BOTTOM, None)
        self._bal_scale.connect("value-changed", self._on_out_balance_changed)
        bal_row = Adw.ActionRow(title=t("snd_out_balance"))
        bal_row.set_activatable(False)
        bal_box = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=6)
        bal_box.set_direction(Gtk.TextDirection.LTR)
        bal_box.append(Gtk.Label(label=t("snd_balance_left")))
        bal_box.append(self._bal_scale)
        bal_box.append(Gtk.Label(label=t("snd_balance_right")))
        bal_row.add_suffix(bal_box)
        out_grp.add(bal_row)

        overamp_row = Adw.SwitchRow(title=t("snd_overamp"), subtitle=t("snd_overamp_desc"))
        if snd_gs is not None and gsettings_has_key(snd_gs, "allow-volume-above-100-percent"):
            bind_switch_row(
                snd_gs,
                "allow-volume-above-100-percent",
                overamp_row,
                signals=signals,
                on_sync=lambda enabled: self._set_overamp_upper(150.0 if enabled else 100.0),
            )
        else:
            overamp_row.set_sensitive(False)
        out_grp.add(overamp_row)

        # 2. Input
        in_grp = Adw.PreferencesGroup(title=t("snd_in_grp"))
        root.append(in_grp)

        self._in_combo = Adw.ComboRow(title=t("snd_in_device"))
        self._in_combo.connect("notify::selected", self._on_in_device_changed)
        in_grp.add(self._in_combo)

        self._in_adj = Gtk.Adjustment(value=50, lower=0, upper=100, step_increment=2, page_increment=10)
        self._in_scale = Gtk.Scale(orientation=Gtk.Orientation.HORIZONTAL, adjustment=self._in_adj, draw_value=False)
        self._in_scale.set_size_request(190, -1)
        self._in_scale.set_valign(Gtk.Align.CENTER)
        self._in_lbl = Gtk.Label(label="50%")
        self._in_lbl.set_width_chars(5)
        self._in_lbl.add_css_class("numeric")
        in_vol_row = Adw.ActionRow(title=t("snd_in_vol"))
        in_vol_row.set_activatable(False)
        ivb = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=8)
        ivb.append(self._in_scale)
        ivb.append(self._in_lbl)
        in_vol_row.add_suffix(ivb)
        self._in_scale.connect("value-changed", self._on_in_volume_changed)
        in_grp.add(in_vol_row)

        self._in_mute_row = Adw.SwitchRow(title=t("snd_in_mute"))
        self._in_mute_row.connect("notify::active", self._on_in_mute_toggled)
        in_grp.add(self._in_mute_row)

        # 3. Active App Streams
        self._apps_grp = Adw.PreferencesGroup(title=t("snd_apps_grp"))
        root.append(self._apps_grp)

        # 4. Alert Sounds
        alert_grp = Adw.PreferencesGroup(title=t("snd_alerts_grp"))
        root.append(alert_grp)
        alert_row = Adw.SwitchRow(title=t("snd_alerts_enable"))
        if snd_gs is not None and gsettings_has_key(snd_gs, "event-sounds"):
            bind_switch_row(snd_gs, "event-sounds", alert_row, signals=signals)
        else:
            alert_row.set_sensitive(False)
        alert_grp.add(alert_row)

        if has_pactl():
            self._refresh_async()

    def _refresh_async(self) -> None:
        def _worker() -> None:
            def_sink, def_src = get_default_sink_and_source()
            sinks = list_sinks()
            sources = list_sources()
            cards = list_cards()
            streams = list_app_streams()
            GLib.idle_add(self._apply_audio_state, def_sink, def_src, sinks, sources, cards, streams)

        submit_bg(_worker)

    def _apply_audio_state(
        self,
        def_sink: str,
        def_src: str,
        sinks: list[dict[str, Any]],
        sources: list[dict[str, Any]],
        cards: dict[str, dict[str, Any]],
        streams: list[dict[str, Any]],
    ) -> bool:
        self._sinks = sinks
        self._sources = sources
        self._cards = cards
        self._syncing = True
        try:
            sink_labels = [s.get("description") or s["name"] for s in sinks] or ["-"]
            self._out_combo.set_model(Gtk.StringList.new(sink_labels))
            s_idx = next((i for i, s in enumerate(sinks) if s["name"] == def_sink), 0)
            if sinks:
                self._out_combo.set_selected(s_idx)
                cur = sinks[s_idx]
                self._unclamped_out_vol = int(cur["volume"])
                self._out_scale.set_value(min(self._out_adj.get_upper(), cur["volume"]))
                self._out_lbl.set_text(f"{cur['volume']}%")
                self._out_mute_row.set_active(bool(cur["mute"]))
                self._bal_scale.set_value(float(cur["balance"]))
                self._sync_profile_dropdown(cur.get("card_name", ""))

            src_labels = [s.get("description") or s["name"] for s in sources] or ["-"]
            self._in_combo.set_model(Gtk.StringList.new(src_labels))
            i_idx = next((i for i, s in enumerate(sources) if s["name"] == def_src), 0)
            if sources:
                self._in_combo.set_selected(i_idx)
                cur_in = sources[i_idx]
                self._in_scale.set_value(min(100, cur_in["volume"]))
                self._in_lbl.set_text(f"{cur_in['volume']}%")
                self._in_mute_row.set_active(bool(cur_in["mute"]))
        finally:
            self._syncing = False

        for w in self._app_rows:
            self._apps_grp.remove(w)
        self._app_rows.clear()
        self._app_adjs.clear()
        if not streams:
            empty = Adw.ActionRow(title=t("snd_apps_empty"))
            empty.set_sensitive(False)
            self._apps_grp.add(empty)
            self._app_rows.append(empty)
        else:
            app_upper = float(self._out_adj.get_upper())
            for st in streams:
                r = Adw.ActionRow(title=st["name"] or f"Stream #{st['index']}")
                r.set_activatable(False)
                adj = Gtk.Adjustment(value=min(app_upper, float(st["volume"])), lower=0, upper=app_upper, step_increment=2, page_increment=10)
                self._app_adjs.append(adj)
                sc = Gtk.Scale(orientation=Gtk.Orientation.HORIZONTAL, adjustment=adj, draw_value=False)
                sc.set_size_request(150, -1)
                sc.set_valign(Gtk.Align.CENTER)
                lbl = Gtk.Label(label=f"{st['volume']}%")
                lbl.set_width_chars(5)
                lbl.add_css_class("numeric")
                bx = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=8)
                bx.append(sc)
                bx.append(lbl)
                r.add_suffix(bx)

                def _on_app_vol(scale: Gtk.Scale, sid: str = st["index"], l: Gtk.Label = lbl) -> None:
                    v = int(round(scale.get_value()))
                    l.set_text(f"{v}%")
                    self._signals.schedule_debounce(f"app-vol-{sid}", 60, lambda: self._run_bg(lambda: set_app_stream_volume(sid, v)))

                sc.connect("value-changed", _on_app_vol)
                self._apps_grp.add(r)
                self._app_rows.append(r)
        return False

    def _run_bg(self, fn: Callable[[], Any]) -> None:
        threading.Thread(target=fn, daemon=True).start()

    def _sync_profile_dropdown(self, card_name: str) -> None:
        card = self._cards.get(card_name) if card_name else None
        if not card:
            self._cur_card_name = ""
            self._cur_profiles = []
            self._profile_combo.set_visible(False)
            return
        active = card.get("active_profile", "")
        profs = [
            p for p in card.get("profiles", [])
            if p.get("available") and (p["name"] != "off" or p["name"] == active)
        ]
        if len(profs) <= 1:
            self._cur_card_name = ""
            self._cur_profiles = []
            self._profile_combo.set_visible(False)
            return
        self._cur_card_name = card_name
        self._cur_profiles = profs
        self._profile_combo.set_model(Gtk.StringList.new([p["label"] for p in profs]))
        p_idx = next((i for i, p in enumerate(profs) if p["name"] == active), 0)
        self._profile_combo.set_selected(p_idx)
        self._profile_combo.set_visible(True)

    def _on_profile_changed(self, combo: Adw.ComboRow, _pspec: Any) -> None:
        if self._syncing or not self._cur_card_name:
            return
        idx = int(combo.get_selected())
        if 0 <= idx < len(self._cur_profiles):
            prof_key = self._cur_profiles[idx]["name"]
            card_nm = self._cur_card_name
            self._run_bg(lambda: (set_card_profile(card_nm, prof_key), GLib.idle_add(lambda: (self._refresh_async(), False)[1])))

    def _current_sink_name(self) -> Optional[str]:
        idx = int(self._out_combo.get_selected())
        return self._sinks[idx]["name"] if 0 <= idx < len(self._sinks) else None

    def _current_source_name(self) -> Optional[str]:
        idx = int(self._in_combo.get_selected())
        return self._sources[idx]["name"] if 0 <= idx < len(self._sources) else None

    def _on_out_device_changed(self, *_args: Any) -> None:
        if self._syncing:
            return
        name = self._current_sink_name()
        if name:
            self._run_bg(lambda: (set_default_sink(name), GLib.idle_add(lambda: (self._refresh_async(), False)[1])))

    def _set_overamp_upper(self, upper: float) -> None:
        self._out_adj.set_upper(upper)
        for adj in self._app_adjs:
            adj.set_upper(upper)

    def _on_out_volume_changed(self, *_args: Any) -> None:
        if self._syncing:
            return
        name = self._current_sink_name()
        if not name:
            return
        vol = int(round(self._out_scale.get_value()))
        self._unclamped_out_vol = vol
        bal = float(self._bal_scale.get_value())
        self._out_lbl.set_text(f"{vol}%")
        self._signals.schedule_debounce(
            "out-vol",
            50,
            lambda n=name, v=vol, b=bal: self._run_bg(lambda: set_sink_volume_and_balance(n, v, b)),
        )

    def _on_out_balance_changed(self, *_args: Any) -> None:
        if self._syncing:
            return
        name = self._current_sink_name()
        if not name:
            return
        vol = self._unclamped_out_vol if self._unclamped_out_vol is not None else int(round(self._out_scale.get_value()))
        bal = float(self._bal_scale.get_value())
        self._signals.schedule_debounce(
            "out-vol",
            50,
            lambda n=name, v=vol, b=bal: self._run_bg(lambda: set_sink_volume_and_balance(n, v, b)),
        )

    def _on_out_mute_toggled(self, sw: Adw.SwitchRow, _pspec: Any) -> None:
        if self._syncing:
            return
        name = self._current_sink_name()
        if name:
            muted = bool(sw.get_active())
            self._run_bg(lambda: set_sink_mute(name, muted))

    def _on_in_device_changed(self, *_args: Any) -> None:
        if self._syncing:
            return
        name = self._current_source_name()
        if name:
            self._run_bg(lambda: (set_default_source(name), GLib.idle_add(lambda: (self._refresh_async(), False)[1])))

    def _on_in_volume_changed(self, *_args: Any) -> None:
        if self._syncing:
            return
        name = self._current_source_name()
        if not name:
            return
        vol = int(round(self._in_scale.get_value()))
        self._in_lbl.set_text(f"{vol}%")
        self._signals.schedule_debounce(
            "in-vol",
            50,
            lambda n=name, v=vol: self._run_bg(lambda: set_source_volume(n, v)),
        )

    def _on_in_mute_toggled(self, sw: Adw.SwitchRow, _pspec: Any) -> None:
        if self._syncing:
            return
        name = self._current_source_name()
        if name:
            muted = bool(sw.get_active())
            self._run_bg(lambda: set_source_mute(name, muted))
