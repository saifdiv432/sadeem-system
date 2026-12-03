# -*- coding: utf-8 -*-
"""NetworkManager (nmcli) backend: Wi-Fi, Airplane mode, Ethernet, Hotspot, and Quick DNS."""

from __future__ import annotations

import shutil
from typing import Any, Callable, Optional

from utils import run_command

DNS_PRESETS: dict[str, str] = {
    "auto": "",
    "cloudflare": "1.1.1.1 1.0.0.1",
    "quad9": "9.9.9.9 149.112.112.112",
    "adguard": "94.140.14.14 94.140.15.15",
}


def _split_nmcli_escaped(line: str) -> list[str]:
    """Split an `nmcli -t` colon-delimited line honoring backslash escapes."""
    parts: list[str] = []
    cur: list[str] = []
    esc = False
    for ch in line:
        if esc:
            cur.append(ch)
            esc = False
        elif ch == "\\":
            esc = True
        elif ch == ":":
            parts.append("".join(cur))
            cur.clear()
        else:
            cur.append(ch)
    parts.append("".join(cur))
    return parts


def parse_nmcli_wifi_list(raw_stdout: str) -> list[dict[str, Any]]:
    """Parse `nmcli -t -f IN-USE,SSID,SIGNAL,SECURITY device wifi list` output."""
    by_ssid: dict[str, dict[str, Any]] = {}
    for line in (raw_stdout or "").splitlines():
        if not line.strip():
            continue
        cols = _split_nmcli_escaped(line)
        if len(cols) < 4:
            continue
        in_use = cols[0].strip() == "*"
        ssid = cols[1].strip()
        if not ssid or ssid == "--":
            continue
        try:
            signal = max(0, min(100, int(cols[2].strip() or "0")))
        except ValueError:
            signal = 0
        security = cols[3].strip()
        existing = by_ssid.get(ssid)
        if existing is None or (in_use and not existing["in_use"]) or (signal > existing["signal"] and not existing["in_use"]):
            by_ssid[ssid] = {
                "ssid": ssid,
                "in_use": in_use,
                "signal": signal,
                "security": security,
            }
    return sorted(by_ssid.values(), key=lambda x: (0 if x["in_use"] else 1, -x["signal"], x["ssid"].lower()))


def parse_nmcli_saved_connections(raw_stdout: str) -> list[dict[str, Any]]:
    """Parse `nmcli -t -f NAME,UUID,TYPE,AUTOCONNECT,ACTIVE connection show` output."""
    out: list[dict[str, Any]] = []
    for line in (raw_stdout or "").splitlines():
        if not line.strip():
            continue
        cols = _split_nmcli_escaped(line)
        if len(cols) < 5:
            continue
        ctype = cols[2].strip()
        if "wireless" not in ctype and "wifi" not in ctype:
            continue
        out.append({
            "name": cols[0].strip(),
            "uuid": cols[1].strip(),
            "type": ctype,
            "autoconnect": cols[3].strip().lower() == "yes",
            "active": cols[4].strip().lower() == "yes",
        })
    return sorted(out, key=lambda c: (0 if c["active"] else 1, c["name"].lower()))


def parse_nmcli_ethernet_devices(raw_stdout: str) -> list[dict[str, str]]:
    """Parse `nmcli -t -f DEVICE,TYPE,STATE,CONNECTION device` output for wired interfaces."""
    out: list[dict[str, str]] = []
    for line in (raw_stdout or "").splitlines():
        if not line.strip():
            continue
        cols = _split_nmcli_escaped(line)
        if len(cols) < 4:
            continue
        if cols[1].strip().lower() == "ethernet":
            out.append({
                "device": cols[0].strip(),
                "state": cols[2].strip().lower(),
                "connection": cols[3].strip(),
            })
    return out


def has_nmcli() -> bool:
    return shutil.which("nmcli") is not None


def get_radio_states(*, runner: Optional[Callable[..., Any]] = None) -> dict[str, bool]:
    res = run_command(["nmcli", "-t", "-f", "WIFI,WWAN", "radio"], timeout=6, runner=runner, env_c=True)
    wifi_on = True
    wwan_on = True
    if res.returncode == 0 and res.stdout:
        parts = _split_nmcli_escaped(res.stdout.strip().splitlines()[0])
        if parts:
            wifi_on = parts[0].strip().lower() == "enabled"
        if len(parts) > 1:
            wwan_on = parts[1].strip().lower() == "enabled"
    return {"wifi": wifi_on, "wwan": wwan_on, "airplane": (not wifi_on and not wwan_on)}


def set_wifi_enabled(enabled: bool, *, runner: Optional[Callable[..., Any]] = None) -> bool:
    res = run_command(["nmcli", "radio", "wifi", "on" if enabled else "off"], timeout=8, runner=runner, env_c=True)
    return res.returncode == 0


def set_airplane_mode(enabled: bool, *, runner: Optional[Callable[..., Any]] = None) -> bool:
    res = run_command(["nmcli", "radio", "all", "off" if enabled else "on"], timeout=8, runner=runner, env_c=True)
    return res.returncode == 0


def list_wifi_networks(*, rescan: bool = False, runner: Optional[Callable[..., Any]] = None) -> list[dict[str, Any]]:
    args = ["nmcli", "-t", "-f", "IN-USE,SSID,SIGNAL,SECURITY", "device", "wifi", "list"]
    if rescan:
        args.extend(["--rescan", "yes"])
    res = run_command(args, timeout=18 if rescan else 10, runner=runner, env_c=True)
    if res.returncode != 0:
        return []
    return parse_nmcli_wifi_list(res.stdout or "")


def list_saved_wifi_connections(*, runner: Optional[Callable[..., Any]] = None) -> list[dict[str, Any]]:
    res = run_command(
        ["nmcli", "-t", "-f", "NAME,UUID,TYPE,AUTOCONNECT,ACTIVE", "connection", "show"],
        timeout=8,
        runner=runner,
        env_c=True,
    )
    if res.returncode != 0:
        return []
    return parse_nmcli_saved_connections(res.stdout or "")


def list_ethernet_devices(*, runner: Optional[Callable[..., Any]] = None) -> list[dict[str, str]]:
    res = run_command(["nmcli", "-t", "-f", "DEVICE,TYPE,STATE,CONNECTION", "device"], timeout=6, runner=runner, env_c=True)
    if res.returncode != 0:
        return []
    return parse_nmcli_ethernet_devices(res.stdout or "")


def connect_wifi(ssid: str, password: Optional[str] = None, *, runner: Optional[Callable[..., Any]] = None) -> tuple[bool, str]:
    clean_ssid = (ssid or "").strip()
    if not clean_ssid:
        return False, "Empty SSID"
    cmd = ["nmcli", "device", "wifi", "connect", clean_ssid]
    if password:
        cmd.extend(["password", password])
    res = run_command(cmd, timeout=25, runner=runner, env_c=True)
    return res.returncode == 0, (res.stderr or res.stdout or "").strip()


def disconnect_wifi_ssid(ssid: str, *, runner: Optional[Callable[..., Any]] = None) -> bool:
    res = run_command(["nmcli", "connection", "down", ssid], timeout=12, runner=runner, env_c=True)
    return res.returncode == 0


def forget_connection(uuid: str, *, runner: Optional[Callable[..., Any]] = None) -> bool:
    res = run_command(["nmcli", "connection", "delete", "uuid", uuid], timeout=10, runner=runner, env_c=True)
    return res.returncode == 0


def set_connection_autoconnect(uuid: str, enabled: bool, *, runner: Optional[Callable[..., Any]] = None) -> bool:
    res = run_command(
        ["nmcli", "connection", "modify", uuid, "connection.autoconnect", "yes" if enabled else "no"],
        timeout=10,
        runner=runner,
        env_c=True,
    )
    return res.returncode == 0


def is_hotspot_active(*, runner: Optional[Callable[..., Any]] = None) -> bool:
    res = run_command(["nmcli", "-t", "-f", "NAME", "connection", "show", "--active"], timeout=6, runner=runner, env_c=True)
    if res.returncode != 0:
        return False
    return "Hotspot" in [ln.strip() for ln in (res.stdout or "").splitlines()]


def start_hotspot(ssid: str = "Sadeem-Hotspot", password: str = "Sadeem1234", *, runner: Optional[Callable[..., Any]] = None) -> tuple[bool, str]:
    clean_ssid = (ssid or "Sadeem-Hotspot").strip()
    clean_pw = (password or "Sadeem1234").strip()
    if len(clean_pw) < 8:
        return False, "Hotspot password must be at least 8 characters"
    res = run_command(
        ["nmcli", "device", "wifi", "hotspot", "con-name", "Hotspot", "ssid", clean_ssid, "password", clean_pw],
        timeout=20,
        runner=runner,
        env_c=True,
    )
    return res.returncode == 0, (res.stderr or res.stdout or "").strip()


def stop_hotspot(*, runner: Optional[Callable[..., Any]] = None) -> bool:
    res = run_command(["nmcli", "connection", "down", "Hotspot"], timeout=10, runner=runner, env_c=True)
    return res.returncode == 0


def get_active_dns_preset(*, runner: Optional[Callable[..., Any]] = None) -> str:
    """Inspect active non-loopback connection DNS configuration and match preset key."""
    res = run_command(["nmcli", "-t", "-f", "UUID,TYPE", "connection", "show", "--active"], timeout=6, runner=runner, env_c=True)
    if res.returncode != 0:
        return "auto"
    for ln in (res.stdout or "").splitlines():
        cols = _split_nmcli_escaped(ln)
        if len(cols) < 2 or cols[1].strip() in ("loopback", "bridge", "tun"):
            continue
        uuid = cols[0].strip()
        dres = run_command(["nmcli", "-g", "ipv4.dns", "connection", "show", uuid], timeout=6, runner=runner, env_c=True)
        if dres.returncode == 0:
            dns_val = (dres.stdout or "").strip()
            for k, preset_ips in DNS_PRESETS.items():
                if k != "auto" and preset_ips and preset_ips.split()[0] in dns_val:
                    return k
    return "auto"


def apply_dns_preset(preset_key: str, *, runner: Optional[Callable[..., Any]] = None) -> bool:
    """Apply a Quick DNS preset across active physical/Wi-Fi NetworkManager connections."""
    if preset_key not in DNS_PRESETS:
        raise ValueError(f"Unknown DNS preset: {preset_key!r}")
    dns_ips = DNS_PRESETS[preset_key]
    res = run_command(["nmcli", "-t", "-f", "UUID,TYPE", "connection", "show", "--active"], timeout=6, runner=runner, env_c=True)
    if res.returncode != 0:
        return False
    applied = False
    for ln in (res.stdout or "").splitlines():
        cols = _split_nmcli_escaped(ln)
        if len(cols) < 2 or cols[1].strip() in ("loopback", "bridge", "tun"):
            continue
        uuid = cols[0].strip()
        if preset_key == "auto":
            cmd = ["nmcli", "connection", "modify", uuid, "ipv4.dns", "", "ipv4.ignore-auto-dns", "no"]
        else:
            cmd = ["nmcli", "connection", "modify", uuid, "ipv4.dns", dns_ips, "ipv4.ignore-auto-dns", "yes"]
        mres = run_command(cmd, timeout=8, runner=runner, env_c=True)
        if mres.returncode == 0:
            run_command(["nmcli", "connection", "up", "uuid", uuid], timeout=12, runner=runner, env_c=True)
            applied = True
    return applied
