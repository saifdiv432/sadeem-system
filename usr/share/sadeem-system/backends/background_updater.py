# -*- coding: utf-8 -*-
"""Headless background update check and network retry helpers (preserving systemd timer compat)."""

from __future__ import annotations

import json
import os
import re
import shutil
import socket
import subprocess
import sys
import threading
import time
from typing import Any, Callable, Optional

from backends.system_backend import parse_ostree_deployments
from i18n import t
from utils import atomic_write_text

TRANSIENT_NETWORK_ERROR_RE = re.compile(
    r"(?:"
    r"i/o timeout|"
    r"getblob|"
    r"connection reset|"
    r"connection refused|"
    r"connection timed out|"
    r"operation timed out|"
    r"timeout was reached|"
    r"temporary failure in name resolution|"
    r"could not resolve host|"
    r"name or service not known|"
    r"tls handshake timeout|"
    r"unexpected eof|"
    r"eof while reading|"
    r"no route to host|"
    r"network is unreachable|"
    r"server misbehaving|"
    r"502 bad gateway|"
    r"503 service unavailable|"
    r"504 gateway timeout"
    r")",
    re.IGNORECASE,
)

NETWORK_RETRY_BACKOFF_SECONDS = (5.0, 15.0, 30.0, 60.0, 60.0)


def _updater_config_path() -> str:
    return os.path.expanduser("~/.config/sadeem-updater.json")


def _updater_state_path() -> str:
    return os.path.expanduser("~/.local/share/sadeem-updater-state.json")


def load_updater_config() -> dict[str, Any]:
    path = _updater_config_path()
    if os.path.exists(path):
        try:
            with open(path, "r", encoding="utf-8") as f:
                data = json.load(f)
                if isinstance(data, dict):
                    return data
        except Exception:
            pass
    return {"policy": "smart"}


def save_updater_config(cfg: dict[str, Any]) -> None:
    try:
        atomic_write_text(_updater_config_path(), json.dumps(cfg, indent=2))
    except Exception:
        pass


def load_updater_state() -> dict[str, Any]:
    path = _updater_state_path()
    if os.path.exists(path):
        try:
            with open(path, "r", encoding="utf-8") as f:
                data = json.load(f)
                if isinstance(data, dict):
                    return data
        except Exception:
            pass
    return {"last_full_update": time.time(), "last_reminder_sent": 0.0}


def save_updater_state(st: dict[str, Any]) -> None:
    try:
        atomic_write_text(_updater_state_path(), json.dumps(st, indent=2))
    except Exception:
        pass


def is_transient_network_error(output: Optional[str]) -> bool:
    if not output or not isinstance(output, str):
        return False
    return bool(TRANSIENT_NETWORK_ERROR_RE.search(output))


def is_network_reachable(host: str = "ghcr.io", port: int = 443, timeout: float = 3.0) -> bool:
    try:
        with socket.create_connection((host, port), timeout=timeout):
            return True
    except OSError:
        return False


def wait_for_network_recovery(
    cancel_check: Callable[[], bool],
    probe_fn: Optional[Callable[[], bool]] = None,
    backoff_sec: float = 5.0,
    max_wait_sec: float = 300.0,
    cancel_event: Optional[threading.Event] = None,
) -> bool:
    probe = probe_fn or is_network_reachable

    def _sleep_interruptible(duration: float) -> None:
        if cancel_event is not None:
            cancel_event.wait(timeout=max(0.0, duration))
        else:
            time.sleep(max(0.0, duration))

    if cancel_check():
        return False
    if backoff_sec > 0:
        _sleep_interruptible(backoff_sec)
    if cancel_check():
        return False

    start_mono = time.monotonic()
    while not cancel_check():
        try:
            if probe():
                return True
        except Exception:
            pass
        if time.monotonic() - start_mono >= max_wait_sec:
            return False
        _sleep_interruptible(min(5.0, max(0.5, max_wait_sec - (time.monotonic() - start_mono))))
    return False


def run_command_with_network_retry(
    run_fn: Callable[[int], tuple[int, str]],
    is_cancelled_fn: Callable[[], bool],
    on_retry_wait: Optional[Callable[[int, int, float], None]] = None,
    wait_fn: Optional[Callable[[float], bool]] = None,
    backoff_schedule: tuple[float, ...] = NETWORK_RETRY_BACKOFF_SECONDS,
) -> tuple[int, str]:
    max_retries = len(backoff_schedule)
    attempt = 0
    last_rc = 1
    last_out = ""

    while attempt <= max_retries:
        if is_cancelled_fn():
            return 1, last_out
        last_rc, last_out = run_fn(attempt)
        if last_rc == 0 or is_cancelled_fn():
            return last_rc, last_out
        if not is_transient_network_error(last_out) or attempt >= max_retries:
            return last_rc, last_out
        delay = backoff_schedule[attempt]
        attempt += 1
        if on_retry_wait is not None:
            on_retry_wait(attempt, max_retries, delay)
        recovered = (wait_fn(delay) if wait_fn is not None else wait_for_network_recovery(is_cancelled_fn, backoff_sec=delay))
        if not recovered or is_cancelled_fn():
            return last_rc, last_out
    return last_rc, last_out


def send_desktop_notification(title: str, body: str, icon: str = "sadeem-store", urgency: str = "normal") -> None:
    if not shutil.which("notify-send"):
        return
    try:
        cmd = [
            "notify-send",
            "-a", t("app_title"),
            "-i", icon,
            "-u", urgency,
            f"--action=default={t('notif_open_updates')}",
            "--",
            title,
            body,
        ]
        proc = subprocess.Popen(cmd, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, text=True)

        def _wait_for_action() -> None:
            try:
                out, _ = proc.communicate(timeout=300)
                if out and out.strip() == "default":
                    target_cmd = ["sadeem-store", "--page=updates"] if shutil.which("sadeem-store") else [sys.executable, sys.argv[0], "--tab=updates"]
                    subprocess.Popen(target_cmd, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
            except Exception:
                pass

        threading.Thread(target=_wait_for_action, daemon=True).start()
    except Exception:
        pass


def get_active_deployment_image_info() -> tuple[str, str]:
    try:
        res = subprocess.run(["rpm-ostree", "status", "--json"], stdin=subprocess.DEVNULL, capture_output=True, text=True, timeout=10, check=False)
        if res.returncode == 0:
            data = json.loads(res.stdout)
            deps = data.get("deployments", [])
            ordered = [d for d in deps if d.get("booted")] + [d for d in deps if not d.get("booted") and not d.get("staged")]
            for dep in ordered:
                digest = dep.get("container-image-reference-digest", "")
                ref = dep.get("container-image-reference", "")
                if "docker://" in ref:
                    ref = ref.split("docker://", 1)[1]
                elif ref:
                    continue
                return digest, ref
    except Exception:
        pass
    return "", ""


def compute_rpm_ostree_update_size_mb(image_ref: str, local_digest: str) -> float:
    if not image_ref or not shutil.which("skopeo"):
        return 0.0
    try:
        res = subprocess.run(["skopeo", "inspect", "--raw", f"docker://{image_ref}"], stdin=subprocess.DEVNULL, capture_output=True, text=True, timeout=20, check=False)
        if res.returncode != 0:
            return 0.0
        manifest = json.loads(res.stdout)
        if "manifests" in manifest:
            amd64_digest = next(
                (m["digest"] for m in manifest["manifests"] if m.get("platform", {}).get("architecture") == "amd64" and m.get("platform", {}).get("os") == "linux"),
                "",
            )
            if not amd64_digest or amd64_digest == local_digest:
                return 0.0
            repo = image_ref.split(":")[0]
            res2 = subprocess.run(["skopeo", "inspect", "--raw", f"docker://{repo}@{amd64_digest}"], stdin=subprocess.DEVNULL, capture_output=True, text=True, timeout=20, check=False)
            if res2.returncode != 0:
                return 0.0
            manifest = json.loads(res2.stdout)
        total = 0
        for layer in manifest.get("layers", []):
            digest = layer.get("digest", "")
            hex_part = digest.split(":")[1] if ":" in digest else ""
            if hex_part and os.path.exists(f"/sysroot/ostree/repo/objects/{hex_part[:2]}/{hex_part[2:]}.file"):
                continue
            total += int(layer.get("size", 0))
        return round(total / (1024.0 * 1024.0), 1)
    except Exception:
        return 0.0


def parse_size_to_mb(size_str: str) -> float:
    m = re.match(r"([\d.,]+)\s*([kKmMgGbB]+)", str(size_str or "").strip())
    if not m:
        return 0.0
    val = float(m.group(1).replace(",", "."))
    unit = m.group(2).lower()
    if "g" in unit:
        return val * 1024.0
    if "k" in unit:
        return val / 1024.0
    if "m" in unit:
        return val
    return val / (1024.0 * 1024.0)


def compute_flatpak_update_size_mb() -> float:
    if not shutil.which("flatpak"):
        return 0.0
    try:
        res = subprocess.run(["flatpak", "remote-ls", "--updates", "--columns=application,download-size"], stdin=subprocess.DEVNULL, capture_output=True, text=True, timeout=25, check=False)
        if res.returncode != 0:
            return 0.0
        total_mb = 0.0
        for line in res.stdout.strip().splitlines():
            parts = line.split("\t")
            if len(parts) >= 2:
                total_mb += parse_size_to_mb(parts[1])
        return round(total_mb, 1)
    except Exception:
        return 0.0


def is_network_metered() -> bool:
    try:
        if shutil.which("nmcli"):
            res = subprocess.run(["nmcli", "-t", "-f", "METERED", "general"], stdin=subprocess.DEVNULL, capture_output=True, text=True, timeout=5, check=False)
            if res.returncode == 0:
                val = res.stdout.strip().lower()
                if "yes" in val or "guess-yes" in val:
                    return True
    except Exception:
        pass
    return False


def is_battery_low() -> bool:
    import glob
    try:
        for bat in glob.glob("/sys/class/power_supply/BAT*"):
            status_p = os.path.join(bat, "status")
            cap_p = os.path.join(bat, "capacity")
            if os.path.exists(status_p) and os.path.exists(cap_p):
                with open(status_p, "r", encoding="utf-8") as sf:
                    status = sf.read().strip().lower()
                with open(cap_p, "r", encoding="utf-8") as cf:
                    cap = int(cf.read().strip())
                if status == "discharging" and cap < 20:
                    return True
    except Exception:
        pass
    return False


def run_background_update_check() -> int:
    cfg = load_updater_config()
    policy = cfg.get("policy", "smart")
    if policy == "manual":
        return 0
    st = load_updater_state()
    now = time.time()
    if st.get("last_full_update", 0.0) == 0.0:
        st["last_full_update"] = now
        save_updater_state(st)

    local_digest, image_ref = get_active_deployment_image_info()
    ostree_mb = compute_rpm_ostree_update_size_mb(image_ref, local_digest) if image_ref else 0.0
    flatpak_mb = compute_flatpak_update_size_mb()
    total_mb = round(ostree_mb + flatpak_mb, 1)

    fourteen_days = 14 * 86400
    last_full = st.get("last_full_update", now)
    last_rem = st.get("last_reminder_sent", 0.0)
    if (now - last_full >= fourteen_days) and (now - last_rem >= fourteen_days) and total_mb > 0:
        send_desktop_notification(t("notif_reminder_title"), t("notif_reminder_body", size=f"{total_mb:.1f}"), urgency="normal")
        st["last_reminder_sent"] = now
        save_updater_state(st)
        return 0

    if total_mb <= 0:
        return 0

    if policy == "smart" and total_mb <= 50.0 and not is_network_metered() and not is_battery_low():
        all_ok = True
        if ostree_mb > 0:
            r1 = subprocess.run(["rpm-ostree", "upgrade"], stdin=subprocess.DEVNULL, capture_output=True, timeout=600, check=False)
            if r1.returncode != 0:
                all_ok = False
        if flatpak_mb > 0:
            r2 = subprocess.run(["flatpak", "update", "-y", "--noninteractive"], stdin=subprocess.DEVNULL, capture_output=True, timeout=600, check=False)
            if r2.returncode != 0:
                all_ok = False
        if all_ok:
            send_desktop_notification(t("notif_staged_title"), t("notif_staged_body", size=f"{total_mb:.1f}"), urgency="low")
    else:
        send_desktop_notification(
            t("notif_important_title" if policy == "smart" else "notif_available_title"),
            t("notif_important_body", size=f"{total_mb:.1f}"),
            urgency="normal",
        )
    return 0
