# -*- coding: utf-8 -*-
"""Display management backend via org.gnome.Mutter.DisplayConfig D-Bus."""

from __future__ import annotations

from typing import Any, Optional

from gi.repository import Gio, GLib

DISPLAY_DEST = "org.gnome.Mutter.DisplayConfig"
DISPLAY_PATH = "/org/gnome/Mutter/DisplayConfig"


def _get_display_proxy() -> Optional[Gio.DBusProxy]:
    try:
        bus = Gio.bus_get_sync(Gio.BusType.SESSION, None)
        return Gio.DBusProxy.new_sync(
            bus,
            Gio.DBusProxyFlags.NONE,
            None,
            DISPLAY_DEST,
            DISPLAY_PATH,
            DISPLAY_DEST,
            None,
        )
    except Exception:
        return None


def parse_display_state(unpacked: Any) -> dict[str, Any]:
    """Parse unpacked GetCurrentState D-Bus tuple into clean Python structures."""
    if not unpacked or len(unpacked) < 3:
        return {"serial": 0, "monitors": [], "logical_monitors": []}

    serial = int(unpacked[0])
    raw_monitors = unpacked[1]
    raw_logical = unpacked[2]

    logical_by_conn: dict[str, dict[str, Any]] = {}
    logical_list: list[dict[str, Any]] = []
    for lm in raw_logical:
        x, y, scale, transform, primary, attached = lm[0], lm[1], float(lm[2]), int(lm[3]), bool(lm[4]), lm[5]
        conns = [str(item[0]) for item in attached if item]
        lm_entry = {
            "x": int(x),
            "y": int(y),
            "scale": scale,
            "transform": transform,
            "primary": primary,
            "connectors": conns,
        }
        logical_list.append(lm_entry)
        for c in conns:
            logical_by_conn[c] = lm_entry

    monitors: list[dict[str, Any]] = []
    for mon in raw_monitors:
        spec, raw_modes, props = mon[0], mon[1], mon[2]
        connector = str(spec[0])
        vendor = str(spec[1])
        product = str(spec[2])
        display_name = str(props.get("display-name") or f"{vendor} {product}".strip() or connector)

        modes: list[dict[str, Any]] = []
        current_mode_id = ""
        for mode in raw_modes:
            mid = str(mode[0])
            w = int(mode[1])
            h = int(mode[2])
            rr = round(float(mode[3]), 2)
            scales = [round(float(s), 2) for s in (mode[5] or (1.0,))]
            mprops = mode[6] or {}
            is_cur = bool(mprops.get("is-current"))
            if is_cur:
                current_mode_id = mid
            modes.append({
                "id": mid,
                "width": w,
                "height": h,
                "resolution": f"{w}x{h}",
                "refresh": rr,
                "scales": scales or [1.0],
                "is_current": is_cur,
            })

        if not current_mode_id and modes:
            current_mode_id = modes[0]["id"]

        lm_info = logical_by_conn.get(connector, {"x": 0, "y": 0, "scale": 1.0, "transform": 0, "primary": False})
        monitors.append({
            "connector": connector,
            "display_name": display_name,
            "modes": modes,
            "current_mode_id": current_mode_id,
            "x": lm_info["x"],
            "y": lm_info["y"],
            "scale": round(float(lm_info["scale"]), 2),
            "transform": int(lm_info["transform"]),
            "primary": bool(lm_info["primary"]),
        })

    return {"serial": serial, "monitors": monitors, "logical_monitors": logical_list}


def get_display_state() -> dict[str, Any]:
    proxy = _get_display_proxy()
    if proxy is None:
        return {"serial": 0, "monitors": [], "logical_monitors": []}
    try:
        res = proxy.call_sync("GetCurrentState", None, Gio.DBusCallFlags.NONE, 3000, None)
        return parse_display_state(res.unpack())
    except Exception:
        return {"serial": 0, "monitors": [], "logical_monitors": []}


def apply_display_config(
    serial: int,
    monitors: list[dict[str, Any]],
    *,
    method: int = 2,
) -> tuple[bool, str]:
    """
    Apply updated monitor configurations via org.gnome.Mutter.DisplayConfig.ApplyMonitorsConfig.
    `method=2` persists with Mutter's reversible confirmation prompt.
    """
    proxy = _get_display_proxy()
    if proxy is None:
        return False, "DisplayConfig service unavailable"

    # Preserve existing multi-monitor relative layout (vertical, custom offsets, or mirrored groups)
    # instead of flattening all monitors into a horizontal row at y=0.
    prepared: list[dict[str, Any]] = []
    for idx, mon in enumerate(monitors):
        mode_map = {m["id"]: m for m in mon.get("modes", [])}
        chosen_id = str(mon.get("selected_mode_id") or mon.get("current_mode_id") or "")
        mode_info = mode_map.get(chosen_id)
        scale = float(mon.get("selected_scale", mon.get("scale", 1.0)))
        transform = int(mon.get("selected_transform", mon.get("transform", 0)))
        old_w = int(mon.get("logical_width", 0))
        old_h = int(mon.get("logical_height", 0))
        if mode_info:
            raw_w = mode_info["height"] if transform in (1, 3) else mode_info["width"]
            raw_h = mode_info["width"] if transform in (1, 3) else mode_info["height"]
            new_w = max(320, int(round(raw_w / max(0.5, scale))))
            new_h = max(240, int(round(raw_h / max(0.5, scale))))
        else:
            new_w = old_w or 1920
            new_h = old_h or 1080
        prepared.append({
            "idx": idx,
            "connector": str(mon["connector"]),
            "mode_id": chosen_id,
            "x": int(mon.get("x", 0)),
            "y": int(mon.get("y", 0)),
            "w": new_w,
            "h": new_h,
            "scale": scale,
            "transform": transform,
            "primary": bool(mon.get("primary", idx == 0)),
        })

    # Detect mirrored monitors (identical existing (x, y)) vs independent positions
    grouped: dict[tuple[int, int], list[dict[str, Any]]] = {}
    has_explicit_coords = any(p["x"] != 0 or p["y"] != 0 for p in prepared)
    if len(prepared) > 1 and not has_explicit_coords:
        # All monitors report (0, 0): check whether they were intentionally mirrored or unpositioned
        if any(m.get("mirrored") for m in monitors):
            grouped[(0, 0)] = prepared
        else:
            cur_x = 0
            for p in prepared:
                p["x"] = cur_x
                p["y"] = 0
                grouped[(cur_x, 0)] = [p]
                cur_x += p["w"]
    else:
        for p in prepared:
            grouped.setdefault((p["x"], p["y"]), []).append(p)

    # Normalize coordinates so top-left bounding box starts at (0, 0) while preserving relative arrangement
    entries_raw = list(grouped.values())
    if entries_raw:
        min_x = min(g[0]["x"] for g in entries_raw)
        min_y = min(g[0]["y"] for g in entries_raw)
        for g in entries_raw:
            for item in g:
                item["x"] -= min_x
                item["y"] -= min_y

    logical_entries: list[tuple[Any, ...]] = []
    for g in entries_raw:
        lead = g[0]
        logical_entries.append((
            int(lead["x"]),
            int(lead["y"]),
            float(lead["scale"]),
            int(lead["transform"]),
            any(item["primary"] for item in g),
            [(item["connector"], item["mode_id"], {}) for item in g],
        ))

    params = GLib.Variant("(uua(iiduba(ssa{sv}))a{sv})", (int(serial), int(method), logical_entries, {}))
    try:
        proxy.call_sync("ApplyMonitorsConfig", params, Gio.DBusCallFlags.NONE, 5000, None)
        return True, ""
    except Exception as exc:
        return False, str(exc)
