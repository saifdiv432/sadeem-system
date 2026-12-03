# -*- coding: utf-8 -*-
"""Structured Phase 2/3 readiness page with deep-link launcher to classic GNOME panels."""

from __future__ import annotations

import shutil
from typing import Callable, Optional

import gi

gi.require_version("Gtk", "4.0")
gi.require_version("Adw", "1")
from gi.repository import Adw, Gtk

from i18n import t
from utils import build_page_header, launch_detached, safe_icon


def build_placeholder_page(
    *,
    tab_id: str,
    icon_names: list[str],
    title_key: str,
    desc_key: str,
    gnome_panel: str,
    on_toast: Optional[Callable[[str], None]] = None,
) -> Gtk.ScrolledWindow:
    """Create a clean structured readiness page for Phase 2/3 panels."""
    scrolled = Gtk.ScrolledWindow()
    scrolled.set_vexpand(True)
    scrolled.set_overlay_scrolling(False)

    clamp = Adw.Clamp()
    clamp.set_maximum_size(820)
    clamp.set_tightening_threshold(560)
    scrolled.set_child(clamp)

    root = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=18)
    root.set_valign(Gtk.Align.START)
    root.set_margin_top(20)
    root.set_margin_bottom(24)
    root.set_margin_start(20)
    root.set_margin_end(20)
    clamp.set_child(root)

    root.append(build_page_header(icon_names, t(title_key), t(desc_key)))

    grp = Adw.PreferencesGroup()
    badge_row = Adw.ActionRow(
        title=t(title_key),
        subtitle=t("placeholder_desc"),
    )
    badge = Gtk.Label(label=t("placeholder_badge"))
    badge.add_css_class("sadeem-pill-badge")
    badge.set_valign(Gtk.Align.CENTER)
    badge_row.add_suffix(badge)
    grp.add(badge_row)

    launch_row = Adw.ActionRow(
        title=t("placeholder_open_gnome"),
        subtitle=f"gnome-control-center {gnome_panel}",
    )
    btn = Gtk.Button(label=t("btn_open_settings"))
    btn.add_css_class("suggested-action")
    btn.add_css_class("pill")
    btn.set_valign(Gtk.Align.CENTER)

    def _on_open(_b: Gtk.Button) -> None:
        if shutil.which("gnome-control-center") and launch_detached(["gnome-control-center", gnome_panel]):
            return
        if on_toast is not None:
            on_toast(t("placeholder_open_missing"))

    btn.connect("clicked", _on_open)
    launch_row.add_suffix(btn)
    grp.add(launch_row)
    root.append(grp)
    return scrolled
