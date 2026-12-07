# -*- coding: utf-8 -*-
"""System administration, hardware info, privacy cleanup, and atomic recovery backend."""

from __future__ import annotations

from datetime import datetime
import json
import os
import platform
import re
import shutil
import socket
import subprocess
from typing import Any, Callable, Optional
import xml.etree.ElementTree as ET

from utils import atomic_write_text, run_command

SYSTEM_EXTENSIONS_DIR = "/usr/share/gnome-shell/extensions"
USER_EXTENSIONS_DIR = os.path.expanduser("~/.local/share/gnome-shell/extensions")

_HOSTNAME_RE = re.compile(r"^[a-zA-Z0-9]([a-zA-Z0-9-]{0,61}[a-zA-Z0-9])?$")


def format_ostree_timestamp(ts: Any) -> str:
    """Format an rpm-ostree deployment timestamp (epoch int or str) cleanly."""
    if ts is None or ts == "":
        return ""
    try:
        if isinstance(ts, (int, float)):
            return datetime.fromtimestamp(float(ts)).strftime("%Y-%m-%d %H:%M")
        return str(ts).strip()
    except Exception:
        return ""


def parse_ostree_deployments(raw_json: Optional[str]) -> dict[str, Any]:
    """
    Parse `rpm-ostree status --json` safely, distinguishing booted, staged, rollback,
    plus full indexed `deployments` list with `pinned` flags.
    """
    result: dict[str, Any] = {"booted": None, "staged": None, "rollback": None, "deployments": []}
    if not isinstance(raw_json, str) or not raw_json.strip():
        return result

    try:
        data = json.loads(raw_json)
    except Exception:
        return result

    if not isinstance(data, dict):
        return result

    deployments = data.get("deployments")
    if not isinstance(deployments, list):
        return result

    for idx, dep in enumerate(deployments):
        if not isinstance(dep, dict):
            continue
        meta = dep.get("base-commit-meta")
        meta_ver = meta.get("version") if isinstance(meta, dict) else None
        version = str(dep.get("version") or meta_ver or "").strip()
        origin = str(dep.get("origin") or dep.get("container-image-reference") or "").strip()
        is_booted = bool(dep.get("booted"))
        is_staged = bool(dep.get("staged"))
        is_pinned = bool(dep.get("pinned"))
        entry = {
            "index": idx,
            "version": version,
            "timestamp": dep.get("timestamp"),
            "origin": origin,
            "pinned": is_pinned,
            "booted": is_booted,
            "staged": is_staged,
        }
        result["deployments"].append(entry)

        if is_booted:
            if result["booted"] is None:
                result["booted"] = entry
        elif is_staged:
            # Staged deployment awaits reboot and must never be treated as rollback target.
            if result["staged"] is None:
                result["staged"] = entry
        else:
            if result["rollback"] is None:
                result["rollback"] = entry

    return result


def list_ostree_deployments(*, runner: Optional[Callable[..., Any]] = None) -> dict[str, Any]:
    """Query `rpm-ostree status --json` and return parsed deployments dict."""
    try:
        res = run_command(["rpm-ostree", "status", "--json"], timeout=15, runner=runner)
        if res.returncode == 0 and res.stdout and res.stdout.strip():
            return parse_ostree_deployments(res.stdout)
    except Exception:
        pass
    return {"booted": None, "staged": None, "rollback": None, "deployments": []}


def pin_ostree_deployment(
    index: int = 0,
    *,
    unpin: bool = False,
    runner: Optional[Callable[..., Any]] = None,
) -> subprocess.CompletedProcess:
    """Pin or unpin an ostree deployment by non-negative integer index using pkexec."""
    idx_int = int(index)
    if idx_int < 0 or idx_int > 64:
        raise ValueError(f"Invalid ostree deployment index: {index!r}")
    cmd = ["pkexec", "ostree", "admin", "pin"]
    if unpin:
        cmd.append("-u")
    cmd.append(str(idx_int))
    return run_command(cmd, timeout=90, runner=runner)


def rollback_ostree_deployment(*, runner: Optional[Callable[..., Any]] = None) -> subprocess.CompletedProcess:
    """Stage rollback to previous rpm-ostree deployment using pkexec."""
    return run_command(["pkexec", "rpm-ostree", "rollback"], timeout=180, runner=runner)


def find_shadowed_extensions(
    user_ext_dir: str = USER_EXTENSIONS_DIR,
    sys_ext_dir: str = SYSTEM_EXTENSIONS_DIR,
) -> list[str]:
    """Return sorted UUIDs of user extensions shadowing system-wide Sadeem extensions."""
    if not os.path.isdir(user_ext_dir) or not os.path.isdir(sys_ext_dir):
        return []
    try:
        sys_uuids = {
            name for name in os.listdir(sys_ext_dir)
            if os.path.isdir(os.path.join(sys_ext_dir, name))
        }
        user_entries = set(os.listdir(user_ext_dir))
    except OSError:
        return []
    return sorted(sys_uuids & user_entries)


def remove_shadowed_extensions(
    uuids: list[str],
    user_ext_dir: str = USER_EXTENSIONS_DIR,
    sys_ext_dir: str = SYSTEM_EXTENSIONS_DIR,
) -> tuple[list[str], list[tuple[str, str]]]:
    """Safely remove user extension entries that shadow built-in system extensions."""
    removed: list[str] = []
    errors: list[tuple[str, str]] = []
    user_root = os.path.realpath(user_ext_dir)

    try:
        sys_uuids = {
            name for name in os.listdir(sys_ext_dir)
            if os.path.isdir(os.path.join(sys_ext_dir, name))
        }
    except OSError as exc:
        return removed, [("*", str(exc))]

    for uuid in uuids:
        if not uuid or "/" in uuid or "\\" in uuid or uuid in (".", ".."):
            errors.append((uuid, "invalid extension UUID"))
            continue
        if uuid not in sys_uuids:
            errors.append((uuid, "not a system extension"))
            continue
        target = os.path.join(user_ext_dir, uuid)
        if not os.path.lexists(target):
            continue
        parent_real = os.path.realpath(os.path.dirname(target))
        if parent_real != user_root:
            errors.append((uuid, "path outside user extensions directory"))
            continue
        try:
            if os.path.islink(target) or os.path.isfile(target):
                os.unlink(target)
            elif os.path.isdir(target):
                shutil.rmtree(target)
            removed.append(uuid)
        except Exception as exc:
            errors.append((uuid, str(exc)))

    return removed, errors


def get_secure_boot_state(*, runner: Optional[Callable[..., Any]] = None) -> str:
    """Return 'enabled', 'disabled', or 'unknown'."""
    if runner is None and not shutil.which("mokutil"):
        return "unknown"
    try:
        res = run_command(["mokutil", "--sb-state"], timeout=6, runner=runner)
        out = ((res.stdout or "") + " " + (res.stderr or "")).lower()
        if "secureboot enabled" in out:
            return "enabled"
        if "secureboot disabled" in out:
            return "disabled"
    except Exception:
        pass
    return "unknown"


def validate_hostname(hostname: str) -> str:
    clean = (hostname or "").strip()
    if not _HOSTNAME_RE.fullmatch(clean):
        raise ValueError("Hostname must contain 1-63 letters, digits, or hyphens")
    return clean


def set_device_hostname(hostname: str, *, runner: Optional[Callable[..., Any]] = None) -> tuple[bool, str]:
    clean = validate_hostname(hostname)
    res = run_command(["hostnamectl", "hostname", clean], timeout=15, runner=runner)
    if res.returncode == 0:
        return True, clean
    # Fallback via pkexec if non-privileged call was denied
    res2 = run_command(["pkexec", "hostnamectl", "hostname", clean], timeout=30, runner=runner)
    if res2.returncode == 0:
        return True, clean
    return False, (res2.stderr or res.stderr or "").strip()


def get_sshd_enabled(*, runner: Optional[Callable[..., Any]] = None) -> tuple[bool, bool]:
    """Return (service_available, is_active_or_enabled)."""
    try:
        res = run_command(["systemctl", "is-active", "sshd"], timeout=5, runner=runner)
        active = res.returncode == 0
        res_en = run_command(["systemctl", "is-enabled", "sshd"], timeout=5, runner=runner)
        available = res_en.returncode in (0, 1) and ("not-found" not in (res_en.stdout or "").lower())
        return available, active
    except Exception:
        return False, False


def set_sshd_enabled(enabled: bool, *, runner: Optional[Callable[..., Any]] = None) -> bool:
    action = "enable" if enabled else "disable"
    res = run_command(["pkexec", "systemctl", action, "--now", "sshd"], timeout=30, runner=runner)
    return res.returncode == 0


def get_datetime_status(*, runner: Optional[Callable[..., Any]] = None) -> dict[str, Any]:
    out = {"timezone": "", "ntp": True}
    try:
        res = run_command(
            ["timedatectl", "show", "-p", "Timezone", "-p", "NTP", "--value"],
            timeout=5,
            runner=runner,
        )
        if res.returncode == 0 and res.stdout:
            lines = [ln.strip() for ln in res.stdout.splitlines() if ln.strip()]
            if lines:
                out["timezone"] = lines[0]
            if len(lines) > 1:
                out["ntp"] = lines[1].lower() == "yes"
    except Exception:
        pass
    return out


def set_ntp_enabled(enabled: bool, *, runner: Optional[Callable[..., Any]] = None) -> bool:
    res = run_command(["timedatectl", "set-ntp", "true" if enabled else "false"], timeout=10, runner=runner)
    return res.returncode == 0


def parse_lsblk_disks(raw_output: Optional[str]) -> list[dict[str, Any]]:
    """Parse `lsblk -b -d -n -o NAME,TYPE,SIZE,MODEL,RM` output for real internal physical disks."""
    disks: list[dict[str, Any]] = []
    if not isinstance(raw_output, str) or not raw_output.strip():
        return disks
    for line in raw_output.splitlines():
        stripped = line.strip()
        if not stripped:
            continue
        parts = stripped.split(None, 3)
        if len(parts) < 4:
            continue
        name, dev_type, size_str, tail = parts
        if dev_type != "disk":
            continue
        if name.startswith(("loop", "zram", "ram", "sr", "fd")):
            continue
        rest_tokens = tail.rsplit(None, 1)
        if len(rest_tokens) == 1:
            model = ""
            rm_flag = rest_tokens[0]
        else:
            model = rest_tokens[0].strip()
            rm_flag = rest_tokens[1].strip()
        if rm_flag == "1":
            continue
        try:
            size_bytes = int(size_str)
        except ValueError:
            continue
        if size_bytes <= 0:
            continue
        disks.append({"name": name, "size_bytes": size_bytes, "model": model})
    return disks


def _format_disk_tag(disk: dict[str, Any]) -> str:
    """Format a concise per-disk label such as '128 GB NVMe' or '1000 GB Toshiba'."""
    size_bytes = int(disk.get("size_bytes", 0))
    name = str(disk.get("name") or "")
    model = str(disk.get("model") or "").strip()

    gb = size_bytes / (1000 ** 3)
    if gb >= 1000:
        cap = f"{gb / 1000:.2f}".rstrip("0").rstrip(".") + " TB"
    else:
        cap = f"{gb:.0f} GB"

    brand = ""
    if model:
        first_word = model.split()[0].strip("-_")
        if first_word.isalpha() and len(first_word) >= 3:
            brand = first_word.title()
    if not brand and name.startswith("nvme"):
        brand = "NVMe"
    return f"{cap} {brand}".strip()


def format_storage_summary(disks: list[dict[str, Any]], free_bytes: Optional[int]) -> str:
    """Format combined multi-disk capacity and writable free space cleanly."""
    free_suffix = ""
    if free_bytes is not None and free_bytes >= 0:
        free_gb = free_bytes / (1000 ** 3)
        if free_gb >= 1000:
            free_suffix = f"{free_gb / 1000:.2f} TB free"
        else:
            free_suffix = f"{free_gb:.0f} GB free"

    if disks:
        total_bytes = sum(int(d.get("size_bytes", 0)) for d in disks)
        total_gb = total_bytes / (1000 ** 3)
        total_str = f"{total_gb / 1000:.2f} TB" if total_gb >= 1000 else f"{total_gb:.0f} GB"
        if len(disks) > 1:
            breakdown = " + ".join(_format_disk_tag(d) for d in disks)
            base = f"{total_str} ({breakdown})"
        else:
            tag = _format_disk_tag(disks[0])
            base = tag if len(tag.split()) > 2 else total_str
        return f"{base} • {free_suffix}" if free_suffix else base

    if free_suffix:
        return free_suffix
    return "-"


def collect_hardware_specs() -> dict[str, str]:
    """Gather accurate OS, CPU, GPU, RAM + ZRAM, disk, kernel, GNOME, and hostname facts."""
    os_name = "Sadeem OS"
    for p in ("/etc/os-release", "/usr/lib/os-release"):
        if os.path.isfile(p):
            vals: dict[str, str] = {}
            try:
                with open(p, "r", encoding="utf-8") as f:
                    for line in f:
                        if "=" in line:
                            k, v = line.strip().split("=", 1)
                            vals[k] = v.strip('"')
                os_name = vals.get("PRETTY_NAME") or vals.get("NAME") or os_name
                break
            except Exception:
                pass

    cpu_model = platform.processor() or "Unknown CPU"
    cores = os.cpu_count() or 1
    try:
        with open("/proc/cpuinfo", "r", encoding="utf-8") as f:
            for line in f:
                if line.startswith("model name"):
                    cpu_model = line.split(":", 1)[1].strip()
                    break
    except Exception:
        pass
    cpu_str = f"{cpu_model} ({cores})"

    gpus: list[str] = []
    if shutil.which("lspci"):
        res_gpu = run_command(["lspci", "-mm"], timeout=6)
        if res_gpu.returncode == 0 and res_gpu.stdout:
            for line in res_gpu.stdout.splitlines():
                low = line.lower()
                if any(tok in low for tok in ("vga compatible", "3d controller", "display controller")):
                    parts = re.findall(r'"([^"]*)"', line)
                    if len(parts) >= 3:
                        gpus.append(f"{parts[1]} {parts[2]}".strip())
    gpu_str = " + ".join(gpus) if gpus else "Integrated Graphics"

    ram_gb = 0.0
    try:
        with open("/proc/meminfo", "r", encoding="utf-8") as f:
            for line in f:
                if line.startswith("MemTotal:"):
                    kb = int(line.split()[1])
                    ram_gb = kb / (1024 * 1024)
                    break
    except Exception:
        pass

    zram_gb = 0.0
    try:
        if os.path.isfile("/proc/swaps"):
            with open("/proc/swaps", "r", encoding="utf-8") as f:
                for line in f:
                    if "/dev/zram" in line:
                        parts = line.split()
                        if len(parts) >= 3:
                            zram_gb += int(parts[2]) / (1024 * 1024)
    except Exception:
        pass
    mem_str = f"{ram_gb:.1f} GiB" + (f" (+ {zram_gb:.1f} GiB ZRAM)" if zram_gb > 0 else "")

    disk_str = "-"
    try:
        # On ostree systems `/` is read-only sysroot; `/var` holds the writable host storage
        chosen = None
        for probe_path in ("/var", "/sysroot", "/"):
            if os.path.exists(probe_path):
                du = shutil.disk_usage(probe_path)
                if du.total >= 512 * 1000 * 1000:
                    chosen = du
                    break
        if chosen is None:
            chosen = shutil.disk_usage("/")

        disks: list[dict[str, Any]] = []
        if shutil.which("lsblk"):
            lb = run_command(["lsblk", "-b", "-d", "-n", "-o", "NAME,TYPE,SIZE,MODEL,RM"], timeout=5)
            if lb.returncode == 0 and lb.stdout:
                disks = parse_lsblk_disks(lb.stdout)

        if disks:
            disk_str = format_storage_summary(disks, chosen.free)
        else:
            total_gb = chosen.total / (1000 ** 3)
            free_gb = chosen.free / (1000 ** 3)
            if total_gb >= 1000:
                disk_str = f"{total_gb / 1000:.2f} TB ({free_gb:.0f} GB free)"
            else:
                disk_str = f"{total_gb:.0f} GB ({free_gb:.0f} GB free)"
    except Exception:
        pass

    gnome_ver = "GNOME"
    xml_ver = "/usr/share/gnome/gnome-version.xml"
    if os.path.isfile(xml_ver):
        try:
            root = ET.parse(xml_ver).getroot()
            plat = root.findtext("platform") or ""
            minor = root.findtext("minor") or ""
            if plat:
                gnome_ver = f"GNOME {plat}.{minor}".rstrip(".")
        except Exception:
            pass
    elif shutil.which("gnome-shell"):
        gv = run_command(["gnome-shell", "--version"], timeout=5)
        if gv.returncode == 0 and gv.stdout:
            gnome_ver = gv.stdout.strip().replace("GNOME Shell", "GNOME")

    sess = os.environ.get("XDG_SESSION_TYPE", "wayland").capitalize()
    kernel_str = f"{gnome_ver} ({sess}) • Linux {platform.release()}"

    return {
        "hostname": socket.gethostname(),
        "os": os_name,
        "cpu": cpu_str,
        "gpu": gpu_str,
        "memory": mem_str,
        "disk": disk_str,
        "kernel": kernel_str,
    }


def empty_user_trash(trash_root: Optional[str] = None) -> int:
    """Safely empty user Trash subdirectories without shell invocation."""
    base = os.path.abspath(os.path.expanduser(trash_root or "~/.local/share/Trash"))
    removed_count = 0
    for sub in ("files", "info", "expunged"):
        sub_dir = os.path.join(base, sub)
        if not os.path.isdir(sub_dir):
            continue
        real_sub = os.path.realpath(sub_dir)
        for name in os.listdir(real_sub):
            target = os.path.join(real_sub, name)
            try:
                if os.path.islink(target) or os.path.isfile(target):
                    os.unlink(target)
                elif os.path.isdir(target):
                    shutil.rmtree(target)
                removed_count += 1
            except Exception:
                pass
    return removed_count


def clear_recent_files(xbel_path: Optional[str] = None) -> None:
    """Atomically reset GNOME recently-used.xbel bookmark store."""
    target = os.path.abspath(os.path.expanduser(xbel_path or "~/.local/share/recently-used.xbel"))
    empty_xbel = (
        '<?xml version="1.0" encoding="UTF-8"?>\n'
        '<xbel version="1.0"\n'
        '      xmlns:bookmark="http://www.freedesktop.org/standards/desktop-bookmarks"\n'
        '      xmlns:mime="http://www.freedesktop.org/standards/shared-mime-info">\n'
        "</xbel>\n"
    )
    atomic_write_text(target, empty_xbel)
