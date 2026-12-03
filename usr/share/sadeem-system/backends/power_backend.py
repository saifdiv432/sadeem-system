# -*- coding: utf-8 -*-
"""Power, battery health/cycles/charge threshold, UPower devices, and PowerProfiles backend."""

from __future__ import annotations

import os
import re
import shutil
from typing import Any, Callable, Optional

from gi.repository import Gio, GLib

from utils import run_command

POWER_SUPPLY_DIR = "/sys/class/power_supply"
_UPOWER_STATES: dict[int, str] = {
    0: "unknown",
    1: "charging",
    2: "discharging",
    3: "empty",
    4: "fully-charged",
    5: "pending-charge",
    6: "pending-discharge",
}


def _read_int(path: str) -> Optional[int]:
    try:
        with open(path, "r", encoding="utf-8") as f:
            return int(f.read().strip())
    except Exception:
        return None


def _read_str(path: str) -> str:
    try:
        with open(path, "r", encoding="utf-8") as f:
            return f.read().strip()
    except Exception:
        return ""


def read_battery_health(power_supply_root: str = POWER_SUPPLY_DIR) -> Optional[dict[str, Any]]:
    """Read primary laptop battery charge, status, health %, cycle count, and threshold support."""
    if not os.path.isdir(power_supply_root):
        return None
    for name in sorted(os.listdir(power_supply_root)):
        if not name.startswith("BAT"):
            continue
        bat_dir = os.path.join(power_supply_root, name)
        if not os.path.isdir(bat_dir):
            continue
        cap = _read_int(os.path.join(bat_dir, "capacity"))
        status = _read_str(os.path.join(bat_dir, "status")) or "Unknown"
        cycles = _read_int(os.path.join(bat_dir, "cycle_count"))

        full = _read_int(os.path.join(bat_dir, "energy_full")) or _read_int(os.path.join(bat_dir, "charge_full"))
        design = _read_int(os.path.join(bat_dir, "energy_full_design")) or _read_int(os.path.join(bat_dir, "charge_full_design"))
        health_pct: Optional[float] = None
        if full and design and design > 0:
            health_pct = round(min(100.0, (full / float(design)) * 100.0), 1)

        thresh_path = os.path.join(bat_dir, "charge_control_end_threshold")
        supports_threshold = os.path.isfile(thresh_path)
        threshold_val = _read_int(thresh_path) if supports_threshold else None

        return {
            "name": name,
            "capacity": cap if cap is not None else 0,
            "status": status,
            "cycles": cycles if (cycles is not None and cycles > 0) else None,
            "health_pct": health_pct,
            "supports_threshold": supports_threshold,
            "threshold_val": threshold_val,
            "threshold_path": thresh_path,
        }
    return None


def set_charge_limit_threshold(
    threshold_path: str,
    limit: int,
    *,
    runner: Optional[Callable[..., Any]] = None,
) -> bool:
    """Safely write battery charge threshold (e.g. 80 or 100) using validated path & value."""
    val = 80 if int(limit) <= 85 else 100
    real_p = os.path.realpath(threshold_path)
    if not real_p.startswith("/sys/") or not real_p.endswith("/charge_control_end_threshold"):
        raise ValueError(f"Unsafe battery threshold sysfs path: {threshold_path!r}")
    try:
        with open(real_p, "w", encoding="utf-8") as f:
            f.write(f"{val}\n")
        return True
    except PermissionError:
        pass
    except Exception:
        pass

    # Fallback via pkexec python helper (no bash -c)
    res = run_command(
        [
            "pkexec",
            "python3",
            "-c",
            "import sys; open(sys.argv[1], 'w').write(sys.argv[2] + '\\n')",
            real_p,
            str(val),
        ],
        timeout=25,
        runner=runner,
    )
    return res.returncode == 0


def parse_upower_devices(raw_stdout: str) -> list[dict[str, str]]:
    """Extract auxiliary connected wireless batteries (mice, headphones, keyboards) from `upower -d`."""
    blocks = re.split(r"(?=^Device:\s+)", raw_stdout or "", flags=re.MULTILINE)
    out: list[dict[str, str]] = []
    seen_paths: set[str] = set()
    for blk in blocks:
        if not blk.strip().startswith("Device:"):
            continue
        lines = blk.splitlines()
        dev_path = lines[0].split("Device:", 1)[1].strip()
        if not dev_path or dev_path in seen_paths:
            continue
        if "/battery_BAT" in dev_path or "/line_power_" in dev_path or "/DisplayDevice" in dev_path:
            continue
        model = ""
        native_path = ""
        pct = ""
        state = ""
        present = True
        for ln in lines[1:]:
            s = ln.strip()
            if s.startswith("model:"):
                model = s.split(":", 1)[1].strip()
            elif s.startswith("native-path:"):
                native_path = s.split(":", 1)[1].strip()
            elif s.startswith("percentage:"):
                pct = s.split(":", 1)[1].strip()
            elif s.startswith("state:"):
                val = s.split(":", 1)[1].strip().lower()
                state = "" if val in ("unknown", "none", "") else val
            elif s.startswith("present:"):
                present = s.split(":", 1)[1].strip().lower() == "yes"
        if present and pct and (model or dev_path):
            seen_paths.add(dev_path)
            out.append({
                "path": dev_path,
                "native_path": native_path,
                "name": model or os.path.basename(dev_path),
                "percentage": pct,
                "state": state,
            })
    return out


def _list_upower_dbus_devices() -> Optional[list[dict[str, str]]]:
    """Query org.freedesktop.UPower directly over system D-Bus for clean peripheral batteries."""
    try:
        bus = Gio.bus_get_sync(Gio.BusType.SYSTEM, None)
        proxy = Gio.DBusProxy.new_sync(
            bus, Gio.DBusProxyFlags.NONE, None, "org.freedesktop.UPower", "/org/freedesktop/UPower", "org.freedesktop.UPower", None
        )
        paths = proxy.call_sync("EnumerateDevices", None, Gio.DBusCallFlags.NONE, 3000, None).unpack()[0]
        out: list[dict[str, str]] = []
        for dev_path in paths:
            pstr = str(dev_path)
            if "/battery_BAT" in pstr or "/line_power_" in pstr or "/DisplayDevice" in pstr:
                continue
            p_proxy = Gio.DBusProxy.new_sync(
                bus, Gio.DBusProxyFlags.NONE, None, "org.freedesktop.UPower", pstr, "org.freedesktop.DBus.Properties", None
            )
            props = p_proxy.call_sync(
                "GetAll", GLib.Variant("(s)", ("org.freedesktop.UPower.Device",)), Gio.DBusCallFlags.NONE, 3000, None
            ).unpack()[0]
            dtype = int(props.get("Type") or 0)
            is_present = bool(props.get("IsPresent"))
            if dtype in (0, 1, 2) or not is_present:
                continue
            pct = float(props.get("Percentage") or 0.0)
            model = str(props.get("Model") or "").strip() or os.path.basename(pstr)
            native_path = str(props.get("NativePath") or "").strip()
            st_code = int(props.get("State") or 0)
            st_str = _UPOWER_STATES.get(st_code, "")
            if st_str == "unknown":
                st_str = ""
            out.append({
                "path": pstr,
                "native_path": native_path,
                "name": model,
                "percentage": f"{int(round(pct))}%",
                "state": st_str,
            })
        return out
    except Exception:
        return None


def list_wireless_battery_devices(*, runner: Optional[Callable[..., Any]] = None) -> list[dict[str, str]]:
    if runner is None:
        dbus_devs = _list_upower_dbus_devices()
        if dbus_devs is not None:
            return dbus_devs
    if runner is None and not shutil.which("upower"):
        return []
    res = run_command(["upower", "-d"], timeout=8, runner=runner, env_c=True)
    return parse_upower_devices(res.stdout or "") if res.returncode == 0 else []


def get_upower_battery_for_mac(mac: str, *, runner: Optional[Callable[..., Any]] = None) -> Optional[dict[str, str]]:
    """Return UPower peripheral battery info matching a Bluetooth MAC (`XX:YY:...`), if present."""
    clean_us = (mac or "").strip().upper().replace(":", "_")
    clean_col = (mac or "").strip().upper()
    if not clean_us:
        return None
    for dev in list_wireless_battery_devices(runner=runner):
        hay = f"{dev.get('path', '')} {dev.get('native_path', '')}".upper()
        if clean_us in hay or clean_col in hay:
            return dev
    return None


def _get_power_profiles_proxy() -> Optional[Gio.DBusProxy]:
    try:
        bus = Gio.bus_get_sync(Gio.BusType.SYSTEM, None)
        for dest, path in (
            ("org.freedesktop.UPower.PowerProfiles", "/org/freedesktop/UPower/PowerProfiles"),
            ("net.hadess.PowerProfiles", "/net/hadess/PowerProfiles"),
        ):
            proxy = Gio.DBusProxy.new_sync(bus, Gio.DBusProxyFlags.NONE, None, dest, path, dest, None)
            if proxy.get_cached_property("ActiveProfile") is not None:
                return proxy
    except Exception:
        pass
    return None


def get_active_power_profile() -> tuple[bool, str, list[str]]:
    """Return (supported, active_profile, available_profiles)."""
    proxy = _get_power_profiles_proxy()
    if proxy is None:
        return False, "balanced", ["balanced", "power-saver"]
    try:
        active_v = proxy.get_cached_property("ActiveProfile")
        active = str(active_v.unpack()) if active_v else "balanced"
        profs_v = proxy.get_cached_property("Profiles")
        avail: list[str] = []
        if profs_v:
            for item in profs_v.unpack():
                if isinstance(item, dict) and item.get("Profile"):
                    avail.append(str(item["Profile"]))
        if not avail:
            avail = ["performance", "balanced", "power-saver"]
        return True, active, avail
    except Exception:
        return False, "balanced", ["balanced", "power-saver"]


def set_active_power_profile(profile_name: str) -> bool:
    proxy = _get_power_profiles_proxy()
    if proxy is None:
        return False
    try:
        dest = proxy.get_name()
        proxy.call_sync(
            "org.freedesktop.DBus.Properties.Set",
            GLib.Variant("(ssv)", (dest, "ActiveProfile", GLib.Variant("s", profile_name))),
            Gio.DBusCallFlags.NONE,
            3000,
            None,
        )
        return True
    except Exception:
        return False
