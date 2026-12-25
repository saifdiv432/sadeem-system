# -*- coding: utf-8 -*-
"""NetworkManager (nmcli) backend: Wi-Fi, Airplane mode, Ethernet, Hotspot, and Quick DNS."""

from __future__ import annotations

import os
import secrets
import shutil
import subprocess
import tempfile
from typing import Any, Callable, Optional

from utils import run_command

DNS_PRESETS: dict[str, str] = {
    "auto": "",
    "cloudflare": "1.1.1.1 1.0.0.1",
    "quad9": "9.9.9.9 149.112.112.112",
    "adguard": "94.140.14.14 94.140.15.15",
}

DNS_V6_PRESETS: dict[str, str] = {
    "auto": "",
    "cloudflare": "2606:4700:4700::1111 2606:4700:4700::1001",
    "quad9": "2620:fe::fe 2620:fe::9",
    "adguard": "2a10:50c0::ad1:ff 2a10:50c0::ad2:ff",
}


def _unescape_nmcli_value(val: str) -> str:
    """Unescape `\\:` and `\\\\` in `nmcli -t` single-field values."""
    out: list[str] = []
    esc = False
    for ch in val:
        if esc:
            out.append(ch)
            esc = False
        elif ch == "\\":
            esc = True
        else:
            out.append(ch)
    if esc:
        out.append("\\")
    return "".join(out)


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
    """Parse `nmcli -t -f IN-USE,SSID,SIGNAL,SECURITY[,FREQ] device wifi list` output."""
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
        freq = cols[4].strip() if len(cols) >= 5 else ""
        existing = by_ssid.get(ssid)
        if existing is None or (in_use and not existing["in_use"]) or (signal > existing["signal"] and not existing["in_use"]):
            by_ssid[ssid] = {
                "ssid": ssid,
                "in_use": in_use,
                "signal": signal,
                "security": security,
                "freq": freq,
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
    args = ["nmcli", "-t", "-f", "IN-USE,SSID,SIGNAL,SECURITY,FREQ", "device", "wifi", "list"]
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


def generate_hotspot_password(length: int = 12) -> str:
    """Generate a strong random ASCII passphrase for Wi-Fi Hotspot (never a hardcoded default)."""
    alphabet = "abcdefghjkmnpqrstuvwxyzABCDEFGHJKLMNPQRSTUVWXYZ23456789"
    return "".join(secrets.choice(alphabet) for _ in range(max(8, int(length))))


def get_or_create_hotspot_password(*, runner: Optional[Callable[..., Any]] = None) -> str:
    """Return existing saved Hotspot PSK if valid, otherwise generate a fresh random passphrase."""
    existing = get_saved_wifi_password("Hotspot", runner=runner)
    if existing and len(existing) >= 8 and existing != "Sadeem1234":
        return existing
    return generate_hotspot_password(12)


def _nmcli_set_psk_stdin(con_id: str, password: str, *, runner: Optional[Callable[..., Any]] = None) -> tuple[bool, str]:
    """Set 802-11-wireless-security.psk via nmcli interactive stdin so secrets never appear in argv."""
    if any(ch in password for ch in ("\n", "\r", "\0")):
        return False, "Password contains invalid control characters"
    if runner is not None:
        res = run_command(
            ["nmcli", "connection", "modify", "--", con_id, "802-11-wireless-security.psk", password],
            timeout=10,
            runner=runner,
            env_c=True,
        )
        return res.returncode == 0, (res.stderr or res.stdout or "").strip()
    env = dict(os.environ)
    env["LC_ALL"] = "C"
    script = f"set 802-11-wireless-security.key-mgmt wpa-psk\nset 802-11-wireless-security.psk {password}\nsave persistent\nquit\n"
    res = subprocess.run(
        ["nmcli", "connection", "edit", con_id],
        input=script,
        text=True,
        capture_output=True,
        timeout=15,
        check=False,
        env=env,
    )
    return res.returncode == 0, (res.stderr or res.stdout or "").strip()


def connect_wifi(ssid: str, password: Optional[str] = None, *, runner: Optional[Callable[..., Any]] = None) -> tuple[bool, str]:
    clean_ssid = (ssid or "").strip()
    if not clean_ssid:
        return False, "Empty SSID"
    if password and any(ch in password for ch in ("\n", "\r", "\0")):
        return False, "Invalid password characters"
    if password and runner is None:
        # Avoid exposing Wi-Fi password in /proc/<pid>/cmdline via temporary 0600 passwd-file
        with tempfile.TemporaryDirectory(prefix="sadeem-nm-") as td:
            os.chmod(td, 0o700)
            pf = os.path.join(td, "passwd")
            fd = os.open(pf, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
            with os.fdopen(fd, "w", encoding="utf-8") as f:
                f.write(f"802-11-wireless-security.psk:{password}\n")
            add_res = run_command(
                [
                    "nmcli", "connection", "add",
                    "type", "wifi",
                    "con-name", clean_ssid,
                    "ssid", clean_ssid,
                    "wifi-sec.key-mgmt", "wpa-psk",
                ],
                timeout=12,
                env_c=True,
            )
            if add_res.returncode == 0:
                ok_psk, err_psk = _nmcli_set_psk_stdin(clean_ssid, password)
                if not ok_psk:
                    run_command(["nmcli", "connection", "delete", clean_ssid], timeout=8, env_c=True)
                    return False, err_psk
                up_res = run_command(
                    ["nmcli", "connection", "up", "id", clean_ssid, "passwd-file", pf],
                    timeout=25,
                    env_c=True,
                )
                return up_res.returncode == 0, (up_res.stderr or up_res.stdout or "").strip()
    cmd = ["nmcli", "device", "wifi", "connect"] + (["--", clean_ssid] if clean_ssid.startswith("-") else [clean_ssid])
    if password:
        cmd.extend(["password", password])
    res = run_command(cmd, timeout=25, runner=runner, env_c=True)
    return res.returncode == 0, (res.stderr or res.stdout or "").strip()


def connect_hidden_wifi(
    ssid: str,
    security: str = "wpa",
    password: Optional[str] = None,
    *,
    runner: Optional[Callable[..., Any]] = None,
) -> tuple[bool, str]:
    """Connect to a hidden Wi-Fi network by SSID and optional security/password."""
    clean_ssid = (ssid or "").strip()
    if not clean_ssid:
        return False, "Empty SSID"
    if password and any(ch in password for ch in ("\n", "\r", "\0")):
        return False, "Invalid password characters"
    if security and security != "none" and password and runner is None:
        add_res = run_command(
            [
                "nmcli", "connection", "add",
                "type", "wifi",
                "con-name", clean_ssid,
                "ssid", clean_ssid,
                "802-11-wireless.hidden", "yes",
                "wifi-sec.key-mgmt", "wpa-psk",
            ],
            timeout=12,
            env_c=True,
        )
        if add_res.returncode == 0:
            ok_psk, err_psk = _nmcli_set_psk_stdin(clean_ssid, password)
            if not ok_psk:
                run_command(["nmcli", "connection", "delete", clean_ssid], timeout=8, env_c=True)
                return False, err_psk
            up_res = run_command(["nmcli", "connection", "up", "id", clean_ssid], timeout=25, env_c=True)
            return up_res.returncode == 0, (up_res.stderr or up_res.stdout or "").strip()
    cmd = ["nmcli", "device", "wifi", "connect"] + (["--", clean_ssid] if clean_ssid.startswith("-") else [clean_ssid]) + ["hidden", "yes"]
    if security and security != "none" and password:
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


def set_connection_metered(uuid: str, metered: bool, *, runner: Optional[Callable[..., Any]] = None) -> bool:
    res = run_command(
        ["nmcli", "connection", "modify", uuid, "connection.metered", "yes" if metered else "no"],
        timeout=10,
        runner=runner,
        env_c=True,
    )
    return res.returncode == 0


def parse_nmcli_kv_lines(raw_stdout: str) -> dict[str, list[str]]:
    """Parse `nmcli -t` key:value output into a dict mapping key -> list of unescaped values."""
    parsed: dict[str, list[str]] = {}
    for line in (raw_stdout or "").splitlines():
        if ":" not in line:
            continue
        k, v = line.split(":", 1)
        clean_k = _unescape_nmcli_value(k).strip()
        clean_v = _unescape_nmcli_value(v).strip()
        if clean_k and clean_v:
            parsed.setdefault(clean_k, []).append(clean_v)
    return parsed


def get_saved_wifi_password(uuid_or_name: str, *, runner: Optional[Callable[..., Any]] = None) -> str:
    """Retrieve stored Wi-Fi pre-shared key via NetworkManager secrets if available."""
    if not uuid_or_name:
        return ""
    if runner is None and not has_nmcli():
        return ""
    try:
        res = run_command(
            ["nmcli", "-s", "-g", "802-11-wireless-security.psk", "connection", "show", uuid_or_name],
            timeout=6,
            runner=runner,
            env_c=True,
        )
    except Exception:
        return ""
    if res.returncode != 0:
        return ""
    return (res.stdout or "").strip()


def get_wifi_connection_details(
    ssid: str,
    *,
    uuid: str = "",
    signal: int = 0,
    security: str = "",
    freq: str = "",
    runner: Optional[Callable[..., Any]] = None,
) -> dict[str, Any]:
    """Gather live IPv4/IPv6, gateway, DNS, MAC, frequency, autoconnect, metered & PSK details."""
    resolved_uuid = uuid
    device = ""
    if not resolved_uuid:
        saved = list_saved_wifi_connections(runner=runner)
        for item in saved:
            if item["name"] == ssid:
                resolved_uuid = item["uuid"]
                break

    con_kv: dict[str, list[str]] = {}
    if resolved_uuid:
        cres = run_command(
            [
                "nmcli",
                "-t",
                "-f",
                ",".join([
                    "connection.interface-name",
                    "connection.autoconnect",
                    "connection.permissions",
                    "connection.metered",
                    "802-11-wireless.ssid",
                    "802-11-wireless.bssid",
                    "802-11-wireless.cloned-mac-address",
                    "802-11-wireless.mtu",
                    "ipv4.method",
                    "ipv4.addresses",
                    "ipv4.gateway",
                    "ipv4.dns",
                    "ipv4.ignore-auto-dns",
                    "ipv4.dns-search",
                    "ipv6.method",
                    "ipv6.dns",
                    "ipv6.ignore-auto-dns",
                    "802-11-wireless-security.key-mgmt",
                    "GENERAL.DEVICES",
                ]),
                "connection",
                "show",
                resolved_uuid,
            ],
            timeout=6,
            runner=runner,
            env_c=True,
        )
        if cres.returncode == 0:
            con_kv = parse_nmcli_kv_lines(cres.stdout or "")
            if con_kv.get("GENERAL.DEVICES"):
                device = con_kv["GENERAL.DEVICES"][0]
            elif con_kv.get("connection.interface-name"):
                device = con_kv["connection.interface-name"][0]

    # Fallback find wifi interface via nmcli device
    if not device:
        dres = run_command(["nmcli", "-t", "-f", "DEVICE,TYPE,STATE,CONNECTION", "device"], timeout=6, runner=runner, env_c=True)
        if dres.returncode == 0:
            for ln in (dres.stdout or "").splitlines():
                cols = _split_nmcli_escaped(ln)
                if len(cols) >= 4 and cols[1].strip() == "wifi":
                    if cols[3].strip() == ssid or not device:
                        device = cols[0].strip()

    dev_kv: dict[str, list[str]] = {}
    if device:
        dshow = run_command(["nmcli", "-t", "device", "show", device], timeout=6, runner=runner, env_c=True)
        if dshow.returncode == 0:
            dev_kv = parse_nmcli_kv_lines(dshow.stdout or "")

    def _first(kv: dict[str, list[str]], prefix: str) -> str:
        for k, vals in kv.items():
            if k == prefix or k.startswith(f"{prefix}["):
                return vals[0]
        return ""

    def _all(kv: dict[str, list[str]], prefix: str) -> list[str]:
        out: list[str] = []
        for k, vals in kv.items():
            if k == prefix or k.startswith(f"{prefix}["):
                out.extend(vals)
        return out

    active_con_name = _first(dev_kv, "GENERAL.CONNECTION")
    is_live_match = active_con_name == ssid or not active_con_name
    ipv4 = _first(dev_kv, "IP4.ADDRESS") if is_live_match else ""
    ipv6 = _first(dev_kv, "IP6.ADDRESS") if is_live_match else ""
    gateway = _first(dev_kv, "IP4.GATEWAY") if is_live_match else ""
    dns_list = _all(dev_kv, "IP4.DNS") if is_live_match else []
    mac = _first(dev_kv, "GENERAL.HWADDR")

    key_mgmt = _first(con_kv, "802-11-wireless-security.key-mgmt")
    sec_str = security or key_mgmt or "-"
    autoconnect = (_first(con_kv, "connection.autoconnect").lower() != "no")
    shared_users = not bool(_first(con_kv, "connection.permissions"))
    metered = (_first(con_kv, "connection.metered").lower() == "yes")
    psk = get_saved_wifi_password(resolved_uuid or ssid, runner=runner) if ("wpa" in sec_str.lower() or "wep" in sec_str.lower() or "sae" in key_mgmt.lower() or key_mgmt) else ""

    raw_mtu = _first(con_kv, "802-11-wireless.mtu")
    mtu_val = 0 if (not raw_mtu or raw_mtu == "auto") else int(raw_mtu) if raw_mtu.isdigit() else 0
    raw_ip4_cfg = _first(con_kv, "ipv4.addresses")
    ip4_addr_cfg, ip4_prefix_cfg = (raw_ip4_cfg.split("/", 1) + ["24"])[:2] if raw_ip4_cfg else ("", "24")

    return {
        "ssid": _first(con_kv, "802-11-wireless.ssid") or ssid,
        "uuid": resolved_uuid,
        "device": device or "-",
        "signal": signal,
        "security": sec_str,
        "freq": freq or "-",
        "ipv4": ipv4 or "-",
        "ipv6": ipv6 or "-",
        "gateway": gateway or "-",
        "dns": ", ".join(dns_list) if dns_list else "-",
        "mac": mac or "-",
        "autoconnect": autoconnect,
        "shared_users": shared_users,
        "metered": metered,
        "bssid": _first(con_kv, "802-11-wireless.bssid"),
        "cloned_mac": _first(con_kv, "802-11-wireless.cloned-mac-address"),
        "mtu": mtu_val,
        "ipv4_method": _first(con_kv, "ipv4.method") or "auto",
        "ipv4_addr_cfg": ip4_addr_cfg,
        "ipv4_prefix_cfg": ip4_prefix_cfg,
        "ipv4_gateway_cfg": _first(con_kv, "ipv4.gateway"),
        "ipv4_dns_cfg": _first(con_kv, "ipv4.dns"),
        "ipv4_dns_auto": _first(con_kv, "ipv4.ignore-auto-dns").lower() != "yes",
        "ipv4_dns_search": _first(con_kv, "ipv4.dns-search"),
        "ipv6_method": _first(con_kv, "ipv6.method") or "auto",
        "ipv6_dns_cfg": _first(con_kv, "ipv6.dns"),
        "ipv6_dns_auto": _first(con_kv, "ipv6.ignore-auto-dns").lower() != "yes",
        "key_mgmt": key_mgmt or "none",
        "password": psk,
    }


def apply_wifi_connection_settings(
    uuid: str,
    cfg: dict[str, Any],
    *,
    runner: Optional[Callable[..., Any]] = None,
) -> tuple[bool, str]:
    """Apply updated 5-tab Wi-Fi settings cleanly via `nmcli connection modify <uuid>`."""
    if not uuid:
        return False, "Missing connection UUID"
    args: list[str] = ["nmcli", "connection", "modify", uuid]

    if "autoconnect" in cfg:
        args.extend(["connection.autoconnect", "yes" if cfg["autoconnect"] else "no"])
    if "metered" in cfg:
        args.extend(["connection.metered", "yes" if cfg["metered"] else "no"])
    if "shared_users" in cfg:
        if cfg["shared_users"]:
            args.extend(["connection.permissions", ""])
        else:
            user = os.environ.get("USER") or os.environ.get("LOGNAME") or ""
            if user:
                args.extend(["connection.permissions", f"user:{user}"])

    # Identity
    if cfg.get("ssid"):
        args.extend(["802-11-wireless.ssid", str(cfg["ssid"]).strip()])
    if "bssid" in cfg:
        args.extend(["802-11-wireless.bssid", str(cfg["bssid"]).strip()])
    if "cloned_mac" in cfg:
        args.extend(["802-11-wireless.cloned-mac-address", str(cfg["cloned_mac"]).strip()])
    if "mtu" in cfg:
        mtu_n = int(cfg["mtu"] or 0)
        args.extend(["802-11-wireless.mtu", str(mtu_n) if mtu_n > 0 else "auto"])

    # IPv4
    if "ipv4_method" in cfg:
        ip4_m = str(cfg["ipv4_method"])
        if ip4_m == "manual":
            addr = str(cfg.get("ipv4_addr_cfg") or "").strip()
            if not addr:
                return False, "Manual IPv4 configuration requires an IPv4 address"
            pref = str(cfg.get("ipv4_prefix_cfg") or "24").strip() or "24"
            gw = str(cfg.get("ipv4_gateway_cfg") or "").strip()
            args.extend(["ipv4.method", ip4_m])
            cidr = addr if "/" in addr else f"{addr}/{pref}"
            args.extend(["ipv4.addresses", cidr, "ipv4.gateway", gw])
        else:
            args.extend(["ipv4.method", ip4_m, "ipv4.addresses", "", "ipv4.gateway", ""])
    if "ipv4_dns_cfg" in cfg:
        args.extend(["ipv4.dns", str(cfg["ipv4_dns_cfg"]).strip()])
    if "ipv4_dns_auto" in cfg:
        args.extend(["ipv4.ignore-auto-dns", "no" if cfg["ipv4_dns_auto"] else "yes"])
    if "ipv4_dns_search" in cfg:
        args.extend(["ipv4.dns-search", str(cfg["ipv4_dns_search"]).strip()])

    # IPv6
    ip6_m = str(cfg.get("ipv6_method") or "")
    if "ipv6_method" in cfg:
        args.extend(["ipv6.method", ip6_m])
    if ip6_m not in ("disabled", "ignore"):
        if "ipv6_dns_cfg" in cfg:
            args.extend(["ipv6.dns", str(cfg["ipv6_dns_cfg"]).strip()])
        if "ipv6_dns_auto" in cfg:
            args.extend(["ipv6.ignore-auto-dns", "no" if cfg["ipv6_dns_auto"] else "yes"])

    # Security
    km = str(cfg.get("key_mgmt") or "")
    remove_sec = (km == "none")
    if km and not remove_sec:
        args.extend(["802-11-wireless-security.key-mgmt", km])
        if cfg.get("password"):
            args.extend(["802-11-wireless-security.psk", str(cfg["password"])])

    err_msg = ""
    if len(args) > 4:
        res = run_command(args, timeout=15, runner=runner, env_c=True)
        err_msg = (res.stderr or res.stdout or "").strip()
        if res.returncode != 0:
            return False, err_msg

    if remove_sec:
        rem_res = run_command(
            ["nmcli", "connection", "modify", uuid, "remove", "802-11-wireless-security"],
            timeout=10,
            runner=runner,
            env_c=True,
        )
        if rem_res.returncode != 0:
            rem_err = (rem_res.stderr or rem_res.stdout or "").strip()
            low_err = rem_err.lower()
            if not any(tok in low_err for tok in ("not present", "doesn't exist", "does not exist", "not found")):
                return False, rem_err

    if cfg.get("reactivate", False):
        run_command(["nmcli", "connection", "up", "uuid", uuid], timeout=15, runner=runner, env_c=True)
    return True, err_msg


def is_hotspot_active(*, runner: Optional[Callable[..., Any]] = None) -> bool:
    res = run_command(["nmcli", "-t", "-f", "NAME", "connection", "show", "--active"], timeout=6, runner=runner, env_c=True)
    if res.returncode != 0:
        return False
    return "Hotspot" in [ln.strip() for ln in (res.stdout or "").splitlines()]


def start_hotspot(ssid: str = "Sadeem-Hotspot", password: Optional[str] = None, *, runner: Optional[Callable[..., Any]] = None) -> tuple[bool, str]:
    clean_ssid = (ssid or "Sadeem-Hotspot").strip()
    clean_pw = (password if password is not None else get_or_create_hotspot_password(runner=runner)).strip()
    if len(clean_pw) < 8:
        return False, "Hotspot password must be at least 8 characters"
    if any(ch in clean_pw for ch in ("\n", "\r", "\0")):
        return False, "Hotspot password contains invalid characters"
    if runner is None:
        # Create/update Hotspot profile without passing PSK on CLI argv
        run_command(["nmcli", "connection", "delete", "Hotspot"], timeout=8, env_c=True)
        add_res = run_command(
            [
                "nmcli", "connection", "add",
                "type", "wifi",
                "ifname", "*",
                "con-name", "Hotspot",
                "autoconnect", "no",
                "ssid", clean_ssid,
                "802-11-wireless.mode", "ap",
                "802-11-wireless.band", "bg",
                "ipv4.method", "shared",
                "wifi-sec.key-mgmt", "wpa-psk",
            ],
            timeout=12,
            env_c=True,
        )
        if add_res.returncode == 0:
            ok_psk, err_psk = _nmcli_set_psk_stdin("Hotspot", clean_pw)
            if not ok_psk:
                return False, err_psk
            up_res = run_command(["nmcli", "connection", "up", "Hotspot"], timeout=20, env_c=True)
            return up_res.returncode == 0, (up_res.stderr or up_res.stdout or "").strip()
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
    """Inspect active non-loopback connection DNS configuration (IPv4 & IPv6) and match preset key."""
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
            dns_val = _unescape_nmcli_value((dres.stdout or "").strip())
            for k, preset_ips in DNS_PRESETS.items():
                if k != "auto" and preset_ips and preset_ips.split()[0] in dns_val:
                    return k
        dres6 = run_command(["nmcli", "-g", "ipv6.dns", "connection", "show", uuid], timeout=6, runner=runner, env_c=True)
        if dres6.returncode == 0:
            dns6_val = _unescape_nmcli_value((dres6.stdout or "").strip())
            for k, preset_ips6 in DNS_V6_PRESETS.items():
                if k != "auto" and preset_ips6 and preset_ips6.split()[0] in dns6_val:
                    return k
    return "auto"


def _reapply_or_up_connection(uuid: str, *, runner: Optional[Callable[..., Any]] = None) -> None:
    """Apply modified DNS in-place via `nmcli device reapply` when possible, falling back to `up`."""
    dev_res = run_command(
        ["nmcli", "-g", "GENERAL.DEVICES", "connection", "show", uuid],
        timeout=6,
        runner=runner,
        env_c=True,
    )
    dev_lines = [ln.strip() for ln in (dev_res.stdout or "").splitlines() if ln.strip()] if dev_res.returncode == 0 else []
    dev = _unescape_nmcli_value(dev_lines[0]) if dev_lines else ""
    if dev:
        r_app = run_command(["nmcli", "device", "reapply", dev], timeout=8, runner=runner, env_c=True)
        if r_app.returncode == 0:
            return
    run_command(["nmcli", "connection", "up", "uuid", uuid], timeout=12, runner=runner, env_c=True)


def apply_dns_preset(preset_key: str, *, runner: Optional[Callable[..., Any]] = None) -> bool:
    """Apply a Quick DNS preset (IPv4 + IPv6) across active NetworkManager connections."""
    if preset_key not in DNS_PRESETS:
        raise ValueError(f"Unknown DNS preset: {preset_key!r}")
    dns_ips = DNS_PRESETS[preset_key]
    dns6_ips = DNS_V6_PRESETS.get(preset_key, "")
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
            v6_res = run_command(["nmcli", "-g", "ipv6.method", "connection", "show", uuid], timeout=6, runner=runner, env_c=True)
            v6_method = (v6_res.stdout or "").strip().lower() if v6_res.returncode == 0 else ""
            if v6_method not in ("disabled", "ignore"):
                if preset_key == "auto":
                    cmd6 = ["nmcli", "connection", "modify", uuid, "ipv6.dns", "", "ipv6.ignore-auto-dns", "no"]
                else:
                    cmd6 = ["nmcli", "connection", "modify", uuid, "ipv6.dns", dns6_ips, "ipv6.ignore-auto-dns", "yes"]
                run_command(cmd6, timeout=8, runner=runner, env_c=True)
            _reapply_or_up_connection(uuid, runner=runner)
            applied = True
    return applied
