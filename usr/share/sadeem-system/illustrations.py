# -*- coding: utf-8 -*-
"""High-definition theme-adaptive SVG illustrations with smooth hover animations."""

from __future__ import annotations

import math
from typing import Any, Callable

import gi

gi.require_version("Gdk", "4.0")
gi.require_version("Gtk", "4.0")
gi.require_version("Adw", "1")
from gi.repository import Adw, Gdk, GLib, Gtk

from backends.theme_backend import detect_current_color
from i18n import is_rtl


def _is_ui_rtl() -> bool:
    try:
        if Gtk.Widget.get_default_direction() == Gtk.TextDirection.RTL:
            return True
        if Gtk.Widget.get_default_direction() == Gtk.TextDirection.LTR:
            return is_rtl()
    except Exception:
        pass
    return is_rtl()

# Explicit pointer cursor & finger shapes built cleanly in SVG coordinates (viewBox 0 0 180 104)
_CURSOR_SVG = (
    '<path d="M0,0 L0,14 L4,11 L7,17 L9.5,15.8 L6.6,9.8 L11.5,9.5 Z" '
    'fill="#ffffff" stroke="#14141a" stroke-width="1.2" stroke-linejoin="round"/>'
)


def _palette() -> tuple[bool, str]:
    sm = Adw.StyleManager.get_default()
    is_dark = bool(sm.get_dark()) if sm is not None else True
    try:
        acc = detect_current_color() or "#7a1c33"
    except Exception:
        acc = "#7a1c33"
    if not acc.startswith("#") or len(acc) != 7:
        acc = "#7a1c33"
    return is_dark, acc


def _ease_wave(phase: float) -> float:
    """Smooth 0 -> 1 -> 0 sine ease for gentle continuous hover animation."""
    return 0.5 - 0.5 * math.cos(2.0 * math.pi * max(0.0, min(1.0, phase)))


def _svg_wrap(inner: str, *, dark: bool, defs: str = "") -> str:
    return (
        '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 180 104">'
        f"<defs>{defs}</defs>"
        f"{inner}"
        "</svg>"
    )


def _svg_theme_card(phase: float, dark_sys: bool, acc: str, variant: str) -> str:
    dark_card = variant == "dark"
    t = _ease_wave(phase)
    bg1 = "#191a22" if dark_card else "#ebedf3"
    bg2 = "#232532" if dark_card else "#dfe3ed"
    win = "#2b2d3a" if dark_card else "#ffffff"
    hdr = "#323445" if dark_card else "#f3f4f8"
    stroke = "rgba(255,255,255,0.14)" if dark_card else "rgba(20,24,36,0.12)"
    muted = "rgba(255,255,255,0.22)" if dark_card else "rgba(30,34,48,0.16)"
    fg = "#f2f3f8" if dark_card else "#202430"

    wx = 24.0 + 4.0 * t
    wy = 22.0 - 2.0 * t
    defs = (
        f'<linearGradient id="wp" x1="0" y1="0" x2="1" y2="1">'
        f'<stop offset="0%" stop-color="{bg1}"/>'
        f'<stop offset="65%" stop-color="{bg2}"/>'
        f'<stop offset="100%" stop-color="{acc}" stop-opacity="0.38"/>'
        "</linearGradient>"
    )
    inner = f"""
    <rect x="3" y="3" width="174" height="98" rx="12" fill="url(#wp)" stroke="{stroke}" stroke-width="1.2"/>
    <rect x="52" y="8" width="76" height="8" rx="4" fill="{win}" fill-opacity="0.82"/>
    <rect x="58" y="10.5" width="20" height="3" rx="1.5" fill="{acc}"/>
    <rect x="{wx:.1f}" y="{wy:.1f}" width="118" height="62" rx="9" fill="{win}" stroke="{stroke}" stroke-width="1.2"/>
    <path d="M{wx:.1f},{wy+9:.1f} Q{wx:.1f},{wy:.1f} {wx+9:.1f},{wy:.1f} L{wx+109:.1f},{wy:.1f} Q{wx+118:.1f},{wy:.1f} {wx+118:.1f},{wy+9:.1f} L{wx+118:.1f},{wy+16:.1f} L{wx:.1f},{wy+16:.1f} Z" fill="{hdr}"/>
    <circle cx="{wx+105:.1f}" cy="{wy+8:.1f}" r="2.6" fill="{acc}"/>
    <circle cx="{wx+97:.1f}" cy="{wy+8:.1f}" r="2.6" fill="{muted}"/>
    <rect x="{wx+10:.1f}" y="{wy+24:.1f}" width="44" height="7" rx="3.5" fill="{acc}"/>
    <rect x="{wx+10:.1f}" y="{wy+37:.1f}" width="88" height="5" rx="2.5" fill="{muted}"/>
    <rect x="{wx+10:.1f}" y="{wy+47:.1f}" width="64" height="5" rx="2.5" fill="{muted}"/>
    <rect x="64" y="86" width="52" height="9" rx="4.5" fill="{win}" fill-opacity="0.90" stroke="{stroke}" stroke-width="0.9"/>
    <circle cx="75" cy="90.5" r="2.4" fill="{acc}"/>
    <circle cx="85" cy="90.5" r="2.4" fill="{fg}" fill-opacity="0.45"/>
    <circle cx="95" cy="90.5" r="2.4" fill="{fg}" fill-opacity="0.45"/>
    <circle cx="105" cy="90.5" r="2.4" fill="{fg}" fill-opacity="0.45"/>
    """
    return _svg_wrap(inner, dark=dark_card, defs=defs)


def _svg_hot_corner(phase: float, dark: bool, acc: str, *, rtl: bool = False) -> str:
    t = _ease_wave(phase)
    bg = "#1d1f28" if dark else "#edf0f6"
    card = "#2c2f3c" if dark else "#ffffff"
    stroke = "rgba(255,255,255,0.14)" if dark else "rgba(20,24,36,0.14)"
    r1 = 15.0 + 13.0 * t
    r2 = 8.0 + 5.0 * t
    if rtl:
        corner_x = 174
        cx = 152.0 + 16.0 * t
        cursor_transform = f"translate({cx:.1f} {24.0 - 13.0 * t:.1f}) scale(-1 1)"
    else:
        corner_x = 6
        cx = 24.0 - 13.0 * t
        cursor_transform = f"translate({cx:.1f} {24.0 - 13.0 * t:.1f})"
    scale_w = 1.0 + 0.06 * t
    defs = (
        '<clipPath id="hc_clip"><rect x="4" y="4" width="172" height="96" rx="11"/></clipPath>'
    )
    inner = f"""
    <rect x="4" y="4" width="172" height="96" rx="11" fill="{bg}" stroke="{stroke}" stroke-width="1.2"/>
    <g clip-path="url(#hc_clip)">
      <circle cx="{corner_x}" cy="6" r="{r1:.1f}" fill="{acc}" fill-opacity="0.24"/>
      <circle cx="{corner_x}" cy="6" r="{r2:.1f}" fill="{acc}" fill-opacity="0.72"/>
    </g>
    <g transform="translate(90 54) scale({scale_w:.3f}) translate(-90 -54)">
      <rect x="46" y="31" width="40" height="36" rx="6" fill="{card}" stroke="{stroke}" stroke-width="1"/>
      <rect x="51" y="36" width="18" height="4" rx="2" fill="{acc}" fill-opacity="0.8"/>
      <rect x="94" y="31" width="40" height="36" rx="6" fill="{card}" stroke="{stroke}" stroke-width="1"/>
      <rect x="99" y="36" width="20" height="4" rx="2" fill="rgba(140,145,165,0.4)"/>
    </g>
    <g transform="{cursor_transform}">{_CURSOR_SVG}</g>
    """
    return _svg_wrap(inner, dark=dark, defs=defs)


def _svg_edge_tiling(phase: float, dark: bool, acc: str) -> str:
    t = _ease_wave(phase)
    bg = "#1d1f28" if dark else "#edf0f6"
    card = "#2c2f3c" if dark else "#ffffff"
    stroke = "rgba(255,255,255,0.14)" if dark else "rgba(20,24,36,0.14)"
    wx = 26.0 - 14.0 * t
    ww = 72.0 + 4.0 * t
    inner = f"""
    <rect x="4" y="4" width="172" height="96" rx="11" fill="{bg}" stroke="{stroke}" stroke-width="1.2"/>
    <rect x="10" y="10" width="77" height="84" rx="7" fill="{acc}" fill-opacity="{0.15 + 0.16 * t:.2f}" stroke="{acc}" stroke-width="1.6" stroke-dasharray="4 3"/>
    <rect x="{wx:.1f}" y="13" width="{ww:.1f}" height="78" rx="6" fill="{card}" stroke="{acc}" stroke-width="1.5"/>
    <rect x="{wx+8:.1f}" y="21" width="32" height="5" rx="2.5" fill="{acc}"/>
    <rect x="{wx+8:.1f}" y="32" width="50" height="4" rx="2" fill="rgba(140,145,165,0.35)"/>
    <rect x="93" y="13" width="75" height="78" rx="6" fill="{card}" fill-opacity="0.55" stroke="{stroke}" stroke-width="1"/>
    <g transform="translate({wx+14:.1f} 19)">{_CURSOR_SVG}</g>
    """
    return _svg_wrap(inner, dark=dark)


def _svg_workspaces_monitors(phase: float, dark: bool, acc: str, variant: str) -> str:
    t = _ease_wave(phase)
    bezel = "#171922" if dark else "#d8dde8"
    screen = "#252836" if dark else "#f7f8fc"
    win = "#34384c" if dark else "#ffffff"
    stroke = "rgba(255,255,255,0.14)" if dark else "rgba(20,24,36,0.14)"
    shift_x = -8.0 * t
    defs = (
        '<clipPath id="mon1"><rect x="11" y="14" width="70" height="56" rx="5"/></clipPath>'
        '<clipPath id="mon2"><rect x="99" y="14" width="70" height="56" rx="5"/></clipPath>'
    )
    sec_fill = acc if variant == "all" else "rgba(130,135,155,0.38)"
    sec_slide = (f'transform="translate({shift_x:.1f} 0)"' if variant == "all" else "")
    inner = f"""
    <rect x="7" y="10" width="78" height="64" rx="8" fill="{bezel}" stroke="{stroke}" stroke-width="1.1"/>
    <rect x="11" y="14" width="70" height="56" rx="5" fill="{screen}"/>
    <g clip-path="url(#mon1)">
      <g transform="translate({shift_x:.1f} 0)">
        <rect x="18" y="21" width="56" height="42" rx="5" fill="{win}" stroke="{acc}" stroke-width="1.3"/>
        <rect x="23" y="27" width="24" height="4" rx="2" fill="{acc}"/>
      </g>
    </g>
    <rect x="38" y="75" width="16" height="7" rx="2" fill="{bezel}"/>
    <rect x="30" y="82" width="32" height="4" rx="2" fill="{bezel}"/>

    <rect x="95" y="10" width="78" height="64" rx="8" fill="{bezel}" stroke="{stroke}" stroke-width="1.1"/>
    <rect x="99" y="14" width="70" height="56" rx="5" fill="{screen}"/>
    <g clip-path="url(#mon2)">
      <g {sec_slide}>
        <rect x="106" y="21" width="56" height="42" rx="5" fill="{win}" stroke="{sec_fill}" stroke-width="1.3"/>
        <rect x="111" y="27" width="24" height="4" rx="2" fill="{sec_fill}"/>
      </g>
    </g>
    <rect x="126" y="75" width="16" height="7" rx="2" fill="{bezel}"/>
    <rect x="118" y="82" width="32" height="4" rx="2" fill="{bezel}"/>
    """
    return _svg_wrap(inner, dark=dark, defs=defs)


def _svg_touchpad(phase: float, dark: bool, acc: str, variant: str) -> str:
    t = _ease_wave(phase)
    pad = "#20232d" if dark else "#e7ebf3"
    surf = "#2b2f3d" if dark else "#ffffff"
    stroke = "rgba(255,255,255,0.14)" if dark else "rgba(20,24,36,0.14)"
    muted = "rgba(255,255,255,0.16)" if dark else "rgba(20,24,36,0.10)"

    if variant in ("natural", "traditional"):
        dy = (-10.0 * t) if variant == "natural" else (10.0 * t)
        arrow_d = (
            "M126,34 L117,46 L135,46 Z"
            if variant == "natural"
            else "M126,70 L117,58 L135,58 Z"
        )
        inner = f"""
        <rect x="8" y="6" width="164" height="92" rx="12" fill="{pad}" stroke="{stroke}" stroke-width="1.2"/>
        <rect x="20" y="15" width="78" height="74" rx="8" fill="{surf}" stroke="{stroke}" stroke-width="1"/>
        <g transform="translate(0 {dy:.1f})">
          <rect x="28" y="24" width="44" height="6" rx="3" fill="{acc}"/>
          <rect x="28" y="36" width="60" height="5" rx="2.5" fill="{muted}"/>
          <rect x="28" y="46" width="52" height="5" rx="2.5" fill="{muted}"/>
          <rect x="28" y="56" width="58" height="5" rx="2.5" fill="{muted}"/>
          <rect x="28" y="66" width="40" height="5" rx="2.5" fill="{muted}"/>
        </g>
        <rect x="110" y="18" width="44" height="68" rx="9" fill="{surf}" stroke="{stroke}" stroke-width="1"/>
        <path d="{arrow_d}" fill="{acc}"/>
        <circle cx="132" cy="{62 + dy*0.4:.1f}" r="7.5" fill="{acc}" fill-opacity="0.28"/>
        <circle cx="132" cy="{62 + dy*0.4:.1f}" r="4.2" fill="{acc}"/>
        """
        return _svg_wrap(inner, dark=dark)

    if variant == "tap":
        r_outer = 14.0 + 12.0 * t
        r_mid = 8.0 + 5.0 * t
        inner = f"""
        <rect x="8" y="6" width="164" height="92" rx="12" fill="{pad}" stroke="{stroke}" stroke-width="1.2"/>
        <rect x="22" y="16" width="136" height="72" rx="9" fill="{surf}" stroke="{stroke}" stroke-width="1"/>
        <circle cx="90" cy="52" r="{r_outer:.1f}" fill="{acc}" fill-opacity="{0.26 - 0.14*t:.2f}"/>
        <circle cx="90" cy="52" r="{r_mid:.1f}" fill="{acc}" fill-opacity="0.45"/>
        <circle cx="90" cy="52" r="5.5" fill="{acc}"/>
        <path d="M90,52 L90,74 Q90,81 97,81 L107,81 Q113,81 113,73 L113,60" fill="none" stroke="{acc}" stroke-width="2.4" stroke-linecap="round"/>
        """
        return _svg_wrap(inner, dark=dark)

    if variant == "secondary_fingers":
        r = 10.0 + 6.0 * t
        inner = f"""
        <rect x="8" y="6" width="164" height="92" rx="12" fill="{pad}" stroke="{stroke}" stroke-width="1.2"/>
        <rect x="22" y="16" width="136" height="72" rx="9" fill="{surf}" stroke="{stroke}" stroke-width="1"/>
        <circle cx="74" cy="50" r="{r:.1f}" fill="{acc}" fill-opacity="0.25"/>
        <circle cx="106" cy="50" r="{r:.1f}" fill="{acc}" fill-opacity="0.25"/>
        <circle cx="74" cy="50" r="6" fill="{acc}"/>
        <circle cx="106" cy="50" r="6" fill="{acc}"/>
        <rect x="67" y="56" width="14" height="22" rx="7" fill="{acc}" fill-opacity="0.68"/>
        <rect x="99" y="56" width="14" height="22" rx="7" fill="{acc}" fill-opacity="0.68"/>
        """
        return _svg_wrap(inner, dark=dark)

    if variant == "secondary_areas":
        inner = f"""
        <rect x="8" y="6" width="164" height="92" rx="12" fill="{pad}" stroke="{stroke}" stroke-width="1.2"/>
        <rect x="22" y="16" width="136" height="72" rx="9" fill="{surf}" stroke="{stroke}" stroke-width="1"/>
        <line x1="90" y1="62" x2="90" y2="88" stroke="{stroke}" stroke-width="1.2"/>
        <line x1="22" y1="62" x2="158" y2="62" stroke="{stroke}" stroke-width="1.2"/>
        <rect x="91" y="63" width="66" height="24" rx="6" fill="{acc}" fill-opacity="{0.45 + 0.35*t:.2f}"/>
        <circle cx="124" cy="75" r="{5 + 4*t:.1f}" fill="#ffffff" fill-opacity="0.85"/>
        """
        return _svg_wrap(inner, dark=dark)

    if variant == "scroll_two":
        shift = -8.0 * t
        inner = f"""
        <rect x="8" y="6" width="164" height="92" rx="12" fill="{pad}" stroke="{stroke}" stroke-width="1.2"/>
        <rect x="22" y="16" width="136" height="72" rx="9" fill="{surf}" stroke="{stroke}" stroke-width="1"/>
        <g transform="translate(0 {shift:.1f})">
          <rect x="74" y="34" width="11" height="36" rx="5.5" fill="{acc}"/>
          <rect x="95" y="34" width="11" height="36" rx="5.5" fill="{acc}"/>
          <circle cx="79.5" cy="40" r="4" fill="#ffffff" fill-opacity="0.7"/>
          <circle cx="100.5" cy="40" r="4" fill="#ffffff" fill-opacity="0.7"/>
        </g>
        <path d="M90,22 L84,30 L96,30 Z" fill="{acc}" fill-opacity="0.6"/>
        """
        return _svg_wrap(inner, dark=dark)

    # scroll_edge
    shift = -10.0 * t
    inner = f"""
    <rect x="8" y="6" width="164" height="92" rx="12" fill="{pad}" stroke="{stroke}" stroke-width="1.2"/>
    <rect x="22" y="16" width="136" height="72" rx="9" fill="{surf}" stroke="{stroke}" stroke-width="1"/>
    <rect x="136" y="21" width="15" height="62" rx="7.5" fill="{acc}" fill-opacity="0.20"/>
    <rect x="138" y="{36 + shift:.1f}" width="11" height="30" rx="5.5" fill="{acc}"/>
    """
    return _svg_wrap(inner, dark=dark)


def _svg_menu_layout(phase: float, dark: bool, acc: str, variant: str, *, rtl: bool = False) -> str:
    t = _ease_wave(phase)
    bg = "#191b24" if dark else "#ebedf4"
    panel = "#252836" if dark else "#ffffff"
    sub = "#2f3344" if dark else "#f1f3f9"
    stroke = "rgba(255,255,255,0.14)" if dark else "rgba(20,24,36,0.13)"
    muted = "rgba(255,255,255,0.20)" if dark else "rgba(30,34,48,0.15)"
    fg_soft = "rgba(255,255,255,0.55)" if dark else "rgba(30,34,48,0.45)"

    icon_palette = (acc, "#3584e4", "#2ec27e", "#e5a50a", "#9141ac", "#ff7800")

    if variant == "fullscreen":
        lift = -1.5 * t
        tiles = []
        idx = 0
        for row in range(3):
            for col in range(6):
                ix = 22 + col * 24
                iy = 29 + row * 22 + lift * (0.4 if row == 0 else 0.2)
                c = icon_palette[idx % len(icon_palette)]
                op = 0.88 if idx % 6 != 0 else (0.85 + 0.15 * t)
                tiles.append(f'<rect x="{ix}" y="{iy:.1f}" width="14" height="14" rx="4" fill="{c}" fill-opacity="{op:.2f}"/>')
                idx += 1
        inner = f"""
        <rect x="4" y="4" width="172" height="96" rx="11" fill="{bg}" fill-opacity="0.96" stroke="{stroke}" stroke-width="1.2"/>
        <rect x="52" y="11" width="76" height="9" rx="4.5" fill="{panel}" stroke="{stroke}" stroke-width="1"/>
        <rect x="62" y="14.5" width="28" height="2.2" rx="1.1" fill="{acc}"/>
        {"".join(tiles)}
        """
        return _svg_wrap(inner, dark=dark)

    # Miniature taskbar/dock cue at bottom for windowed menu layouts
    dock_bar = f"""
    <rect x="56" y="89" width="68" height="7" rx="3.5" fill="{panel}" fill-opacity="0.92" stroke="{stroke}" stroke-width="0.9"/>
    <circle cx="64" cy="92.5" r="2.1" fill="{acc}"/>
    <rect x="71" y="91" width="10" height="3" rx="1.5" fill="{muted}"/>
    <rect x="85" y="91" width="10" height="3" rx="1.5" fill="{muted}"/>
    <rect x="99" y="91" width="16" height="3" rx="1.5" fill="{muted}"/>
    """

    if variant == "board":
        sb_x = 126 if rtl else 18
        main_x = 22 if rtl else 60
        active_y = 26.0 + 9.0 * t
        folders = []
        for fi, (fx, fy, fc) in enumerate((
            (main_x, 26, acc),
            (main_x + 48, 26, "#3584e4"),
            (main_x, 54, "#2ec27e"),
            (main_x + 48, 54, "#e5a50a"),
        )):
            folders.append(
                f'<rect x="{fx}" y="{fy}" width="44" height="24" rx="6" fill="{sub}" stroke="{stroke}" stroke-width="0.9"/>'
                f'<rect x="{fx+5}" y="{fy+5}" width="7" height="7" rx="2" fill="{fc}" fill-opacity="0.88"/>'
                f'<rect x="{fx+15}" y="{fy+5}" width="7" height="7" rx="2" fill="{muted}"/>'
                f'<rect x="{fx+5}" y="{fy+14}" width="7" height="7" rx="2" fill="{muted}"/>'
                f'<rect x="{fx+15}" y="{fy+14}" width="7" height="7" rx="2" fill="{fc}" fill-opacity="0.55"/>'
            )
        inner = f"""
        <rect x="4" y="4" width="172" height="96" rx="11" fill="{bg}" stroke="{stroke}" stroke-width="1.2"/>
        <rect x="14" y="9" width="152" height="75" rx="9" fill="{panel}" stroke="{stroke}" stroke-width="1.1"/>
        <rect x="{sb_x}" y="14" width="34" height="65" rx="6" fill="{sub}"/>
        <rect x="{sb_x+4}" y="{active_y:.1f}" width="26" height="7" rx="3.5" fill="{acc}" fill-opacity="0.85"/>
        <rect x="{sb_x+4}" y="47" width="24" height="5" rx="2.5" fill="{muted}"/>
        <rect x="{sb_x+4}" y="56" width="20" height="5" rx="2.5" fill="{muted}"/>
        <rect x="{main_x}" y="14" width="92" height="8" rx="4" fill="{sub}" stroke="{stroke}" stroke-width="0.8"/>
        <rect x="{main_x+6}" y="17" width="24" height="2" rx="1" fill="{fg_soft}"/>
        {"".join(folders)}
        {dock_bar}
        """
        return _svg_wrap(inner, dark=dark)

    if variant == "grid":
        scale_pulse = 1.0 + 0.05 * t
        tiles = []
        idx = 0
        for row in range(3):
            for col in range(6):
                ix = 27 + col * 22
                iy = 29 + row * 17
                c = icon_palette[idx % len(icon_palette)]
                if idx == 1:
                    tiles.append(
                        f'<g transform="translate({ix+6} {iy+6}) scale({scale_pulse:.2f}) translate({-(ix+6)} {-(iy+6)})">'
                        f'<rect x="{ix}" y="{iy}" width="12" height="12" rx="3.5" fill="{c}"/></g>'
                    )
                else:
                    tiles.append(f'<rect x="{ix}" y="{iy}" width="12" height="12" rx="3.5" fill="{c}" fill-opacity="0.86"/>')
                idx += 1
        inner = f"""
        <rect x="4" y="4" width="172" height="96" rx="11" fill="{bg}" stroke="{stroke}" stroke-width="1.2"/>
        <rect x="18" y="9" width="144" height="75" rx="9" fill="{panel}" stroke="{stroke}" stroke-width="1.1"/>
        <rect x="52" y="14" width="76" height="8" rx="4" fill="{sub}" stroke="{stroke}" stroke-width="0.8"/>
        <rect x="64" y="17" width="24" height="2" rx="1" fill="{fg_soft}"/>
        {"".join(tiles)}
        {dock_bar}
        """
        return _svg_wrap(inner, dark=dark)

    if variant == "classic":
        px = 42 if rtl else 14
        cat_x = px + 68 if rtl else px + 5
        list_x = px + 6 if rtl else px + 56
        hl_y = 22.0 + 13.0 * t
        rows = []
        for ri in range(4):
            ry = 18 + ri * 12
            c = icon_palette[ri]
            rows.append(
                f'<rect x="{list_x}" y="{ry}" width="8" height="8" rx="2.5" fill="{c}" fill-opacity="0.88"/>'
                f'<rect x="{list_x+12}" y="{ry+2.5}" width="{34 - (ri%2)*8}" height="3" rx="1.5" fill="{muted}"/>'
            )
        inner = f"""
        <rect x="4" y="4" width="172" height="96" rx="11" fill="{bg}" stroke="{stroke}" stroke-width="1.2"/>
        <rect x="{px}" y="11" width="124" height="73" rx="9" fill="{panel}" stroke="{stroke}" stroke-width="1.1"/>
        <rect x="{cat_x}" y="16" width="50" height="51" rx="6" fill="{sub}"/>
        <rect x="{cat_x+4}" y="{hl_y:.1f}" width="42" height="8" rx="4" fill="{acc}" fill-opacity="0.88"/>
        <rect x="{cat_x+4}" y="46" width="34" height="4" rx="2" fill="{muted}"/>
        <rect x="{cat_x+4}" y="54" width="38" height="4" rx="2" fill="{muted}"/>
        {"".join(rows)}
        <rect x="{px+6}" y="71" width="112" height="8" rx="4" fill="{sub}" stroke="{stroke}" stroke-width="0.8"/>
        <circle cx="{px+110}" cy="75" r="2.2" fill="{acc}"/>
        {dock_bar}
        """
        return _svg_wrap(inner, dark=dark)

    # compact
    lift = -2.0 * t
    pinned = []
    for pi in range(5):
        ix = 42 + pi * 20
        pinned.append(f'<rect x="{ix}" y="{32 + lift*0.5:.1f}" width="13" height="13" rx="4" fill="{icon_palette[pi]}" fill-opacity="0.90"/>')
    recent = []
    for ri in range(4):
        ix = 48 + ri * 22
        recent.append(f'<rect x="{ix}" y="55" width="11" height="11" rx="3.2" fill="{icon_palette[(ri+2)%6]}" fill-opacity="0.72"/>')
    inner = f"""
    <rect x="4" y="4" width="172" height="96" rx="11" fill="{bg}" stroke="{stroke}" stroke-width="1.2"/>
    <rect x="30" y="10" width="120" height="74" rx="10" fill="{panel}" stroke="{stroke}" stroke-width="1.1"/>
    <rect x="42" y="16" width="96" height="8" rx="4" fill="{sub}" stroke="{stroke}" stroke-width="0.8"/>
    <rect x="52" y="19" width="26" height="2" rx="1" fill="{acc}" fill-opacity="0.85"/>
    {"".join(pinned)}
    <line x1="42" y1="50" x2="138" y2="50" stroke="{stroke}" stroke-width="0.9"/>
    {"".join(recent)}
    <rect x="72" y="72" width="36" height="6" rx="3" fill="{sub}"/>
    {dock_bar}
    """
    return _svg_wrap(inner, dark=dark)


def _svg_bar_corner(phase: float, dark: bool, acc: str, variant: str, *, rtl: bool = False) -> str:
    t = _ease_wave(phase)
    bg = "#191b24" if dark else "#ebedf4"
    win = "#252836" if dark else "#ffffff"
    hdr = "#2f3344" if dark else "#f2f4fa"
    pill = "#2b2f3f" if dark else "#ffffff"
    stroke = "rgba(255,255,255,0.14)" if dark else "rgba(20,24,36,0.13)"
    muted = "rgba(255,255,255,0.22)" if dark else "rgba(30,34,48,0.15)"

    # Maximized window fills desktop down toward bottom edge to show dock autohide state
    ghost_dy = 9.0 * t
    ghost_op = max(0.08, 0.35 - 0.27 * t)
    ghost_dock = (
        f'<rect x="52" y="{85 + ghost_dy:.1f}" width="76" height="10" rx="5" fill="{pill}" '
        f'fill-opacity="{ghost_op:.2f}" stroke="{stroke}" stroke-opacity="{ghost_op:.2f}" stroke-width="1"/>'
    )

    if variant == "none":
        bar_line_y = 95.5
        inner = f"""
        <rect x="4" y="4" width="172" height="96" rx="11" fill="{bg}" stroke="{stroke}" stroke-width="1.2"/>
        <rect x="14" y="11" width="152" height="80" rx="8" fill="{win}" stroke="{stroke}" stroke-width="1.1"/>
        <path d="M14,19 Q14,11 22,11 L158,11 Q166,11 166,19 L166,24 L14,24 Z" fill="{hdr}"/>
        <rect x="24" y="33" width="54" height="6" rx="3" fill="{acc}" fill-opacity="0.72"/>
        <rect x="24" y="45" width="96" height="5" rx="2.5" fill="{muted}"/>
        <rect x="24" y="55" width="76" height="5" rx="2.5" fill="{muted}"/>
        {ghost_dock}
        <line x1="68" y1="{bar_line_y}" x2="112" y2="{bar_line_y}" stroke="{muted}" stroke-width="2" stroke-linecap="round"/>
        """
        return _svg_wrap(inner, dark=dark)

    if variant == "clock":
        pill_w = 34
        px = 10 if rtl else (170 - pill_w)
        glow = 0.22 + 0.38 * t
        inner = f"""
        <rect x="4" y="4" width="172" height="96" rx="11" fill="{bg}" stroke="{stroke}" stroke-width="1.2"/>
        <rect x="14" y="11" width="152" height="72" rx="8" fill="{win}" stroke="{stroke}" stroke-width="1.1"/>
        <path d="M14,19 Q14,11 22,11 L158,11 Q166,11 166,19 L166,24 L14,24 Z" fill="{hdr}"/>
        <rect x="24" y="33" width="50" height="6" rx="3" fill="{muted}"/>
        <rect x="24" y="45" width="88" height="5" rx="2.5" fill="{muted}"/>
        {ghost_dock}
        <rect x="{px}" y="84" width="{pill_w}" height="12" rx="6" fill="{pill}" stroke="{acc}" stroke-width="1.4"/>
        <rect x="{px+5}" y="87.5" width="14" height="3" rx="1.5" fill="{acc}" fill-opacity="{0.70 + 0.30*t:.2f}"/>
        <rect x="{px+5}" y="91.8" width="22" height="2" rx="1" fill="{muted}"/>
        <circle cx="{px+27}" cy="89" r="2.2" fill="{acc}" fill-opacity="{glow:.2f}"/>
        """
        return _svg_wrap(inner, dark=dark)

    # system-island
    pill_w = 56
    px = 10 if rtl else (170 - pill_w)
    inner = f"""
    <rect x="4" y="4" width="172" height="96" rx="11" fill="{bg}" stroke="{stroke}" stroke-width="1.2"/>
    <rect x="14" y="11" width="152" height="72" rx="8" fill="{win}" stroke="{stroke}" stroke-width="1.1"/>
    <path d="M14,19 Q14,11 22,11 L158,11 Q166,11 166,19 L166,24 L14,24 Z" fill="{hdr}"/>
    <rect x="24" y="33" width="50" height="6" rx="3" fill="{muted}"/>
    <rect x="24" y="45" width="88" height="5" rx="2.5" fill="{muted}"/>
    {ghost_dock}
    <rect x="{px}" y="83.5" width="{pill_w}" height="13" rx="6.5" fill="{pill}" stroke="{acc}" stroke-width="1.5"/>
    <circle cx="{px+8}" cy="90" r="2.3" fill="#2ec27e"/>
    <circle cx="{px+15}" cy="90" r="2.3" fill="#3584e4"/>
    <rect x="{px+21}" y="88.5" width="10" height="3" rx="1.5" fill="{muted}"/>
    <rect x="{px+35}" y="87.5" width="15" height="3" rx="1.5" fill="{acc}" fill-opacity="{0.72 + 0.28*t:.2f}"/>
    <rect x="{px+35}" y="91.8" width="12" height="2" rx="1" fill="{muted}"/>
    """
    return _svg_wrap(inner, dark=dark)


def render_illustration_svg(
    kind: str,
    *,
    phase: float = 0.0,
    dark: bool | None = None,
    accent: str | None = None,
    rtl: bool | None = None,
) -> str:
    """Return high-definition SVG markup string for an illustration & animation phase."""
    sys_dark, sys_acc = _palette()
    is_dark = sys_dark if dark is None else bool(dark)
    acc = accent or sys_acc
    ui_rtl = _is_ui_rtl() if rtl is None else bool(rtl)

    if kind == "theme_dark":
        return _svg_theme_card(phase, is_dark, acc, "dark")
    if kind == "theme_light":
        return _svg_theme_card(phase, is_dark, acc, "light")
    if kind == "hot_corner":
        return _svg_hot_corner(phase, is_dark, acc, rtl=ui_rtl)
    if kind == "edge_tiling":
        return _svg_edge_tiling(phase, is_dark, acc)
    if kind == "ws_primary":
        return _svg_workspaces_monitors(phase, is_dark, acc, "primary")
    if kind == "ws_all":
        return _svg_workspaces_monitors(phase, is_dark, acc, "all")
    if kind.startswith("menu_layout_"):
        variant = kind[len("menu_layout_"):]
        return _svg_menu_layout(phase, is_dark, acc, variant, rtl=ui_rtl)
    if kind.startswith("bar_corner_"):
        variant = kind[len("bar_corner_"):]
        return _svg_bar_corner(phase, is_dark, acc, variant, rtl=ui_rtl)
    touch_map = {
        "scroll_natural": "natural",
        "scroll_traditional": "traditional",
        "tap": "tap",
        "secondary_fingers": "secondary_fingers",
        "secondary_areas": "secondary_areas",
        "scroll_two": "scroll_two",
        "scroll_edge": "scroll_edge",
    }
    return _svg_touchpad(phase, is_dark, acc, touch_map.get(kind, "tap"))


_RENDERERS: dict[str, Callable[[float, bool, str], str]] = {
    "theme_dark": lambda ph, dk, acc: render_illustration_svg("theme_dark", phase=ph, dark=dk, accent=acc),
    "theme_light": lambda ph, dk, acc: render_illustration_svg("theme_light", phase=ph, dark=dk, accent=acc),
    "hot_corner": lambda ph, dk, acc: render_illustration_svg("hot_corner", phase=ph, dark=dk, accent=acc),
    "edge_tiling": lambda ph, dk, acc: render_illustration_svg("edge_tiling", phase=ph, dark=dk, accent=acc),
    "ws_primary": lambda ph, dk, acc: render_illustration_svg("ws_primary", phase=ph, dark=dk, accent=acc),
    "ws_all": lambda ph, dk, acc: render_illustration_svg("ws_all", phase=ph, dark=dk, accent=acc),
    "menu_layout_board": lambda ph, dk, acc: render_illustration_svg("menu_layout_board", phase=ph, dark=dk, accent=acc),
    "menu_layout_grid": lambda ph, dk, acc: render_illustration_svg("menu_layout_grid", phase=ph, dark=dk, accent=acc),
    "menu_layout_classic": lambda ph, dk, acc: render_illustration_svg("menu_layout_classic", phase=ph, dark=dk, accent=acc),
    "menu_layout_compact": lambda ph, dk, acc: render_illustration_svg("menu_layout_compact", phase=ph, dark=dk, accent=acc),
    "menu_layout_fullscreen": lambda ph, dk, acc: render_illustration_svg("menu_layout_fullscreen", phase=ph, dark=dk, accent=acc),
    "bar_corner_none": lambda ph, dk, acc: render_illustration_svg("bar_corner_none", phase=ph, dark=dk, accent=acc),
    "bar_corner_clock": lambda ph, dk, acc: render_illustration_svg("bar_corner_clock", phase=ph, dark=dk, accent=acc),
    "bar_corner_system": lambda ph, dk, acc: render_illustration_svg("bar_corner_system", phase=ph, dark=dk, accent=acc),
    "scroll_natural": lambda ph, dk, acc: render_illustration_svg("scroll_natural", phase=ph, dark=dk, accent=acc),
    "scroll_traditional": lambda ph, dk, acc: render_illustration_svg("scroll_traditional", phase=ph, dark=dk, accent=acc),
    "tap": lambda ph, dk, acc: render_illustration_svg("tap", phase=ph, dark=dk, accent=acc),
    "secondary_fingers": lambda ph, dk, acc: render_illustration_svg("secondary_fingers", phase=ph, dark=dk, accent=acc),
    "secondary_areas": lambda ph, dk, acc: render_illustration_svg("secondary_areas", phase=ph, dark=dk, accent=acc),
    "scroll_two": lambda ph, dk, acc: render_illustration_svg("scroll_two", phase=ph, dark=dk, accent=acc),
    "scroll_edge": lambda ph, dk, acc: render_illustration_svg("scroll_edge", phase=ph, dark=dk, accent=acc),
}


def _svg_texture(kind: str, phase: float) -> Gdk.Texture:
    svg_bytes = render_illustration_svg(kind, phase=phase).encode("utf-8")
    return Gdk.Texture.new_from_bytes(GLib.Bytes.new(svg_bytes))


def _attach_hover_animation(host_widget: Gtk.Widget, pic: Gtk.Picture, kind: str) -> None:
    state: dict[str, Any] = {"timer": 0, "phase": 0.0}

    def _refresh(ph: float) -> None:
        try:
            pic.set_paintable(_svg_texture(kind, ph))
        except Exception:
            pass

    def _stop() -> None:
        tid = state["timer"]
        if tid:
            GLib.source_remove(tid)
            state["timer"] = 0
        state["phase"] = 0.0
        _refresh(0.0)

    def _tick() -> bool:
        if not state["timer"]:
            return False
        state["phase"] = (state["phase"] + 0.055) % 1.0
        _refresh(state["phase"])
        return True

    def _on_enter(*_a: Any) -> None:
        if not state["timer"]:
            state["timer"] = GLib.timeout_add(70, _tick)

    def _on_leave(*_a: Any) -> None:
        _stop()

    motion = Gtk.EventControllerMotion.new()
    motion.connect("enter", _on_enter)
    motion.connect("leave", _on_leave)
    host_widget.add_controller(motion)
    host_widget.connect("unmap", lambda *_a: _stop())
    host_widget.connect("unrealize", lambda *_a: _stop())

    sm = Adw.StyleManager.get_default()
    if sm is not None:
        sm.connect("notify::dark", lambda *_a: _refresh(state["phase"]))
        sm.connect("notify::accent-color", lambda *_a: _refresh(state["phase"]))


def build_illustration_widget(
    kind: str,
    width: int = 160,
    height: int = 92,
    *,
    attach_hover: bool = True,
) -> Gtk.Picture:
    """Create a crisp vector SVG Gtk.Picture illustration with smooth hover motion."""
    pic = Gtk.Picture()
    pic.set_size_request(width, height)
    pic.set_can_shrink(True)
    pic.set_content_fit(Gtk.ContentFit.CONTAIN)
    pic.set_halign(Gtk.Align.CENTER)
    pic.set_valign(Gtk.Align.CENTER)
    pic.set_paintable(_svg_texture(kind, 0.0))
    if attach_hover:
        _attach_hover_animation(pic, pic, kind)
    return pic


def build_visual_option_button(
    kind: str,
    label: str,
    on_select: Callable[[], None],
    *,
    width: int = 176,
    height: int = 98,
) -> tuple[Gtk.Button, Gtk.Picture]:
    """Create an interactive visual card button pairing a hover-animated SVG illustration and label."""
    btn = Gtk.Button()
    btn.add_css_class("flat")
    btn.add_css_class("sadeem-visual-card")
    btn.set_hexpand(True)

    box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=8)
    box.set_margin_top(6)
    box.set_margin_bottom(6)
    box.set_margin_start(6)
    box.set_margin_end(6)

    art = build_illustration_widget(kind, width=width, height=height, attach_hover=False)
    _attach_hover_animation(btn, art, kind)

    lbl = Gtk.Label(label=label)
    lbl.add_css_class("heading")
    lbl.set_wrap(True)
    lbl.set_justify(Gtk.Justification.CENTER)

    box.append(art)
    box.append(lbl)
    btn.set_child(box)
    btn.connect("clicked", lambda _b: on_select())
    return btn, art
