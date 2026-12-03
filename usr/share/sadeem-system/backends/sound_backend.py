# -*- coding: utf-8 -*-
"""PulseAudio / PipeWire sound backend via `pactl` (always run under LC_ALL=C)."""

from __future__ import annotations

import os
import re
import shutil
from typing import Any, Callable, Optional

from utils import launch_detached, run_command

APP_ID_RE = re.compile(r"^\d+$")


def has_pactl() -> bool:
    return shutil.which("pactl") is not None


def _clamp_pct(val: int, max_pct: int = 150) -> int:
    return max(0, min(max_pct, int(val)))


def parse_pactl_devices(raw_stdout: str) -> list[dict[str, Any]]:
    """Parse `pactl list sinks` or `pactl list sources` output (under LC_ALL=C)."""
    devices: list[dict[str, Any]] = []
    cur: Optional[dict[str, Any]] = None

    for line in (raw_stdout or "").splitlines():
        s = line.strip()
        if line.startswith("Sink #") or line.startswith("Source #"):
            if cur is not None:
                devices.append(cur)
            cur = {
                "index": s.split("#", 1)[1].strip(),
                "name": "",
                "description": "",
                "mute": False,
                "volume_left": 50,
                "volume_right": 50,
                "volume": 50,
                "balance": 0.0,
                "is_monitor": False,
                "card_name": "",
            }
            continue
        if cur is None:
            continue

        if s.startswith("Name:"):
            cur["name"] = s.split(":", 1)[1].strip()
            if cur["name"].endswith(".monitor"):
                cur["is_monitor"] = True
        elif s.startswith("Description:"):
            cur["description"] = s.split(":", 1)[1].strip()
        elif s.startswith("device.name = "):
            cur["card_name"] = s.split("=", 1)[1].strip().strip('"')
        elif s.startswith("Mute:"):
            cur["mute"] = s.split(":", 1)[1].strip().lower() == "yes"
        elif s.startswith("Volume:"):
            pcts = [int(p) for p in re.findall(r"(\d+)%", s)]
            if len(pcts) >= 2:
                cur["volume_left"], cur["volume_right"] = pcts[0], pcts[1]
                cur["volume"] = max(pcts[0], pcts[1])
                if cur["volume"] > 0:
                    cur["balance"] = max(-1.0, min(1.0, (pcts[1] - pcts[0]) / float(cur["volume"])))
            elif len(pcts) == 1:
                cur["volume_left"] = cur["volume_right"] = cur["volume"] = pcts[0]
        elif s.startswith("Monitor of Sink:"):
            val = s.split(":", 1)[1].strip().lower()
            if val not in ("n/a", "none", ""):
                cur["is_monitor"] = True

    if cur is not None:
        devices.append(cur)
    return [d for d in devices if d.get("name")]


def parse_pactl_sink_inputs(raw_stdout: str) -> list[dict[str, Any]]:
    """Parse `pactl list sink-inputs` output into active audio streams."""
    streams: list[dict[str, Any]] = []
    cur: Optional[dict[str, Any]] = None

    for line in (raw_stdout or "").splitlines():
        s = line.strip()
        if line.startswith("Sink Input #"):
            if cur is not None:
                streams.append(cur)
            cur = {
                "index": s.split("#", 1)[1].strip(),
                "name": "",
                "mute": False,
                "volume": 100,
            }
            continue
        if cur is None:
            continue
        if s.startswith("Mute:"):
            cur["mute"] = s.split(":", 1)[1].strip().lower() == "yes"
        elif s.startswith("Volume:"):
            pcts = [int(p) for p in re.findall(r"(\d+)%", s)]
            if pcts:
                cur["volume"] = max(pcts[:2])
        elif s.startswith("application.name = "):
            cur["name"] = s.split("=", 1)[1].strip().strip('"')
        elif s.startswith("media.name = ") and not cur["name"]:
            cur["name"] = s.split("=", 1)[1].strip().strip('"')

    if cur is not None:
        streams.append(cur)
    return [st for st in streams if st.get("index")]


def get_default_sink_and_source(*, runner: Optional[Callable[..., Any]] = None) -> tuple[str, str]:
    res = run_command(["pactl", "info"], timeout=6, runner=runner, env_c=True)
    sink = ""
    source = ""
    if res.returncode == 0:
        for line in (res.stdout or "").splitlines():
            if line.startswith("Default Sink:"):
                sink = line.split(":", 1)[1].strip()
            elif line.startswith("Default Source:"):
                source = line.split(":", 1)[1].strip()
    return sink, source


def list_sinks(*, runner: Optional[Callable[..., Any]] = None) -> list[dict[str, Any]]:
    res = run_command(["pactl", "list", "sinks"], timeout=8, runner=runner, env_c=True)
    return parse_pactl_devices(res.stdout or "") if res.returncode == 0 else []


def list_sources(*, runner: Optional[Callable[..., Any]] = None) -> list[dict[str, Any]]:
    res = run_command(["pactl", "list", "sources"], timeout=8, runner=runner, env_c=True)
    if res.returncode != 0:
        return []
    return [d for d in parse_pactl_devices(res.stdout or "") if not d["is_monitor"]]


def list_app_streams(*, runner: Optional[Callable[..., Any]] = None) -> list[dict[str, Any]]:
    res = run_command(["pactl", "list", "sink-inputs"], timeout=8, runner=runner, env_c=True)
    return parse_pactl_sink_inputs(res.stdout or "") if res.returncode == 0 else []


def set_default_sink(name: str, *, runner: Optional[Callable[..., Any]] = None) -> bool:
    return run_command(["pactl", "set-default-sink", name], timeout=6, runner=runner, env_c=True).returncode == 0


def set_default_source(name: str, *, runner: Optional[Callable[..., Any]] = None) -> bool:
    return run_command(["pactl", "set-default-source", name], timeout=6, runner=runner, env_c=True).returncode == 0


def set_sink_volume_and_balance(
    sink_name: str,
    volume_pct: int,
    balance: float = 0.0,
    *,
    max_pct: int = 150,
    runner: Optional[Callable[..., Any]] = None,
) -> bool:
    vol = _clamp_pct(volume_pct, max_pct=max_pct)
    bal = max(-1.0, min(1.0, float(balance)))
    left = _clamp_pct(round(vol * (1.0 if bal <= 0 else (1.0 - bal))), max_pct=max_pct)
    right = _clamp_pct(round(vol * (1.0 if bal >= 0 else (1.0 + bal))), max_pct=max_pct)
    return run_command(
        ["pactl", "set-sink-volume", sink_name, f"{left}%", f"{right}%"],
        timeout=6,
        runner=runner,
        env_c=True,
    ).returncode == 0


def set_sink_mute(sink_name: str, muted: bool, *, runner: Optional[Callable[..., Any]] = None) -> bool:
    return run_command(
        ["pactl", "set-sink-mute", sink_name, "1" if muted else "0"],
        timeout=6,
        runner=runner,
        env_c=True,
    ).returncode == 0


def set_source_volume(source_name: str, volume_pct: int, *, runner: Optional[Callable[..., Any]] = None) -> bool:
    vol = _clamp_pct(volume_pct, max_pct=150)
    return run_command(
        ["pactl", "set-source-volume", source_name, f"{vol}%"],
        timeout=6,
        runner=runner,
        env_c=True,
    ).returncode == 0


def set_source_mute(source_name: str, muted: bool, *, runner: Optional[Callable[..., Any]] = None) -> bool:
    return run_command(
        ["pactl", "set-source-mute", source_name, "1" if muted else "0"],
        timeout=6,
        runner=runner,
        env_c=True,
    ).returncode == 0


def set_app_stream_volume(stream_idx: str, volume_pct: int, *, runner: Optional[Callable[..., Any]] = None) -> bool:
    if not APP_ID_RE.fullmatch(str(stream_idx)):
        return False
    vol = _clamp_pct(volume_pct, max_pct=150)
    return run_command(
        ["pactl", "set-sink-input-volume", str(stream_idx), f"{vol}%"],
        timeout=6,
        runner=runner,
        env_c=True,
    ).returncode == 0


_PROFILE_LINE_RE = re.compile(
    r"^([A-Za-z0-9_.:+-]+):\s+(.+?)\s+\(sinks:\s*\d+,\s*sources:\s*\d+.*?available:\s*(yes|no)\)\s*$"
)


def parse_pactl_cards(raw_stdout: str) -> dict[str, dict[str, Any]]:
    """Parse `pactl list cards` (LC_ALL=C) keyed by card Name (matching sink `device.name`)."""
    cards: dict[str, dict[str, Any]] = {}
    cur: Optional[dict[str, Any]] = None
    in_profiles = False

    for line in (raw_stdout or "").splitlines():
        s = line.strip()
        if line.startswith("Card #"):
            if cur is not None and cur.get("name"):
                cards[cur["name"]] = cur
            cur = {
                "index": s.split("#", 1)[1].strip(),
                "name": "",
                "active_profile": "",
                "profiles": [],
            }
            in_profiles = False
            continue
        if cur is None:
            continue
        if s.startswith("Name:") and not cur["name"]:
            cur["name"] = s.split(":", 1)[1].strip()
        elif s.startswith("Profiles:"):
            in_profiles = True
        elif s.startswith("Active Profile:"):
            in_profiles = False
            cur["active_profile"] = s.split(":", 1)[1].strip()
        elif s.startswith("Ports:") or s.startswith("Properties:"):
            in_profiles = False
        elif in_profiles:
            m = _PROFILE_LINE_RE.match(s)
            if m:
                pkey, plabel, pavail = m.group(1), m.group(2).strip(), m.group(3)
                cur["profiles"].append({
                    "name": pkey,
                    "label": plabel,
                    "available": pavail == "yes",
                })

    if cur is not None and cur.get("name"):
        cards[cur["name"]] = cur
    return cards


def list_cards(*, runner: Optional[Callable[..., Any]] = None) -> dict[str, dict[str, Any]]:
    res = run_command(["pactl", "list", "cards"], timeout=8, runner=runner, env_c=True)
    return parse_pactl_cards(res.stdout or "") if res.returncode == 0 else {}


def set_card_profile(card_name: str, profile_name: str, *, runner: Optional[Callable[..., Any]] = None) -> bool:
    if not card_name or not profile_name:
        return False
    return run_command(
        ["pactl", "set-card-profile", card_name, profile_name],
        timeout=8,
        runner=runner,
        env_c=True,
    ).returncode == 0


def play_speaker_test_channel(channel: str = "left") -> bool:
    """Play left/right stereo speaker test clip using system sound assets."""
    stereo_dir = "/usr/share/sounds/freedesktop/stereo"
    if channel == "right":
        candidates = ("audio-channel-front-right.oga", "audio-channel-side-right.oga", "bell.oga")
        test_id = "audio-channel-front-right"
    else:
        candidates = ("audio-channel-front-left.oga", "audio-channel-side-left.oga", "bell.oga")
        test_id = "audio-channel-front-left"

    for fname in candidates:
        fpath = os.path.join(stereo_dir, fname)
        if os.path.isfile(fpath):
            for player in ("pw-play", "paplay"):
                if shutil.which(player):
                    if launch_detached([player, fpath]):
                        return True
    if shutil.which("canberra-gtk-play"):
        return launch_detached(["canberra-gtk-play", "-i", test_id])
    return False
