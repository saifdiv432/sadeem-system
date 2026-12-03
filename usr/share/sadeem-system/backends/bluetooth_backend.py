# -*- coding: utf-8 -*-
"""Bluetooth management backend powered by bluetoothctl with strict MAC validation."""

from __future__ import annotations

import re
import shutil
from typing import Any, Callable, Optional

from utils import run_command

MAC_RE = re.compile(r"^([0-9A-Fa-f]{2}:){5}[0-9A-Fa-f]{2}$")


def validate_mac_address(mac: str) -> str:
    clean = (mac or "").strip().upper()
    if not MAC_RE.fullmatch(clean):
        raise ValueError(f"Invalid Bluetooth MAC address: {mac!r}")
    return clean


def has_bluetoothctl() -> bool:
    return shutil.which("bluetoothctl") is not None


def get_bluetooth_state(*, runner: Optional[Callable[..., Any]] = None) -> dict[str, bool]:
    res = run_command(["bluetoothctl", "show"], timeout=6, runner=runner, env_c=True)
    out = res.stdout or ""
    available = res.returncode == 0 and ("Controller " in out)
    powered = "Powered: yes" in out
    discovering = "Discovering: yes" in out
    return {"available": available, "powered": powered, "discovering": discovering}


def set_bluetooth_power(enabled: bool, *, runner: Optional[Callable[..., Any]] = None) -> bool:
    res = run_command(["bluetoothctl", "power", "on" if enabled else "off"], timeout=8, runner=runner, env_c=True)
    return res.returncode == 0


def parse_bluetoothctl_devices(raw_stdout: str) -> list[dict[str, str]]:
    """Parse `bluetoothctl devices` output lines (`Device AA:BB:CC:DD:EE:FF Name`)."""
    out: list[dict[str, str]] = []
    seen: set[str] = set()
    for line in (raw_stdout or "").splitlines():
        m = re.match(r"^\s*Device\s+([0-9A-Fa-f:]{17})\s*(.*)$", line)
        if not m:
            continue
        mac = m.group(1).upper()
        if mac in seen:
            continue
        seen.add(mac)
        name = m.group(2).strip() or mac
        out.append({"mac": mac, "name": name})
    return out


def parse_bluetoothctl_info(raw_stdout: str) -> dict[str, Any]:
    out: dict[str, Any] = {
        "paired": False,
        "connected": False,
        "trusted": False,
        "icon": "bluetooth-symbolic",
        "is_audio": False,
    }
    for line in (raw_stdout or "").splitlines():
        s = line.strip()
        if s.startswith("Paired:"):
            out["paired"] = s.endswith("yes")
        elif s.startswith("Connected:"):
            out["connected"] = s.endswith("yes")
        elif s.startswith("Trusted:"):
            out["trusted"] = s.endswith("yes")
        elif s.startswith("Icon:"):
            icon_val = s.split(":", 1)[1].strip()
            if icon_val:
                out["icon"] = f"{icon_val}-symbolic" if not icon_val.endswith("-symbolic") else icon_val
                if any(tok in icon_val.lower() for tok in ("audio", "headset", "headphone", "speaker")):
                    out["is_audio"] = True
        elif s.startswith("UUID:"):
            low = s.lower()
            if any(tok in low for tok in ("audio", "a2dp", "handsfree", "headset", "avrcp")):
                out["is_audio"] = True
    return out


def classify_bluetooth_device_type(icon_name: str, is_audio: bool = False) -> str:
    """Return translation key suffix describing a Bluetooth device category."""
    low = (icon_name or "").lower()
    if "headphone" in low or "headset" in low:
        return "bt_type_headset"
    if "speaker" in low or "audio" in low or is_audio:
        return "bt_type_audio"
    if "mouse" in low:
        return "bt_type_mouse"
    if "keyboard" in low:
        return "bt_type_keyboard"
    if "phone" in low:
        return "bt_type_phone"
    return "bt_type_other"


def list_bluetooth_devices(*, scan_first: bool = False, runner: Optional[Callable[..., Any]] = None) -> list[dict[str, Any]]:
    """List paired and discovered Bluetooth devices with live connection status."""
    if scan_first:
        run_command(["bluetoothctl", "--timeout", "5", "scan", "on"], timeout=10, runner=runner, env_c=True)

    dres = run_command(["bluetoothctl", "devices"], timeout=8, runner=runner, env_c=True)
    if dres.returncode != 0:
        return []
    devices = parse_bluetoothctl_devices(dres.stdout or "")
    results: list[dict[str, Any]] = []
    for dev in devices:
        ires = run_command(["bluetoothctl", "info", dev["mac"]], timeout=5, runner=runner, env_c=True)
        info = parse_bluetoothctl_info(ires.stdout or "") if ires.returncode == 0 else {}
        results.append({
            "mac": dev["mac"],
            "name": dev["name"],
            "paired": bool(info.get("paired")),
            "connected": bool(info.get("connected")),
            "trusted": bool(info.get("trusted")),
            "icon": str(info.get("icon") or "bluetooth-symbolic"),
            "is_audio": bool(info.get("is_audio")),
        })
    return sorted(results, key=lambda d: (0 if d["connected"] else (1 if d["paired"] else 2), d["name"].lower()))


def connect_bluetooth_device(mac: str, *, runner: Optional[Callable[..., Any]] = None) -> bool:
    clean = validate_mac_address(mac)
    return run_command(["bluetoothctl", "connect", clean], timeout=20, runner=runner, env_c=True).returncode == 0


def disconnect_bluetooth_device(mac: str, *, runner: Optional[Callable[..., Any]] = None) -> bool:
    clean = validate_mac_address(mac)
    return run_command(["bluetoothctl", "disconnect", clean], timeout=12, runner=runner, env_c=True).returncode == 0


def pair_bluetooth_device(mac: str, *, runner: Optional[Callable[..., Any]] = None) -> bool:
    clean = validate_mac_address(mac)
    p = run_command(["bluetoothctl", "pair", clean], timeout=25, runner=runner, env_c=True)
    if p.returncode != 0:
        return False
    run_command(["bluetoothctl", "trust", clean], timeout=8, runner=runner, env_c=True)
    run_command(["bluetoothctl", "connect", clean], timeout=15, runner=runner, env_c=True)
    return True


def remove_bluetooth_device(mac: str, *, runner: Optional[Callable[..., Any]] = None) -> bool:
    clean = validate_mac_address(mac)
    return run_command(["bluetoothctl", "remove", clean], timeout=10, runner=runner, env_c=True).returncode == 0
