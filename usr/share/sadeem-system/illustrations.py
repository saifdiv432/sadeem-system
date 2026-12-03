# -*- coding: utf-8 -*-
"""Lightweight theme-adaptive vector illustrations rendered via Gtk.DrawingArea + Cairo."""

from __future__ import annotations

import math
from typing import Callable

import cairo
import gi

gi.require_version("Gtk", "4.0")
gi.require_version("Adw", "1")
from gi.repository import Adw, Gtk

from backends.theme_backend import detect_current_color, hex_to_rgb


def _rounded_rect(cr: cairo.Context, x: float, y: float, w: float, h: float, r: float) -> None:
    r = min(r, w / 2.0, h / 2.0)
    cr.new_sub_path()
    cr.arc(x + w - r, y + r, r, -math.pi / 2.0, 0.0)
    cr.arc(x + w - r, y + h - r, r, 0.0, math.pi / 2.0)
    cr.arc(x + r, y + h - r, r, math.pi / 2.0, math.pi)
    cr.arc(x + r, y + r, r, math.pi, 3.0 * math.pi / 2.0)
    cr.close_path()


def _theme_palette() -> tuple[bool, tuple[float, float, float]]:
    sm = Adw.StyleManager.get_default()
    is_dark = bool(sm.get_dark()) if sm is not None else True
    try:
        acc = hex_to_rgb(detect_current_color())
    except Exception:
        acc = (0.48, 0.11, 0.20)
    return is_dark, acc


def _draw_theme_card(cr: cairo.Context, w: float, h: float, variant: str) -> None:
    _is_sys_dark, acc = _theme_palette()
    dark_card = variant == "dark"
    bg = (0.14, 0.14, 0.17) if dark_card else (0.93, 0.94, 0.96)
    win = (0.22, 0.22, 0.26) if dark_card else (1.0, 1.0, 1.0)
    fg = (0.88, 0.88, 0.92) if dark_card else (0.20, 0.22, 0.25)

    # Wallpaper canvas
    _rounded_rect(cr, 4, 4, w - 8, h - 8, 12)
    cr.set_source_rgb(*bg)
    cr.fill()
    # Accent glow strip
    _rounded_rect(cr, 10, 10, w - 20, 10, 5)
    cr.set_source_rgba(acc[0], acc[1], acc[2], 0.85)
    cr.fill()
    # Mini window
    _rounded_rect(cr, 20, 28, w - 40, h - 46, 8)
    cr.set_source_rgb(*win)
    cr.fill_preserve()
    cr.set_source_rgba(fg[0], fg[1], fg[2], 0.20)
    cr.set_line_width(1.2)
    cr.stroke()
    # Title dots + mini controls
    cr.set_source_rgba(acc[0], acc[1], acc[2], 0.95)
    _rounded_rect(cr, 28, 36, 36, 7, 3.5)
    cr.fill()
    _rounded_rect(cr, 28, 50, w - 72, 6, 3)
    cr.set_source_rgba(fg[0], fg[1], fg[2], 0.28)
    cr.fill()


def _draw_hot_corner(cr: cairo.Context, w: float, h: float, _variant: str) -> None:
    dark, acc = _theme_palette()
    bg = (0.16, 0.17, 0.20) if dark else (0.91, 0.92, 0.95)
    _rounded_rect(cr, 4, 4, w - 8, h - 8, 10)
    cr.set_source_rgb(*bg)
    cr.fill()
    # Highlighted top-left corner ripple
    cr.save()
    _rounded_rect(cr, 4, 4, w - 8, h - 8, 10)
    cr.clip()
    cr.arc(8, 8, 30, 0, 2 * math.pi)
    cr.set_source_rgba(acc[0], acc[1], acc[2], 0.35)
    cr.fill()
    cr.arc(8, 8, 15, 0, 2 * math.pi)
    cr.set_source_rgba(acc[0], acc[1], acc[2], 0.85)
    cr.fill()
    cr.restore()
    # Overview mini window grid in center
    _rounded_rect(cr, w * 0.28, h * 0.34, w * 0.22, h * 0.34, 5)
    cr.set_source_rgba(1, 1, 1, 0.28 if dark else 0.75)
    cr.fill()
    _rounded_rect(cr, w * 0.54, h * 0.34, w * 0.22, h * 0.34, 5)
    cr.fill()


def _draw_edge_tiling(cr: cairo.Context, w: float, h: float, _variant: str) -> None:
    dark, acc = _theme_palette()
    bg = (0.16, 0.17, 0.20) if dark else (0.91, 0.92, 0.95)
    _rounded_rect(cr, 4, 4, w - 8, h - 8, 10)
    cr.set_source_rgb(*bg)
    cr.fill()
    # Left snapped half window
    _rounded_rect(cr, 10, 12, (w - 24) / 2.0, h - 24, 6)
    cr.set_source_rgba(acc[0], acc[1], acc[2], 0.32)
    cr.fill_preserve()
    cr.set_source_rgb(*acc)
    cr.set_line_width(1.8)
    cr.stroke()
    # Right snapped half window
    _rounded_rect(cr, w / 2.0 + 2, 12, (w - 24) / 2.0, h - 24, 6)
    cr.set_source_rgba(1, 1, 1, 0.22 if dark else 0.72)
    cr.fill()


def _draw_workspaces_monitors(cr: cairo.Context, w: float, h: float, variant: str) -> None:
    dark, acc = _theme_palette()
    box_bg = (0.17, 0.18, 0.21) if dark else (0.90, 0.92, 0.95)
    mw = (w - 26) / 2.0
    mh = h - 24
    # Primary monitor
    _rounded_rect(cr, 8, 10, mw, mh, 7)
    cr.set_source_rgb(*box_bg)
    cr.fill()
    _rounded_rect(cr, 14, 16, mw - 12, mh - 12, 5)
    cr.set_source_rgba(acc[0], acc[1], acc[2], 0.85)
    cr.fill()
    # Secondary monitor
    _rounded_rect(cr, 18 + mw, 10, mw, mh, 7)
    cr.set_source_rgb(*box_bg)
    cr.fill()
    _rounded_rect(cr, 24 + mw, 16, mw - 12, mh - 12, 5)
    if variant == "all":
        cr.set_source_rgba(acc[0], acc[1], acc[2], 0.85)
    else:
        cr.set_source_rgba(0.5, 0.5, 0.55, 0.35)
    cr.fill()


def _draw_touchpad_action(cr: cairo.Context, w: float, h: float, variant: str) -> None:
    dark, acc = _theme_palette()
    pad_bg = (0.18, 0.19, 0.22) if dark else (0.89, 0.90, 0.94)
    fg = (0.85, 0.87, 0.90) if dark else (0.25, 0.27, 0.30)

    _rounded_rect(cr, 6, 6, w - 12, h - 12, 10)
    cr.set_source_rgb(*pad_bg)
    cr.fill_preserve()
    cr.set_source_rgba(fg[0], fg[1], fg[2], 0.22)
    cr.set_line_width(1.2)
    cr.stroke()

    if variant in ("natural", "traditional"):
        # Vertical scroll bar + arrow direction
        _rounded_rect(cr, w * 0.22, 16, w * 0.56, h - 32, 6)
        cr.set_source_rgba(fg[0], fg[1], fg[2], 0.14)
        cr.fill()
        cr.set_source_rgb(*acc)
        cx = w * 0.5
        if variant == "natural":
            # Content moves up with fingers moving up
            cr.move_to(cx, h * 0.28)
            cr.line_to(cx - 10, h * 0.48)
            cr.line_to(cx + 10, h * 0.48)
        else:
            # Scrollbar / view downward
            cr.move_to(cx, h * 0.72)
            cr.line_to(cx - 10, h * 0.52)
            cr.line_to(cx + 10, h * 0.52)
        cr.close_path()
        cr.fill()
    elif variant == "tap":
        cr.arc(w * 0.5, h * 0.5, 16, 0, 2 * math.pi)
        cr.set_source_rgba(acc[0], acc[1], acc[2], 0.30)
        cr.fill()
        cr.arc(w * 0.5, h * 0.5, 8, 0, 2 * math.pi)
        cr.set_source_rgb(*acc)
        cr.fill()
    elif variant == "secondary_fingers":
        for dx in (-11, 11):
            cr.arc(w * 0.5 + dx, h * 0.5, 7, 0, 2 * math.pi)
            cr.set_source_rgb(*acc)
            cr.fill()
    elif variant == "secondary_areas":
        # Bottom-right click corner highlighted
        _rounded_rect(cr, w * 0.52, h * 0.62, w * 0.40 - 6, h * 0.30, 5)
        cr.set_source_rgb(*acc)
        cr.fill()
    elif variant == "scroll_two":
        for dx in (-9, 9):
            _rounded_rect(cr, w * 0.5 + dx - 4, h * 0.26, 8, h * 0.48, 4)
            cr.set_source_rgb(*acc)
            cr.fill()
    elif variant == "scroll_edge":
        _rounded_rect(cr, w - 22, 14, 8, h - 28, 4)
        cr.set_source_rgb(*acc)
        cr.fill()


_RENDERERS: dict[str, Callable[[cairo.Context, float, float, str], None]] = {
    "theme_dark": lambda cr, w, h, _v: _draw_theme_card(cr, w, h, "dark"),
    "theme_light": lambda cr, w, h, _v: _draw_theme_card(cr, w, h, "light"),
    "hot_corner": _draw_hot_corner,
    "edge_tiling": _draw_edge_tiling,
    "ws_primary": lambda cr, w, h, _v: _draw_workspaces_monitors(cr, w, h, "primary"),
    "ws_all": lambda cr, w, h, _v: _draw_workspaces_monitors(cr, w, h, "all"),
    "scroll_natural": lambda cr, w, h, _v: _draw_touchpad_action(cr, w, h, "natural"),
    "scroll_traditional": lambda cr, w, h, _v: _draw_touchpad_action(cr, w, h, "traditional"),
    "tap": lambda cr, w, h, _v: _draw_touchpad_action(cr, w, h, "tap"),
    "secondary_fingers": lambda cr, w, h, _v: _draw_touchpad_action(cr, w, h, "secondary_fingers"),
    "secondary_areas": lambda cr, w, h, _v: _draw_touchpad_action(cr, w, h, "secondary_areas"),
    "scroll_two": lambda cr, w, h, _v: _draw_touchpad_action(cr, w, h, "scroll_two"),
    "scroll_edge": lambda cr, w, h, _v: _draw_touchpad_action(cr, w, h, "scroll_edge"),
}


def build_illustration_widget(kind: str, width: int = 160, height: int = 92) -> Gtk.DrawingArea:
    """Create a crisp Cairo Gtk.DrawingArea illustration for UI cards."""
    area = Gtk.DrawingArea()
    area.set_content_width(width)
    area.set_content_height(height)
    area.set_halign(Gtk.Align.CENTER)
    area.set_valign(Gtk.Align.CENTER)
    draw_fn = _RENDERERS.get(kind, _draw_edge_tiling)

    def _on_draw(_da: Gtk.DrawingArea, cr: cairo.Context, w: int, h: int) -> None:
        draw_fn(cr, float(w), float(h), kind)

    area.set_draw_func(_on_draw)
    sm = Adw.StyleManager.get_default()
    if sm is not None:
        sm.connect("notify::dark", lambda *_a: area.queue_draw())
    return area


def build_visual_option_button(
    kind: str,
    label: str,
    on_select: Callable[[], None],
    *,
    width: int = 168,
    height: int = 92,
) -> tuple[Gtk.Button, Gtk.DrawingArea]:
    """Create an interactive visual card button pairing a Cairo illustration with a label."""
    btn = Gtk.Button()
    btn.add_css_class("flat")
    btn.add_css_class("sadeem-visual-card")
    btn.set_hexpand(True)

    box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=8)
    box.set_margin_top(8)
    box.set_margin_bottom(8)
    box.set_margin_start(8)
    box.set_margin_end(8)

    art = build_illustration_widget(kind, width=width, height=height)
    lbl = Gtk.Label(label=label)
    lbl.add_css_class("heading")
    lbl.set_wrap(True)
    lbl.set_justify(Gtk.Justification.CENTER)

    box.append(art)
    box.append(lbl)
    btn.set_child(box)
    btn.connect("clicked", lambda _b: on_select())
    return btn, art
