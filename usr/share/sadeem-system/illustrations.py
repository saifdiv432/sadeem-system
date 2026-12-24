# -*- coding: utf-8 -*-
"""High-definition theme-adaptive SVG illustrations with smooth hover animations."""

from __future__ import annotations

import math
import weakref
from typing import Any, Callable, Optional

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


_ACCENT_CACHE: dict[str, Optional[str]] = {"value": None}


def invalidate_accent_cache() -> None:
    """Clear cached accent color so the next render re-reads user theme CSS."""
    _ACCENT_CACHE["value"] = None


def _cached_accent_color() -> str:
    cached = _ACCENT_CACHE["value"]
    if cached is not None:
        return cached
    try:
        acc = detect_current_color() or "#7a1c33"
    except Exception:
        acc = "#7a1c33"
    if not acc.startswith("#") or len(acc) != 7:
        acc = "#7a1c33"
    _ACCENT_CACHE["value"] = acc
    return acc


def _palette() -> tuple[bool, str]:
    sm = Adw.StyleManager.get_default()
    is_dark = bool(sm.get_dark()) if sm is not None else True
    return is_dark, _cached_accent_color()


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
    """Clear schematic 200x112 preview of each Sadeem Menu layout with meaningful open motion."""
    # At rest (phase=0) show menu cleanly open (p=1.0); on hover gently dip & rise to show open motion
    wave = _ease_wave(phase)
    open_p = 1.0 - (0.35 * wave) if phase > 0.001 else 1.0
    dy = (1.0 - open_p) * 14.0
    op = 0.55 + 0.45 * open_p

    bg = "#17181d" if dark else "#dfe2e8"
    screen = "#1e2027" if dark else "#eceff4"
    border = "rgba(255,255,255,0.16)" if dark else "rgba(0,0,0,0.16)"
    panel = "#2b2e38" if dark else "#ffffff"
    panel_stroke = "rgba(255,255,255,0.24)" if dark else "rgba(0,0,0,0.20)"
    surface = "#363a47" if dark else "#e4e7ee"
    tile = "#565c6e" if dark else "#98a0b0"
    tile_hi = "#8b92a6" if dark else "#5e6678"
    bar_bg = "#252831" if dark else "#cfd4de"

    parts = [
        f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 200 112" width="200" height="112">',
        f'<rect x="4" y="4" width="192" height="104" rx="10" fill="{screen}" stroke="{border}" stroke-width="1.2"/>',
        # Bottom archipelago bar reference
        f'<rect x="52" y="94" width="96" height="9" rx="4.5" fill="{bar_bg}" stroke="{border}" stroke-width="0.8"/>',
        f'<circle cx="{139 if rtl else 61}" cy="98.5" r="2.6" fill="{tile_hi}"/>',
    ]

    if variant == "board":
        # Floating board with clear sidebar + top loose apps + 2x2 folders
        px, py, pw, ph = 24, 13 + dy, 152, 76
        sb_w = 38
        sb_x = px + pw - sb_w - 5 if rtl else px + 5
        main_x = px + 6 if rtl else px + sb_w + 10
        main_w = pw - sb_w - 16
        parts.append(f'<g opacity="{op:.2f}">')
        parts.append(f'<rect x="{px}" y="{py:.1f}" width="{pw}" height="{ph}" rx="8" fill="{panel}" stroke="{panel_stroke}" stroke-width="1.2"/>')
        # Search bar
        parts.append(f'<rect x="{px+8}" y="{py+6:.1f}" width="{pw-16}" height="8" rx="4" fill="{surface}"/>')
        # Sidebar
        parts.append(f'<rect x="{sb_x}" y="{py+18:.1f}" width="{sb_w}" height="{ph-24}" rx="5" fill="{surface}"/>')
        for r in range(5):
            ry = py + 23 + r * 9.5
            parts.append(f'<rect x="{sb_x+5}" y="{ry:.1f}" width="{sb_w-10}" height="4.5" rx="2" fill="{tile}"/>')
        # Top row loose apps (4 tiles)
        for c in range(4):
            tx = main_x + c * 24 + 4
            parts.append(f'<rect x="{tx}" y="{py+20:.1f}" width="14" height="14" rx="3.5" fill="{tile_hi}"/>')
        # 3 folder cards below
        for c in range(3):
            fx = main_x + c * 32 + 2
            fy = py + 40
            parts.append(f'<rect x="{fx}" y="{fy:.1f}" width="28" height="28" rx="5" fill="{surface}" stroke="{border}" stroke-width="0.8"/>')
            for sr in range(2):
                for sc in range(2):
                    parts.append(f'<rect x="{fx+4+sc*11}" y="{fy+4+sr*11:.1f}" width="8" height="8" rx="2" fill="{tile}"/>')
        parts.append('</g>')

    elif variant == "grid":
        # Floating centered frameless app grid
        px, py, pw, ph = 22, 13 + dy, 156, 76
        parts.append(f'<g opacity="{op:.2f}">')
        parts.append(f'<rect x="{px}" y="{py:.1f}" width="{pw}" height="{ph}" rx="8" fill="{panel}" stroke="{panel_stroke}" stroke-width="1.2"/>')
        parts.append(f'<rect x="{px+28}" y="{py+7:.1f}" width="{pw-56}" height="8" rx="4" fill="{surface}"/>')
        for r in range(3):
            for c in range(6):
                ix = px + 14 + c * 22
                iy = py + 22 + r * 17
                parts.append(f'<rect x="{ix}" y="{iy:.1f}" width="12" height="11" rx="3" fill="{tile_hi if (r==0 and c<2) else tile}"/>')
        parts.append('</g>')

    elif variant == "classic":
        # Compact narrow 2-column vertical menu anchored to start side
        pw, ph = 92, 76
        px = 192 - pw - 8 if rtl else 12
        py = 13 + dy
        parts.append(f'<g opacity="{op:.2f}">')
        parts.append(f'<rect x="{px}" y="{py:.1f}" width="{pw}" height="{ph}" rx="8" fill="{panel}" stroke="{panel_stroke}" stroke-width="1.2"/>')
        col1_x = px + pw - 44 if rtl else px + 6
        col2_x = px + 6 if rtl else px + 50
        # Categories column
        for r in range(5):
            ry = py + 9 + r * 10
            parts.append(f'<rect x="{col1_x}" y="{ry:.1f}" width="38" height="6" rx="2.5" fill="{tile_hi if r==0 else tile}"/>')
        # Places/actions column
        parts.append(f'<rect x="{col2_x}" y="{py+7:.1f}" width="36" height="50" rx="5" fill="{surface}"/>')
        for r in range(4):
            ry = py + 12 + r * 10
            parts.append(f'<rect x="{col2_x+5}" y="{ry:.1f}" width="26" height="4.5" rx="2" fill="{tile}"/>')
        # Bottom search strip
        parts.append(f'<rect x="{px+6}" y="{py+62:.1f}" width="{pw-12}" height="8" rx="4" fill="{surface}"/>')
        parts.append('</g>')

    elif variant == "compact":
        # Compact centered popup with pinned 4x2 grid + bottom footer
        pw, ph = 112, 72
        px = (200 - pw) / 2
        py = 17 + dy
        parts.append(f'<g opacity="{op:.2f}">')
        parts.append(f'<rect x="{px:.1f}" y="{py:.1f}" width="{pw}" height="{ph}" rx="8" fill="{panel}" stroke="{panel_stroke}" stroke-width="1.2"/>')
        parts.append(f'<rect x="{px+10:.1f}" y="{py+7:.1f}" width="{pw-20}" height="8" rx="4" fill="{surface}"/>')
        for r in range(2):
            for c in range(4):
                ix = px + 14 + c * 22
                iy = py + 21 + r * 17
                parts.append(f'<rect x="{ix:.1f}" y="{iy:.1f}" width="14" height="12" rx="3.5" fill="{tile_hi if r==0 else tile}"/>')
        # Footer strip
        parts.append(f'<rect x="{px+6:.1f}" y="{py+57:.1f}" width="{pw-12}" height="9" rx="4" fill="{surface}"/>')
        parts.append('</g>')

    else:
        # Fullscreen overlay covering entire monitor edge-to-edge
        sc = 0.96 + 0.04 * open_p
        parts.append(f'<g opacity="{op:.2f}">')
        parts.append(f'<rect x="4" y="4" width="192" height="104" rx="10" fill="{panel}" fill-opacity="0.92" stroke="{panel_stroke}" stroke-width="1.2"/>')
        parts.append(f'<rect x="52" y="13" width="96" height="9" rx="4.5" fill="{surface}"/>')
        for r in range(3):
            for c in range(6):
                ix = 22 + c * 27
                iy = 30 + r * 22
                parts.append(f'<rect x="{ix}" y="{iy}" width="16" height="14" rx="4" fill="{tile_hi if r==0 else tile}"/>')
        parts.append('</g>')

    parts.append('</svg>')
    return "".join(parts)


def _svg_bar_corner(phase: float, dark: bool, acc: str, variant: str, *, rtl: bool = False) -> str:
    """Clear schematic 200x112 preview showing window maximizing & what stays in the far corner."""
    # At rest (phase=0) show hidden corner state (p=1.0) so all 3 cards look distinct immediately;
    # on hover animate smoothly between bar-visible (0.0) and bar-hidden (1.0).
    p = (1.0 - _ease_wave(phase)) if phase > 0.001 else 1.0

    screen = "#1e2027" if dark else "#eceff4"
    border = "rgba(255,255,255,0.18)" if dark else "rgba(0,0,0,0.18)"
    win_bg = "#2b2f3a" if dark else "#ffffff"
    win_bar = "#383d4b" if dark else "#dde1ea"
    bar_bg = "#323643" if dark else "#cfd5e0"
    pill_hi = "#4b5163" if dark else "#b9c1cf"
    icon_c = "#a6aec2" if dark else "#4c5364"
    clock_c = "#f2f4f8" if dark else "#1f232c"

    # Window expands downward as p goes 0 -> 1
    win_h = 84.0
    apps_dy = p * 22.0
    apps_op = max(0.0, 1.0 - p * 1.15)

    # RTL: apps pill on right, system pill on left -> corner is far-left (x=12)
    # LTR: apps pill on left, system pill on right -> corner is far-right
    apps_x = 88 if rtl else 38
    sys_start_x = 34 if rtl else 118
    sys_w_full = 48.0
    sys_w_clock = 28.0

    parts = [
        '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 200 112" width="200" height="112">',
        '<defs><clipPath id="monclip"><rect x="4" y="4" width="192" height="104" rx="10"/></clipPath></defs>',
        f'<rect x="4" y="4" width="192" height="104" rx="10" fill="{screen}" stroke="{border}" stroke-width="1.2"/>',
        '<g clip-path="url(#monclip)">',
        # Maximizing app window
        f'<rect x="14" y="12" width="172" height="{win_h:.1f}" rx="6" fill="{win_bg}" stroke="{border}" stroke-width="1"/>',
        f'<rect x="14" y="12" width="172" height="12" rx="6" fill="{win_bar}"/>',
        f'<circle cx="{24 if rtl else 176}" cy="18" r="2.2" fill="{icon_c}"/>',
        f'<circle cx="{32 if rtl else 168}" cy="18" r="2.2" fill="{icon_c}"/>',
        # Apps island sliding down & fading out
        f'<g transform="translate(0,{apps_dy:.1f})" opacity="{apps_op:.2f}">',
        f'<rect x="{apps_x}" y="86" width="74" height="15" rx="7.5" fill="{bar_bg}" stroke="{border}" stroke-width="1"/>',
    ]
    for i in range(4):
        parts.append(f'<rect x="{apps_x + 9 + i * 15}" y="89.5" width="9" height="8" rx="2.5" fill="{icon_c}"/>')
    parts.append('</g>')

    # System / Corner pill behavior
    if variant == "none":
        parts.append(f'<g transform="translate(0,{apps_dy:.1f})" opacity="{apps_op:.2f}">')
        parts.append(f'<rect x="{sys_start_x}" y="86" width="{sys_w_full:.0f}" height="15" rx="7.5" fill="{bar_bg}" stroke="{border}" stroke-width="1"/>')
        parts.append(f'<rect x="{sys_start_x + 8}" y="91.5" width="16" height="4" rx="2" fill="{clock_c}"/>')
        parts.append(f'<circle cx="{sys_start_x + 33}" cy="93.5" r="2.2" fill="{icon_c}"/>')
        parts.append(f'<circle cx="{sys_start_x + 40}" cy="93.5" r="2.2" fill="{icon_c}"/>')
        parts.append('</g>')
    elif variant == "clock":
        target_x = 12.0 if rtl else (188.0 - sys_w_clock)
        cur_w = sys_w_full + (sys_w_clock - sys_w_full) * p
        cur_x = sys_start_x + (target_x - sys_start_x) * p
        icons_op = max(0.0, 1.0 - p * 1.4)
        parts.append(f'<rect x="{cur_x:.1f}" y="86" width="{cur_w:.1f}" height="15" rx="7.5" fill="{pill_hi}" stroke="{clock_c}" stroke-opacity="0.45" stroke-width="1.1"/>')
        parts.append(f'<rect x="{cur_x + 6:.1f}" y="91.2" width="16" height="4.6" rx="2.3" fill="{clock_c}"/>')
        if icons_op > 0.05:
            parts.append(f'<g opacity="{icons_op:.2f}">')
            parts.append(f'<circle cx="{cur_x + cur_w - 14:.1f}" cy="93.5" r="2.2" fill="{icon_c}"/>')
            parts.append(f'<circle cx="{cur_x + cur_w - 7:.1f}" cy="93.5" r="2.2" fill="{icon_c}"/>')
            parts.append('</g>')
    else:  # system-island
        target_x = 12.0 if rtl else (188.0 - sys_w_full)
        cur_x = sys_start_x + (target_x - sys_start_x) * p
        parts.append(f'<rect x="{cur_x:.1f}" y="86" width="{sys_w_full:.0f}" height="15" rx="7.5" fill="{pill_hi}" stroke="{clock_c}" stroke-opacity="0.45" stroke-width="1.1"/>')
        parts.append(f'<rect x="{cur_x + 7:.1f}" y="91.2" width="16" height="4.6" rx="2.3" fill="{clock_c}"/>')
        parts.append(f'<circle cx="{cur_x + 31:.1f}" cy="93.5" r="2.2" fill="{clock_c}"/>')
        parts.append(f'<circle cx="{cur_x + 38:.1f}" cy="93.5" r="2.2" fill="{clock_c}"/>')

    parts.append('</g></svg>')
    return "".join(parts)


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


def _svg_texture(
    kind: str,
    phase: float,
    *,
    dark: bool | None = None,
    accent: str | None = None,
) -> Gdk.Texture:
    svg_bytes = render_illustration_svg(kind, phase=phase, dark=dark, accent=accent).encode("utf-8")
    return Gdk.Texture.new_from_bytes(GLib.Bytes.new(svg_bytes))


def _attach_hover_animation(host_widget: Gtk.Widget, pic: Gtk.Picture, kind: str) -> None:
    init_dark, init_acc = _palette()
    state: dict[str, Any] = {
        "pic": pic,
        "timer": 0,
        "phase": 0.0,
        "dark": init_dark,
        "accent": init_acc,
        "sm_ids": [],
    }
    # Keep a strong Python ref on host_widget until destroy so PyGObject GC
    # cannot collect the Gtk.Picture wrapper while the C widget is still alive.
    host_widget._sadeem_anim_pic = pic  # type: ignore[attr-defined]

    def _refresh(ph: float, *, reload_palette: bool = False) -> None:
        target = state["pic"]
        if target is None:
            return
        if reload_palette:
            invalidate_accent_cache()
            state["dark"], state["accent"] = _palette()
        try:
            target.set_paintable(_svg_texture(kind, ph, dark=state["dark"], accent=state["accent"]))
        except Exception:
            pass

    def _stop(*, reset_frame: bool = True) -> None:
        tid = state["timer"]
        if tid:
            try:
                GLib.source_remove(tid)
            except Exception:
                pass
            state["timer"] = 0
        state["phase"] = 0.0
        if reset_frame:
            _refresh(0.0)

    def _disconnect_sm() -> None:
        sm_ref = Adw.StyleManager.get_default()
        if sm_ref is not None and state["sm_ids"]:
            for sid in state["sm_ids"]:
                try:
                    sm_ref.disconnect(sid)
                except Exception:
                    pass
        state["sm_ids"].clear()

    def _connect_sm(*_a: Any) -> None:
        sm_ref = Adw.StyleManager.get_default()
        if sm_ref is None or state["sm_ids"]:
            return
        state["sm_ids"].append(
            sm_ref.connect("notify::dark", lambda *_a: _refresh(state["phase"], reload_palette=True))
        )
        state["sm_ids"].append(
            sm_ref.connect("notify::accent-color", lambda *_a: _refresh(state["phase"], reload_palette=True))
        )

    def _cleanup(*_a: Any) -> None:
        _stop(reset_frame=False)
        _disconnect_sm()

    def _on_destroy(*_a: Any) -> None:
        _cleanup()
        state["pic"] = None
        if hasattr(host_widget, "_sadeem_anim_pic"):
            host_widget._sadeem_anim_pic = None  # type: ignore[attr-defined]

    def _tick() -> bool:
        if not state["timer"] or state["pic"] is None:
            state["timer"] = 0
            return False
        state["phase"] = (state["phase"] + 0.055) % 1.0
        _refresh(state["phase"], reload_palette=False)
        return True

    def _on_enter(*_a: Any) -> None:
        if not state["timer"] and state["pic"] is not None:
            state["phase"] = 0.04
            _refresh(state["phase"], reload_palette=False)
            state["timer"] = GLib.timeout_add(60, _tick)

    def _on_leave(*_a: Any) -> None:
        _stop(reset_frame=True)

    motion = Gtk.EventControllerMotion.new()
    motion.connect("enter", _on_enter)
    motion.connect("leave", _on_leave)
    host_widget.add_controller(motion)
    host_widget.connect("realize", _connect_sm)
    host_widget.connect("unmap", lambda *_a: _stop(reset_frame=True))
    host_widget.connect("unrealize", _cleanup)
    host_widget.connect("destroy", _on_destroy)
    _connect_sm()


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
