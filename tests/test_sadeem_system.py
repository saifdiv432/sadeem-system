#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Comprehensive test suite for modular Sadeem Settings (sadeem-system)."""

from __future__ import annotations

import json
import os
import py_compile
import shutil
import subprocess
import sys
import tempfile
import threading
import time
import unittest
from types import SimpleNamespace
from unittest import mock

import gi

gi.require_version("Gio", "2.0")
gi.require_version("GLib", "2.0")
gi.require_version("Gtk", "4.0")
gi.require_version("Adw", "1")
from gi.repository import Adw, Gdk, Gio, Gtk

REPO_ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
SHARE_DIR = os.path.join(REPO_ROOT, "usr", "share", "sadeem-system")
BIN_PATH = os.path.join(REPO_ROOT, "usr", "bin", "sadeem-system")
BAR_FIXTURE_SCHEMA = os.path.join(REPO_ROOT, "tests", "fixtures", "org.sadeem.bar.gschema.xml")
MENU_FIXTURE_SCHEMA = os.path.join(REPO_ROOT, "tests", "fixtures", "org.sadeem.menu.gschema.xml")

if SHARE_DIR not in sys.path:
    sys.path.insert(0, SHARE_DIR)

from backends.apps_backend import (  # noqa: E402
    list_installed_desktop_apps,
    parse_flatpak_effective_permissions,
    set_flatpak_permission,
    validate_flatpak_app_id,
)
from backends.autostart_backend import (  # noqa: E402
    add_autostart_app,
    is_system_autostart_agent,
    list_autostart_entries,
    remove_user_autostart,
    set_autostart_enabled,
)
from backends.bluetooth_backend import (  # noqa: E402
    classify_bluetooth_device_type,
    parse_bluetoothctl_devices,
    parse_bluetoothctl_info,
    validate_mac_address,
)
from backends.display_backend import parse_display_state  # noqa: E402
from backends.input_backend import parse_lpstat_printers  # noqa: E402
from backends.network_backend import (  # noqa: E402
    DNS_PRESETS,
    DNS_V6_PRESETS,
    apply_dns_preset,
    apply_wifi_connection_settings,
    connect_hidden_wifi,
    get_active_dns_preset,
    get_wifi_connection_details,
    parse_nmcli_ethernet_devices,
    parse_nmcli_kv_lines,
    parse_nmcli_saved_connections,
    parse_nmcli_wifi_list,
    set_connection_metered,
)
from backends.power_backend import parse_upower_devices, read_battery_health  # noqa: E402
from backends.qr_code import encode_qr_matrix, format_wifi_qr_payload  # noqa: E402
from backends.sound_backend import (  # noqa: E402
    parse_pactl_cards,
    parse_pactl_devices,
    parse_pactl_sink_inputs,
    set_card_profile,
    set_sink_volume_and_balance,
)
from backends.locale_backend import list_available_locales, list_timezones  # noqa: E402
from backends.system_backend import (  # noqa: E402
    clear_recent_files,
    collect_hardware_specs,
    empty_user_trash,
    find_shadowed_extensions,
    parse_ostree_deployments,
    pin_ostree_deployment,
    remove_shadowed_extensions,
    set_sshd_enabled,
    validate_hostname,
)
from backends.users_backend import (  # noqa: E402
    delete_local_user,
    list_local_users,
    set_rdp_enabled,
    set_user_password_stdin,
    validate_username,
)
from illustrations import _RENDERERS, render_illustration_svg  # noqa: E402
from backends.theme_backend import (  # noqa: E402
    GNOME_ACCENT_MAP,
    PRESET_HEXES,
    WALLPAPER_DIRS,
    compute_color_palette,
    list_system_wallpapers,
)
from i18n import TRANSLATIONS, set_lang, t  # noqa: E402
from pages.desktop_page import format_button_layout, parse_button_layout  # noqa: E402
from utils import (  # noqa: E402
    ALL_SIDEBAR_TABS,
    SADEEM_MENU_BOUND_KEYS,
    atomic_write_text,
    open_sadeem_bar_settings,
    open_sadeem_menu_settings,
    parse_cli_details,
    parse_sadeem_system_cli_args,
)


def _has_display() -> bool:
    return bool(Gtk.init_check() and Gdk.Display.get_default() is not None)


class TestModularArchitectureAndPackaging(unittest.TestCase):
    def test_modular_files_and_thin_launcher(self):
        expected_rel = (
            "usr/bin/sadeem-system",
            "usr/share/sadeem-system/__init__.py",
            "usr/share/sadeem-system/app.py",
            "usr/share/sadeem-system/i18n.py",
            "usr/share/sadeem-system/locale_packs.py",
            "usr/share/sadeem-system/locale_packs_asia.py",
            "usr/share/sadeem-system/locale_packs_central.py",
            "usr/share/sadeem-system/illustrations.py",
            "usr/share/sadeem-system/utils.py",
            "usr/share/sadeem-system/backends/__init__.py",
            "usr/share/sadeem-system/backends/theme_backend.py",
            "usr/share/sadeem-system/backends/autostart_backend.py",
            "usr/share/sadeem-system/backends/apps_backend.py",
            "usr/share/sadeem-system/backends/network_backend.py",
            "usr/share/sadeem-system/backends/qr_code.py",
            "usr/share/sadeem-system/backends/bluetooth_backend.py",
            "usr/share/sadeem-system/backends/display_backend.py",
            "usr/share/sadeem-system/backends/sound_backend.py",
            "usr/share/sadeem-system/backends/power_backend.py",
            "usr/share/sadeem-system/backends/input_backend.py",
            "usr/share/sadeem-system/backends/locale_backend.py",
            "usr/share/sadeem-system/backends/users_backend.py",
            "usr/share/sadeem-system/backends/system_backend.py",
            "usr/share/sadeem-system/pages/__init__.py",
            "usr/share/sadeem-system/pages/network_page.py",
            "usr/share/sadeem-system/pages/bluetooth_page.py",
            "usr/share/sadeem-system/pages/appearance_page.py",
            "usr/share/sadeem-system/pages/desktop_page.py",
            "usr/share/sadeem-system/pages/display_page.py",
            "usr/share/sadeem-system/pages/sound_page.py",
            "usr/share/sadeem-system/pages/power_page.py",
            "usr/share/sadeem-system/pages/devices_page.py",
            "usr/share/sadeem-system/pages/language_page.py",
            "usr/share/sadeem-system/pages/apps_page.py",
            "usr/share/sadeem-system/pages/privacy_page.py",
            "usr/share/sadeem-system/pages/system_page.py",
        )
        for rel in expected_rel:
            self.assertTrue(os.path.isfile(os.path.join(REPO_ROOT, rel)), f"Missing modular file: {rel}")

        self.assertFalse(
            os.path.exists(os.path.join(REPO_ROOT, "usr/share/sadeem-system/pages/placeholder_page.py")),
            "placeholder_page.py must be removed once all pages are real modules",
        )
        with open(os.path.join(REPO_ROOT, "usr/share/sadeem-system/pages/desktop_page.py"), "r", encoding="utf-8") as f:
            self.assertNotIn("ViewSwitcher", f.read(), "desktop_page.py must not render duplicate ViewSwitcher tabs")
        with open(os.path.join(REPO_ROOT, "usr/share/sadeem-system/pages/devices_page.py"), "r", encoding="utf-8") as f:
            dev_src = f.read()
            self.assertNotIn("KEYBINDING_SHORTCUTS", dev_src, "Keyboard shortcuts must live in language_page.py, not devices_page.py")
            self.assertNotIn("_build_keyboard_tab", dev_src)
        with open(os.path.join(REPO_ROOT, "usr/share/sadeem-system/app.py"), "r", encoding="utf-8") as f:
            app_src = f.read()
            self.assertNotIn('subtitle=t("app_subtitle")', app_src, "Sidebar header must not show app_subtitle")

        with open(BIN_PATH, "r", encoding="utf-8") as f:
            launcher_lines = f.read().splitlines()
        self.assertLess(len(launcher_lines), 45, "usr/bin/sadeem-system must be a thin launcher")

        # Legacy updates & drivers pages must be absent from sidebar UI
        self.assertNotIn("updates", ALL_SIDEBAR_TABS)
        self.assertNotIn("drivers", ALL_SIDEBAR_TABS)
        self.assertIn("language", ALL_SIDEBAR_TABS)
        self.assertEqual(len(ALL_SIDEBAR_TABS), 15)

    def test_polkit_rule_desktop_and_spec_preserved(self):
        # Migrated updater/polkit files must be absent from sadeem-system (owned by sadeem-store)
        for removed_rel in (
            "etc/polkit-1/rules.d/49-sadeem-updater.rules",
            "usr/lib/systemd/user/sadeem-updater-check.service",
            "usr/lib/systemd/user/sadeem-updater-check.timer",
            "usr/share/sadeem-system/backends/background_updater.py",
        ):
            self.assertFalse(os.path.exists(os.path.join(REPO_ROOT, removed_rel)), f"Legacy updater file still present: {removed_rel}")

        desktop_path = os.path.join(REPO_ROOT, "usr/share/applications/org.sadeem.System.desktop")
        with open(desktop_path, "r", encoding="utf-8") as f:
            desk = f.read()
        self.assertIn("Name=Sadeem Settings", desk)
        self.assertIn("Name[ar]=إعدادات سديم", desk)
        self.assertIn("Exec=/usr/bin/sadeem-system", desk)
        self.assertIn("StartupWMClass=org.sadeem.System", desk)
        val = subprocess.run(["desktop-file-validate", desktop_path], capture_output=True, text=True)
        self.assertEqual(val.returncode, 0, val.stdout + val.stderr)

        with open(os.path.join(REPO_ROOT, "sadeem-system.spec"), "r", encoding="utf-8") as f:
            spec = f.read()
        self.assertIn("Name:           sadeem-system", spec)
        self.assertIn("usr/share/sadeem-system/*", spec)
        self.assertNotIn("install -D -m 0644 etc/polkit-1/rules.d/49-sadeem-updater.rules", spec)
        self.assertNotIn("sadeem-updater-check.timer", spec)
        self.assertIn("2.0.1", spec)
        self.assertIn("%license LICENSE", spec)

    def test_py_compile_and_no_shell_injection(self):
        targets = [BIN_PATH]
        for root, _dirs, files in os.walk(SHARE_DIR):
            for fn in files:
                if fn.endswith(".py"):
                    path = os.path.join(root, fn)
                    targets.append(path)
                    with open(path, "r", encoding="utf-8") as fp:
                        src = fp.read()
                    self.assertNotIn("shell=True", src, f"Forbidden shell=True in {path}")
                    self.assertNotIn("preexec_fn", src, f"Forbidden preexec_fn in {path}")

        with tempfile.TemporaryDirectory() as tmp:
            for idx, target in enumerate(targets):
                py_compile.compile(target, cfile=os.path.join(tmp, f"mod_{idx}.pyc"), doraise=True)


class TestCLII18nAndBackends(unittest.TestCase):
    def test_cli_backwards_compatibility_and_store_redirects(self):
        for tab in ("bar", "menu", "appearance", "desktop", "system", "privacy", "apps"):
            parsed, redir, auto = parse_cli_details(["sadeem-system", f"--tab={tab}"])
            self.assertEqual(parsed, tab)
            self.assertIsNone(redir)
            self.assertFalse(auto)
            self.assertEqual(parse_sadeem_system_cli_args(["sadeem-system", "--page", tab]), (tab, False))

        self.assertEqual(parse_cli_details(["sadeem-system", "--tab=colors"]), ("appearance", None, False))
        self.assertEqual(parse_cli_details(["sadeem-system", "--tab=updates"]), ("appearance", "updates", False))
        self.assertEqual(parse_cli_details(["sadeem-system", "--tab=drivers"]), ("appearance", "drivers", False))

    def test_bilingual_i18n_parity_and_pure_arabic(self):
        ten_langs = ("en", "ar", "fr", "es", "de", "tr", "ru", "pt", "it", "zh")
        en_keys = set(TRANSLATIONS["en"].keys())
        self.assertTrue(set(ten_langs).issubset(set(TRANSLATIONS.keys())))
        for lang in ten_langs:
            self.assertEqual(set(TRANSLATIONS[lang].keys()), en_keys, f"Key parity mismatch for {lang}")
            for k, v in TRANSLATIONS[lang].items():
                if isinstance(v, list):
                    self.assertTrue(len(v) >= 5, f"Short list in {lang}.{k}")
                else:
                    self.assertTrue(isinstance(v, str) and bool(v.strip()), f"Empty {lang}.{k}")
        set_lang("ar")
        self.assertEqual(t("app_title"), "إعدادات سديم")
        for mixed in ("Scale", "Multitasking", "Appearance"):
            self.assertNotIn(mixed, str(TRANSLATIONS["ar"].values()))
        set_lang("fr")
        self.assertEqual(t("app_title"), "Paramètres Sadeem")
        set_lang("zh")
        self.assertEqual(t("app_title"), "Sadeem 设置")
        set_lang("en")
        self.assertEqual(t("app_title"), "Sadeem Settings")

    def test_theme_colors_and_accent_mapping(self):
        self.assertIn("#135d66", PRESET_HEXES)
        self.assertIn("#813d9c", PRESET_HEXES)
        self.assertEqual(GNOME_ACCENT_MAP["#135d66"], "teal")
        self.assertEqual(GNOME_ACCENT_MAP["#813d9c"], "purple")
        pal = compute_color_palette("#7a1c33")
        self.assertEqual(pal["hex"], "#7a1c33")
        self.assertEqual(pal["accent_fg"], "#ffffff")

    def test_autostart_crud_and_safety(self):
        with tempfile.TemporaryDirectory() as tmp:
            sys_dir = os.path.join(tmp, "sys_auto")
            user_dir = os.path.join(tmp, "user_auto")
            os.makedirs(sys_dir)
            os.makedirs(user_dir)

            sys_file = os.path.join(sys_dir, "demo-sys.desktop")
            atomic_write_text(
                sys_file,
                "[Desktop Entry]\nType=Application\nName=System Tool\nExec=/usr/bin/true\n",
            )

            entries = list_autostart_entries(user_dir=user_dir, system_dir=sys_dir)
            self.assertEqual(len(entries), 1)
            self.assertTrue(entries[0]["enabled"])
            self.assertEqual(entries[0]["source"], "system")

            set_autostart_enabled("demo-sys.desktop", False, user_dir=user_dir, system_dir=sys_dir)
            entries2 = list_autostart_entries(user_dir=user_dir, system_dir=sys_dir)
            self.assertFalse(entries2[0]["enabled"])

            added = add_autostart_app("My App", "/usr/bin/echo hi", user_dir=user_dir)
            entries3 = list_autostart_entries(user_dir=user_dir, system_dir=sys_dir)
            self.assertEqual(len(entries3), 2)
            self.assertTrue(remove_user_autostart(added["filename"], user_dir=user_dir))
            with self.assertRaises(ValueError):
                set_autostart_enabled("../evil.desktop", True, user_dir=user_dir, system_dir=sys_dir)

            # Verify system daemon filtering excludes internal OS agents while keeping real user apps
            atomic_write_text(
                os.path.join(sys_dir, "at-spi-dbus-bus.desktop"),
                "[Desktop Entry]\nType=Application\nName=AT-SPI\nExec=/usr/libexec/at-spi-bus-launcher\nX-GNOME-Autostart-Phase=Initialization\nNoDisplay=true\n",
            )
            atomic_write_text(
                os.path.join(sys_dir, "geoclue-demo-agent.desktop"),
                "[Desktop Entry]\nType=Application\nName=GeoClue\nExec=/usr/libexec/geoclue-2.0/demos/agent\n",
            )
            filtered = list_autostart_entries(user_dir=user_dir, system_dir=sys_dir)
            self.assertEqual([e["filename"] for e in filtered], ["demo-sys.desktop"])
            self.assertTrue(is_system_autostart_agent("xdg-user-dirs.desktop", {"exec": "/usr/bin/xdg-user-dirs-update"}))
            self.assertFalse(is_system_autostart_agent("at-spi-dbus-bus.desktop", {"nodisplay": True}, is_user_dir=True))

    def test_flatpak_permissions_parser_and_override_cmd(self):
        sample = (
            "[Context]\n"
            "shared=network;ipc;\n"
            "sockets=wayland;\n"
            "devices=dri;\n"
            "filesystems=home;xdg-download;\n"
        )
        perms = parse_flatpak_effective_permissions(sample)
        self.assertTrue(perms["network"])
        self.assertTrue(perms["home"])
        self.assertTrue(perms["gpu"])

        recorded = []

        def _fake_runner(cmd, **_kw):
            recorded.append(list(cmd))
            return SimpleNamespace(returncode=0, stdout="", stderr="")

        ok = set_flatpak_permission("org.mozilla.firefox", "network", False, runner=_fake_runner)
        self.assertTrue(ok)
        self.assertEqual(recorded[-1], ["flatpak", "override", "--user", "--unshare=network", "org.mozilla.firefox"])
        with self.assertRaises(ValueError):
            validate_flatpak_app_id("--evil;id")

    def test_ostree_recovery_pin_shadowed_ext_and_privacy_cleaners(self):
        payload = json.dumps({
            "deployments": [
                {"booted": True, "staged": False, "pinned": True, "version": "45.20261203.0", "timestamp": 1764720000},
                {"booted": False, "staged": True, "pinned": False, "version": "45.20261204.0", "timestamp": 1764806400},
                {"booted": False, "staged": False, "pinned": False, "version": "45.20261201.0", "timestamp": 1764547200},
            ]
        })
        parsed = parse_ostree_deployments(payload)
        self.assertTrue(parsed["booted"]["pinned"])
        self.assertEqual(parsed["booted"]["index"], 0)
        self.assertEqual(parsed["staged"]["version"], "45.20261204.0")
        self.assertEqual(parsed["rollback"]["version"], "45.20261201.0")

        calls = []
        pin_ostree_deployment(0, unpin=False, runner=lambda c, **_kw: calls.append(c) or SimpleNamespace(returncode=0, stdout="", stderr=""))
        pin_ostree_deployment(0, unpin=True, runner=lambda c, **_kw: calls.append(c) or SimpleNamespace(returncode=0, stdout="", stderr=""))
        self.assertEqual(calls[0], ["pkexec", "ostree", "admin", "pin", "0"])
        self.assertEqual(calls[1], ["pkexec", "ostree", "admin", "pin", "-u", "0"])

        with tempfile.TemporaryDirectory() as tmp:
            # Shadowed extensions
            u_ext, s_ext = os.path.join(tmp, "uext"), os.path.join(tmp, "sext")
            os.makedirs(os.path.join(u_ext, "sadeem-bar@sadeem.os"))
            os.makedirs(os.path.join(u_ext, "user-only@test"))
            os.makedirs(os.path.join(s_ext, "sadeem-bar@sadeem.os"))
            self.assertEqual(find_shadowed_extensions(u_ext, s_ext), ["sadeem-bar@sadeem.os"])
            rem, errs = remove_shadowed_extensions(["sadeem-bar@sadeem.os", "../bad"], u_ext, s_ext)
            self.assertEqual(rem, ["sadeem-bar@sadeem.os"])
            self.assertEqual(len(errs), 1)
            self.assertTrue(os.path.isdir(os.path.join(u_ext, "user-only@test")))

            # Trash & recent files cleanup
            trash = os.path.join(tmp, "Trash")
            os.makedirs(os.path.join(trash, "files"))
            atomic_write_text(os.path.join(trash, "files", "old.txt"), "junk")
            self.assertEqual(empty_user_trash(trash), 1)
            xbel = os.path.join(tmp, "recently-used.xbel")
            clear_recent_files(xbel)
            self.assertTrue(os.path.isfile(xbel))

        self.assertEqual(validate_hostname("sadeem-laptop"), "sadeem-laptop")
        with self.assertRaises(ValueError):
            validate_hostname("bad host!")

    def test_windows_button_layout_helpers(self):
        self.assertEqual(
            parse_button_layout("appmenu:minimize,maximize,close"),
            {"side": "right", "minimize": True, "maximize": True},
        )
        self.assertEqual(
            parse_button_layout("close,maximize,minimize:"),
            {"side": "left", "minimize": True, "maximize": True},
        )
        self.assertEqual(format_button_layout(True, True, "right"), ":minimize,maximize,close")
        self.assertEqual(format_button_layout(True, False, "left"), "close,minimize:")

    def test_check_background_redirects_to_sadeem_store_or_exits_quietly(self):
        from app import redirect_check_background

        with mock.patch("app.os.path.isfile", return_value=True), \
             mock.patch("app.subprocess.run") as srun:
            srun.return_value = subprocess.CompletedProcess([], 0)
            self.assertEqual(redirect_check_background(["sadeem-system", "--check-background"]), 0)
            srun.assert_called_once()
            self.assertEqual(srun.call_args[0][0], ["/usr/bin/sadeem-store", "--check-background"])

        with mock.patch("app.os.path.isfile", return_value=False), \
             mock.patch("app.shutil.which", return_value=None):
            self.assertEqual(redirect_check_background(["sadeem-system", "--check-background"]), 0)

    def test_phase2_connectivity_and_hardware_backends(self):
        # Network backend parsers + DNS preset command
        wifi_out = "*:Home\\:WiFi:82:WPA2:yes\n :Cafe:45::no\n :--:10:WPA2:no\n"
        nets = parse_nmcli_wifi_list(wifi_out)
        self.assertEqual(len(nets), 2)
        self.assertEqual(nets[0]["ssid"], "Home:WiFi")
        self.assertTrue(nets[0]["in_use"])
        self.assertEqual(nets[1]["security"], "")

        saved = parse_nmcli_saved_connections("Home:uuid-1:802-11-wireless:yes:yes\nEth:uuid-2:802-3-ethernet:yes:no\n")
        self.assertEqual([s["uuid"] for s in saved], ["uuid-1"])
        eths = parse_nmcli_ethernet_devices("enp3s0:ethernet:connected:Wired 1\nwlan0:wifi:connected:Home\n")
        self.assertEqual(eths, [{"device": "enp3s0", "state": "connected", "connection": "Wired 1"}])

        recorded_cmds = []

        def _nm_runner(cmd, **_kw):
            recorded_cmds.append(list(cmd))
            if cmd[:4] == ["nmcli", "-t", "-f", "UUID,TYPE"]:
                return SimpleNamespace(returncode=0, stdout="uuid-1:802-11-wireless\n", stderr="")
            return SimpleNamespace(returncode=0, stdout="", stderr="")

        self.assertTrue(apply_dns_preset("cloudflare", runner=_nm_runner))
        self.assertIn(["nmcli", "connection", "modify", "uuid-1", "ipv4.dns", DNS_PRESETS["cloudflare"], "ipv4.ignore-auto-dns", "yes"], recorded_cmds)

        # Bluetooth backend
        self.assertEqual(validate_mac_address("aa:bb:cc:dd:ee:ff"), "AA:BB:CC:DD:EE:FF")
        with self.assertRaises(ValueError):
            validate_mac_address("not-a-mac")
        devs = parse_bluetoothctl_devices("Device 11:22:33:44:55:66 Sony WH-1000XM5\n")
        self.assertEqual(devs[0]["mac"], "11:22:33:44:55:66")
        info = parse_bluetoothctl_info("Paired: yes\nTrusted: yes\nConnected: yes\nIcon: audio-headphones\n")
        self.assertTrue(info["connected"])
        self.assertTrue(info["paired"])
        self.assertEqual(info["icon"], "audio-headphones-symbolic")

        # Display backend
        st = parse_display_state((
            42,
            [(("eDP-1", "AUO", "0x1234", "0"), [("1920x1080@60.000", 1920, 1080, 60.0, 1.0, (1.0, 1.25), {"is-current": True})], {"display-name": "Built-in Display"})],
            [(0, 0, 1.25, 0, True, [("eDP-1", "AUO", "0x1234", "0")], {})],
        ))
        self.assertEqual(st["serial"], 42)
        self.assertEqual(st["monitors"][0]["scale"], 1.25)

        # Sound backend
        pactl_out = (
            "Sink #0\n\tName: alsa_out\n\tDescription: Speakers\n\tMute: no\n"
            "\tVolume: front-left: 65536 / 100% / 0.00 dB,   front-right: 32768 /  50% / -18.06 dB\n"
        )
        sinks = parse_pactl_devices(pactl_out)
        self.assertEqual(sinks[0]["name"], "alsa_out")
        self.assertEqual(sinks[0]["volume"], 100)
        self.assertLess(sinks[0]["balance"], 0.0)
        sink_inputs = parse_pactl_sink_inputs(
            "Sink Input #14\n\tVolume: front-left: 49152 / 75% / -7.5 dB\n\tapplication.name = \"Firefox\"\n\tapplication.icon_name = \"firefox\"\n"
        )
        self.assertEqual(sink_inputs[0]["name"], "Firefox")
        self.assertEqual(sink_inputs[0]["volume"], 75)
        self.assertTrue(set_sink_volume_and_balance("alsa_out", 80, 0.0, runner=lambda c, **_k: SimpleNamespace(returncode=0)))

        # Power & Input backends
        with tempfile.TemporaryDirectory() as tmp:
            bat = os.path.join(tmp, "BAT1")
            os.makedirs(bat)
            atomic_write_text(os.path.join(bat, "type"), "Battery\n")
            atomic_write_text(os.path.join(bat, "capacity"), "84\n")
            atomic_write_text(os.path.join(bat, "status"), "Discharging\n")
            atomic_write_text(os.path.join(bat, "cycle_count"), "120\n")
            atomic_write_text(os.path.join(bat, "charge_full"), "4500000\n")
            atomic_write_text(os.path.join(bat, "charge_full_design"), "5000000\n")
            atomic_write_text(os.path.join(bat, "charge_control_end_threshold"), "80\n")
            binfo = read_battery_health(tmp)
            self.assertIsNotNone(binfo)
            self.assertEqual(binfo["capacity"], 84)
            self.assertEqual(binfo["health_pct"], 90.0)
            self.assertEqual(binfo["cycles"], 120)
            self.assertTrue(binfo["supports_threshold"])
            self.assertEqual(binfo["threshold_val"], 80)

        aux = parse_upower_devices(
            "Device: /org/freedesktop/UPower/devices/mouse_hid\n"
            "  mouse\n  model: MX Master 3S\n  percentage: 65%\n  state: discharging\n"
        )
        self.assertEqual(aux[0]["name"], "MX Master 3S")
        self.assertEqual(aux[0]["percentage"], "65%")

        printers = parse_lpstat_printers("printer HP_LaserJet is idle. enabled since...\n", "system default destination: HP_LaserJet\n")
        self.assertEqual(printers, [{"name": "HP_LaserJet", "is_default": True, "status": "is idle. enabled since"}])

    def test_phase3_wifi_qr_network_details_disk_apps_and_svg(self):
        # Wi-Fi QR Code payload & matrix geometry
        self.assertEqual(
            format_wifi_qr_payload("Home:WiFi", "Pass;123", "WPA2"),
            "WIFI:T:WPA;S:Home\\:WiFi;P:Pass\\;123;;",
        )
        self.assertEqual(format_wifi_qr_payload("CafeGuest", "", ""), "WIFI:T:nopass;S:CafeGuest;;")
        mat = encode_qr_matrix("WIFI:T:WPA;S:SadeemNet;P:Secret123;;")
        n = len(mat)
        self.assertGreaterEqual(n, 21)
        self.assertEqual((n - 17) % 4, 0)
        self.assertEqual(len(mat[0]), n)
        # Check 3 finder pattern centers & dark module
        self.assertTrue(mat[3][3])
        self.assertTrue(mat[3][n - 4])
        self.assertTrue(mat[n - 4][3])
        self.assertTrue(mat[n - 8][8])

        # Network connection details & metered toggle
        def _det_runner(cmd, **_kw):
            if "connection" in cmd and "modify" in cmd:
                return SimpleNamespace(returncode=0, stdout="", stderr="")
            if "-g" in cmd and "802-11-wireless-security.psk" in cmd:
                return SimpleNamespace(returncode=0, stdout="MyWifiPass\n", stderr="")
            if "connection" in cmd and "show" in cmd and "-f" in cmd:
                return SimpleNamespace(
                    returncode=0,
                    stdout="connection.interface-name:wlp4s0\nconnection.autoconnect:yes\nconnection.metered:yes\n802-11-wireless-security.key-mgmt:wpa-psk\n",
                    stderr="",
                )
            if "device" in cmd and "show" in cmd:
                return SimpleNamespace(
                    returncode=0,
                    stdout="GENERAL.CONNECTION:HomeWiFi\nGENERAL.HWADDR:D2:61:53:67:2C:DE\nIP4.ADDRESS[1]:192.168.1.50/24\nIP4.GATEWAY:192.168.1.1\nIP4.DNS[1]:1.1.1.1\nIP6.ADDRESS[1]:fe80::1/64\n",
                    stderr="",
                )
            return SimpleNamespace(returncode=0, stdout="", stderr="")

        det = get_wifi_connection_details("HomeWiFi", uuid="uuid-1", signal=88, freq="5220 MHz", runner=_det_runner)
        self.assertEqual(det["ipv4"], "192.168.1.50/24")
        self.assertEqual(det["mac"], "D2:61:53:67:2C:DE")
        self.assertEqual(det["dns"], "1.1.1.1")
        self.assertEqual(det["password"], "MyWifiPass")
        self.assertTrue(det["metered"])
        self.assertTrue(set_connection_metered("uuid-1", True, runner=_det_runner))

        # Disk size must not read 0 GB on ostree `/var`
        specs = collect_hardware_specs()
        self.assertNotIn("0 GB (", specs["disk"])

        # Installed apps list returns structured desktop entries
        inst = list_installed_desktop_apps()
        self.assertIsInstance(inst, list)
        if inst:
            self.assertIn("id", inst[0])
            self.assertIn("name", inst[0])

        # All 21 SVG vector illustrations render cleanly with phase animation
        self.assertEqual(len(_RENDERERS), 21)
        for key in _RENDERERS:
            svg_idle = render_illustration_svg(key, phase=0.0, dark=True, accent="#7a1c33")
            svg_hover = render_illustration_svg(key, phase=0.5, dark=False, accent="#135d66")
            self.assertIn("<svg", svg_idle)
            self.assertIn("</svg>", svg_hover)

    def test_deep_polish_wifi5_bluetooth_audio_profiles_upower_and_rtl_hotcorner(self):
        # 1. Hidden Wi-Fi & 5-tab settings modification
        recorded = []

        def _net_runner(cmd, **_kw):
            recorded.append(list(cmd))
            return SimpleNamespace(returncode=0, stdout="", stderr="")

        ok_h, _ = connect_hidden_wifi("SecretOffice", "wpa", "Pass1234", runner=_net_runner)
        self.assertTrue(ok_h)
        self.assertIn(["nmcli", "device", "wifi", "connect", "SecretOffice", "hidden", "yes", "password", "Pass1234"], recorded)

        ok_m, _ = apply_wifi_connection_settings(
            "uuid-1",
            {
                "autoconnect": True,
                "shared_users": True,
                "metered": True,
                "ssid": "Studio5G",
                "bssid": "AA:BB:CC:DD:EE:FF",
                "cloned_mac": "random",
                "mtu": 1480,
                "ipv4_method": "manual",
                "ipv4_addr_cfg": "192.168.10.25",
                "ipv4_prefix_cfg": "24",
                "ipv4_gateway_cfg": "192.168.10.1",
                "ipv4_dns_auto": False,
                "ipv4_dns_cfg": "1.1.1.1",
                "ipv4_dns_search": "corp.local",
                "ipv6_method": "disabled",
                "key_mgmt": "sae",
                "password": "StrongPassword",
            },
            runner=_net_runner,
        )
        self.assertTrue(ok_m)
        mod_cmd = recorded[-1]
        self.assertIn("ipv4.addresses", mod_cmd)
        self.assertIn("192.168.10.25/24", mod_cmd)
        self.assertIn("802-11-wireless.mtu", mod_cmd)
        self.assertIn("1480", mod_cmd)
        self.assertIn("sae", mod_cmd)

        # 2. Bluetooth audio classification & UPower auxiliary isolation
        bt_info = parse_bluetoothctl_info("Paired: yes\nConnected: yes\nIcon: audio-headset\nUUID: Audio Sink\n")
        self.assertTrue(bt_info["is_audio"])
        self.assertEqual(classify_bluetooth_device_type(bt_info["icon"], bt_info["is_audio"]), "bt_type_headset")

        upower_sample = (
            "Device: /org/freedesktop/UPower/devices/battery_BAT1\n"
            "  model: InternalBat\n  percentage: 98%\n  state: charging\n"
            "Device: /org/freedesktop/UPower/devices/headset_dev_28_52_E0_0D_91_F7\n"
            "  native-path: /org/bluez/hci0/dev_28_52_E0_0D_91_F7\n"
            "  model: oraimo Necklace Lite\n  percentage: 100%\n  state: unknown\n"
        )
        aux = parse_upower_devices(upower_sample)
        self.assertEqual(len(aux), 1)
        self.assertEqual(aux[0]["name"], "oraimo Necklace Lite")
        self.assertEqual(aux[0]["percentage"], "100%")
        self.assertEqual(aux[0]["state"], "")

        # 3. Sound cards & codecs parser (`pactl list cards`)
        card_out = (
            "Card #521\n"
            "\tName: bluez_card.28_52_E0_0D_91_F7\n"
            "\tProfiles:\n"
            "\t\ta2dp-sink: High Fidelity Playback (A2DP Sink, codec AAC) (sinks: 1, sources: 0, priority: 133, available: yes)\n"
            "\t\theadset-head-unit: Headset Head Unit (HSP/HFP, codec mSBC) (sinks: 1, sources: 1, priority: 6, available: yes)\n"
            "\tActive Profile: a2dp-sink\n"
        )
        cards = parse_pactl_cards(card_out)
        self.assertIn("bluez_card.28_52_E0_0D_91_F7", cards)
        self.assertEqual(cards["bluez_card.28_52_E0_0D_91_F7"]["active_profile"], "a2dp-sink")
        self.assertEqual(len(cards["bluez_card.28_52_E0_0D_91_F7"]["profiles"]), 2)
        self.assertTrue(set_card_profile("bluez_card.28_52_E0_0D_91_F7", "headset-head-unit", runner=_net_runner))

        # 4. RTL vs LTR Hot Corner vector orientation
        svg_ltr = render_illustration_svg("hot_corner", phase=0.5, rtl=False)
        svg_rtl = render_illustration_svg("hot_corner", phase=0.5, rtl=True)
        self.assertIn('cx="6"', svg_ltr)
        self.assertIn('cx="174"', svg_rtl)

    def test_language_and_users_backends_safety(self):
        # Locales combine core 10 + locale -a output without duplicates
        locs = list_available_locales(
            runner=lambda *_a, **_kw: SimpleNamespace(returncode=0, stdout="C.utf8\nar_EG.utf8\nfr_CA.utf8\n", stderr="")
        )
        codes = [c for c, _l in locs]
        self.assertIn("ar_EG.UTF-8", codes)
        self.assertIn("zh_CN.UTF-8", codes)
        self.assertIn("fr_CA.UTF-8", codes)
        self.assertEqual(len(codes), len(set(c.lower() for c in codes)))

        tzs = list_timezones(runner=lambda *_a, **_kw: SimpleNamespace(returncode=0, stdout="Africa/Cairo\nAsia/Riyadh\n", stderr=""))
        self.assertEqual(tzs, ["Africa/Cairo", "Asia/Riyadh"])

        # Users backend validation, stdin password transfer (never cmdline!), and refusing self-delete
        self.assertEqual(validate_username("saif_01"), "saif_01")
        with self.assertRaises(ValueError):
            validate_username("bad user!")

        captured = {}

        def _pw_runner(cmd, **kw):
            captured["cmd"] = list(cmd)
            captured["input"] = kw.get("input")
            return SimpleNamespace(returncode=0, stdout="", stderr="")

        ok_pw, _ = set_user_password_stdin("alice", "SuperSecret!99", runner=_pw_runner)
        self.assertTrue(ok_pw)
        self.assertEqual(captured["cmd"], ["pkexec", "chpasswd"])
        self.assertNotIn("SuperSecret!99", " ".join(captured["cmd"]))
        self.assertEqual(captured["input"], "alice:SuperSecret!99\n")

        with self.assertRaises(ValueError):
            delete_local_user(1000, current_uid=1000)

        users_live = list_local_users()
        self.assertIsInstance(users_live, list)
        if users_live:
            self.assertIn("username", users_live[0])
            self.assertIn("is_current", users_live[0])


class TestGtk4SettingsWindowAndPages(unittest.TestCase):
    def test_kde_fallback_when_schemas_absent(self):
        with mock.patch.object(Gio.SettingsSchemaSource, "get_default", return_value=None):
            self.assertIsNone(open_sadeem_menu_settings())
            self.assertIsNone(open_sadeem_bar_settings(schema_dir="/nonexistent-dir"))

    def test_menu_schema_bound_keys_include_width_height(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            dest_xml = os.path.join(tmpdir, "org.sadeem.menu.gschema.xml")
            shutil.copyfile(MENU_FIXTURE_SCHEMA, dest_xml)
            comp = subprocess.run(["glib-compile-schemas", "--strict", tmpdir], capture_output=True, text=True)
            self.assertEqual(comp.returncode, 0, comp.stderr)
            schema_src = Gio.SettingsSchemaSource.new_from_directory(tmpdir, None, False)
            schema = schema_src.lookup("org.sadeem.menu", False)
            schema_keys = set(schema.list_keys())
            self.assertTrue(set(SADEEM_MENU_BOUND_KEYS).issubset(schema_keys))
            self.assertIn("menu-layout", SADEEM_MENU_BOUND_KEYS)
            self.assertIn("menu-width", SADEEM_MENU_BOUND_KEYS)
            self.assertIn("menu-height", SADEEM_MENU_BOUND_KEYS)

    def test_live_sadeem_settings_window_bar_and_14_pages(self):
        if not _has_display():
            self.skipTest("No graphical display available in headless test environment")

        Adw.init()
        from app import SIDEBAR_SECTIONS, SadeemSettingsWindow

        total_pages = sum(len(entries) for _g, entries in SIDEBAR_SECTIONS)
        self.assertEqual(len(SIDEBAR_SECTIONS), 4)
        self.assertEqual(total_pages, 15)

        with tempfile.TemporaryDirectory(prefix="sadeem_bar_ui_") as tmp:
            shutil.copyfile(BAR_FIXTURE_SCHEMA, os.path.join(tmp, "org.sadeem.bar.gschema.xml"))
            comp = subprocess.run(["glib-compile-schemas", "--strict", tmp], capture_output=True, text=True)
            self.assertEqual(comp.returncode, 0, comp.stderr)
            src = Gio.SettingsSchemaSource.new_from_directory(tmp, Gio.SettingsSchemaSource.get_default(), False)
            schema = src.lookup("org.sadeem.bar", True)
            gs = Gio.Settings.new_full(schema, Gio.memory_settings_backend_new(), None)

            app = Adw.Application(
                application_id="org.sadeem.System.TestUI",
                flags=Gio.ApplicationFlags.NON_UNIQUE,
            )
            app.register(None)
            t0 = time.perf_counter()
            win = SadeemSettingsWindow(app, initial_tab="appearance")
            init_ms = (time.perf_counter() - t0) * 1000.0
            try:
                # Verify Lazy Page Loading & < 500ms window construction time
                self.assertEqual(len(win._built_pages), 1)
                self.assertIn("appearance", win._built_pages)
                self.assertLess(init_ms, 500.0, f"Window construction took {init_ms:.1f}ms (>= 500ms)")

                self.assertEqual(len(win._nav_rows), 15)
                self.assertFalse(hasattr(win, "_desktop_page"))
                self.assertFalse(hasattr(win._appearance_page, "custom_row"))
                for pid in ALL_SIDEBAR_TABS:
                    win.set_active_tab(pid)
                    self.assertEqual(win._content_stack.get_visible_child_name(), pid)

                self.assertEqual(len(win._built_pages), 15)
                # Atomic recovery widgets live in AboutPage (`about`)
                self.assertTrue(hasattr(win._ensure_page("about"), "btn_pin"))
                self.assertTrue(hasattr(win._ensure_page("about"), "btn_rollback"))

                # Switch internal Adw.ToggleGroup tabs on Appearance (style/themes), Devices, Language, Privacy
                win._appearance_page._stack.set_visible_child_name("themes")
                self.assertEqual(win._appearance_page._stack.get_visible_child_name(), "themes")
                self.assertFalse(win._appearance_page.preset_group.get_description() or "")
                win._devices_page._stack.set_visible_child_name("a11y")
                self.assertEqual(win._devices_page._stack.get_visible_child_name(), "a11y")
                win._language_page._stack.set_visible_child_name("keyboard")
                self.assertEqual(win._language_page._stack.get_visible_child_name(), "keyboard")
                win._privacy_page._stack.set_visible_child_name("wellbeing")
                self.assertEqual(win._privacy_page._stack.get_visible_child_name(), "wellbeing")

                # Display Apply button stays insensitive until user actually changes a control
                disp = win._ensure_page("displays")
                self.assertFalse(disp._apply_btn.get_sensitive())
                disp._set_dirty(True)
                self.assertTrue(disp._apply_btn.get_sensitive())
                disp._set_dirty(False)
                self.assertFalse(disp._apply_btn.get_sensitive())

                # Sidebar instant search test: rollback now lives in About Sadeem & Atomic Recovery
                win._search_entry.set_text("rollback")
                self.assertTrue(win._nav_rows["about"].get_visible())
                self.assertFalse(win._nav_rows["bluetooth"].get_visible())
                win._search_entry.set_text("")

                # Bar bindings + segmented tabs fixture test
                bar_root = win.build_bar_page(settings=gs)
                self.assertIsInstance(bar_root, Gtk.Box)
                w = win._bar_widgets
                self.assertFalse(w["corner-radius-custom-row"].get_visible())
                w["corner-radius-preset"].set_selected(3)
                self.assertEqual(gs.get_string("corner-radius-preset"), "custom")
                self.assertTrue(w["corner-radius-custom-row"].get_visible())
                w["layout-mode"].set_selected(2)
                self.assertFalse(w["position"].get_sensitive())
                # hide-corner-mode visual cards binding check
                self.assertIn("hide-corner-mode", w)
                corner_cards = w["hide-corner-mode"]
                self.assertEqual(set(corner_cards.keys()), {"none", "clock", "system-island"})
                self.assertEqual(gs.get_string("hide-corner-mode"), "none")
                self.assertTrue(corner_cards["none"].has_css_class("selected"))
                corner_cards["clock"].emit("clicked")
                self.assertEqual(gs.get_string("hide-corner-mode"), "clock")
                self.assertTrue(corner_cards["clock"].has_css_class("selected"))
                self.assertFalse(corner_cards["none"].has_css_class("selected"))
                corner_cards["system-island"].emit("clicked")
                self.assertEqual(gs.get_string("hide-corner-mode"), "system-island")
                self.assertTrue(corner_cards["system-island"].has_css_class("selected"))
                w["reset-btn"].emit("clicked")
                self.assertEqual(gs.get_string("layout-mode"), "islands")
                self.assertEqual(gs.get_string("hide-corner-mode"), "none")
                self.assertTrue(corner_cards["none"].has_css_class("selected"))
            finally:
                win._signals.cleanup()
                win.destroy()

    def test_v210_menu_layout_and_bar_corner_mode_bindings_and_i18n(self):
        from i18n import TRANSLATIONS
        from illustrations import render_illustration_svg
        from pages.desktop_page import build_menu_page
        from utils import SignalRegistry

        ten_langs = ("en", "ar", "fr", "es", "de", "tr", "ru", "pt", "it", "zh")
        new_keys = (
            "bar_corner_mode_title",
            "bar_corner_mode_desc",
            "bar_corner_none",
            "bar_corner_clock",
            "bar_corner_system",
            "menu_layout_title",
            "menu_layout_desc",
            "menu_layout_board",
            "menu_layout_grid",
            "menu_layout_classic",
            "menu_layout_compact",
            "menu_layout_fullscreen",
        )
        for lang_code in ten_langs:
            tr = TRANSLATIONS[lang_code]
            for val in tr.values():
                if isinstance(val, str):
                    self.assertNotIn("zorin", val.lower(), f"Unexpected 'zorin' text in {lang_code}")
            for k in new_keys:
                self.assertTrue(isinstance(tr.get(k), str) and tr[k].strip(), f"Missing {k} in {lang_code}")
                if lang_code != "en":
                    self.assertNotEqual(tr[k], TRANSLATIONS["en"][k], f"{lang_code}.{k} left untranslated")

        self.assertEqual(TRANSLATIONS["ar"]["bar_corner_none"], "إخفاء الكل")
        self.assertEqual(TRANSLATIONS["ar"]["bar_corner_clock"], "إبقاء الساعة والتاريخ بالزاوية")
        self.assertEqual(TRANSLATIONS["ar"]["bar_corner_system"], "إبقاء جزيرة النظام كاملة بالزاوية")
        self.assertEqual(TRANSLATIONS["ar"]["menu_layout_board"], "لوحة سديم")
        self.assertEqual(TRANSLATIONS["ar"]["menu_layout_grid"], "الشبكة الشاملة")
        self.assertEqual(TRANSLATIONS["ar"]["menu_layout_classic"], "الكلاسيكي")
        self.assertEqual(TRANSLATIONS["ar"]["menu_layout_compact"], "المدمج العصري")
        self.assertEqual(TRANSLATIONS["ar"]["menu_layout_fullscreen"], "شاشة كاملة")

        # Validate SVG illustration renderers across LTR/RTL and light/dark
        for svg_kind in (
            "menu_layout_board",
            "menu_layout_grid",
            "menu_layout_classic",
            "menu_layout_compact",
            "menu_layout_fullscreen",
            "bar_corner_none",
            "bar_corner_clock",
            "bar_corner_system",
        ):
            for rtl_flag in (False, True):
                for dark_flag in (False, True):
                    svg_str = render_illustration_svg(svg_kind, phase=0.4, dark=dark_flag, rtl=rtl_flag)
                    self.assertTrue(svg_str.startswith("<svg "), f"Invalid SVG for {svg_kind}")
                    self.assertIn("</svg>", svg_str)

        if _has_display():
            Adw.init()
            with tempfile.TemporaryDirectory(prefix="sadeem_menu_ui_") as tmp:
                shutil.copyfile(MENU_FIXTURE_SCHEMA, os.path.join(tmp, "org.sadeem.menu.gschema.xml"))
                comp = subprocess.run(["glib-compile-schemas", "--strict", tmp], capture_output=True, text=True)
                self.assertEqual(comp.returncode, 0, comp.stderr)
                src = Gio.SettingsSchemaSource.new_from_directory(tmp, Gio.SettingsSchemaSource.get_default(), False)
                schema = src.lookup("org.sadeem.menu", True)
                menu_gs = Gio.Settings.new_full(schema, Gio.memory_settings_backend_new(), None)
                sig = SignalRegistry()
                try:
                    menu_root = build_menu_page(menu_gs, signals=sig)
                    stack = menu_root.get_last_child()
                    app_page = stack.get_child_by_name("appearance")
                    self.assertIsNotNone(app_page)
                    menu_cards = menu_root._menu_widgets["menu-layout"]
                    self.assertEqual(
                        set(menu_cards.keys()),
                        {"board", "grid", "classic", "compact", "fullscreen"},
                    )
                    menu_cards["classic"].emit("clicked")
                    self.assertEqual(menu_gs.get_string("menu-layout"), "classic")
                    self.assertTrue(menu_cards["classic"].has_css_class("selected"))
                    menu_cards["fullscreen"].emit("clicked")
                    self.assertEqual(menu_gs.get_string("menu-layout"), "fullscreen")
                    self.assertTrue(menu_cards["fullscreen"].has_css_class("selected"))
                    self.assertFalse(menu_cards["classic"].has_css_class("selected"))
                finally:
                    sig.cleanup()

    def test_v2_polish_autostart_lsblk_recovery_labels(self):
        from backends.autostart_backend import is_system_autostart_agent
        from backends.system_backend import parse_lsblk_disks, format_storage_summary
        from i18n import TRANSLATIONS

        self.assertTrue(is_system_autostart_agent("nvidia-settings.desktop", {"exec": "nvidia-settings --load-config-only"}))
        sample_lsblk = "\n".join([
            "sda     disk 1000204886016 TOSHIBA MQ04ABF100 0",
            "zram0   disk    8074035200                    0",
            "nvme0n1 disk  128035676160 HFM128GDJTNG-8310A 0",
            "sdb     disk   32017047552 SanDisk Ultra      1",
        ])
        disks = parse_lsblk_disks(sample_lsblk)
        self.assertEqual(len(disks), 2)
        summary = format_storage_summary(disks, 81 * (1000 ** 3))
        self.assertIn("1.13 TB", summary)
        self.assertIn("128 GB NVMe", summary)
        self.assertIn("1 TB Toshiba", summary)
        self.assertIn("81 GB free", summary)

        for lang_code in ("en", "ar"):
            tr = TRANSLATIONS[lang_code]
            for key in ("recovery_grp_title", "recovery_pin_btn", "recovery_unpin_btn", "rollback_btn"):
                self.assertNotIn("rpm-ostree", tr[key])
                self.assertNotIn("ostree admin", tr[key])
                self.assertNotIn("Atomic Recovery", tr[key])
                self.assertNotIn("(Unpin)", tr[key])
            for tab_key in ("app_tab_style", "app_tab_themes", "bar_tab_shape", "bar_tab_behavior", "menu_tab_appearance", "menu_tab_content"):
                self.assertTrue(tr[tab_key])

    def test_phase1_fixes_ssh_network_flatpak_wallpapers_and_rdp(self):
        # 1. set_sshd_enabled contract & SystemPage._on_ssh_toggled boolean handling
        ssh_cmds = []
        self.assertIs(set_sshd_enabled(True, runner=lambda c, **_kw: ssh_cmds.append(list(c)) or SimpleNamespace(returncode=0, stdout="", stderr="")), True)
        self.assertEqual(ssh_cmds[-1], ["pkexec", "systemctl", "enable", "--now", "sshd"])
        self.assertIs(set_sshd_enabled(False, runner=lambda c, **_kw: SimpleNamespace(returncode=126, stdout="", stderr="Dismissed")), False)
        with open(os.path.join(SHARE_DIR, "pages", "system_page.py"), "r", encoding="utf-8") as fp:
            sys_src = fp.read()
        self.assertNotIn("res = set_sshd_enabled", sys_src)

        # 2. parse_nmcli_kv_lines unescapes \: and \\ cleanly
        kv = parse_nmcli_kv_lines(
            "GENERAL.HWADDR:AA\\:BB\\:CC\\:DD\\:EE\\:FF\n"
            "IP6.ADDRESS[1]:fe80\\:\\:1/64\n"
            "CUSTOM.ESCAPED:foo\\\\bar\\:baz\n"
        )
        self.assertEqual(kv["GENERAL.HWADDR"], ["AA:BB:CC:DD:EE:FF"])
        self.assertEqual(kv["IP6.ADDRESS[1]"], ["fe80::1/64"])
        self.assertEqual(kv["CUSTOM.ESCAPED"], ["foo\\bar:baz"])

        # 3. apply_wifi_connection_settings validation & edge cases
        wifi_cmds = []

        def _wifi_runner(cmd, **_kw):
            wifi_cmds.append(list(cmd))
            return SimpleNamespace(returncode=0, stdout="", stderr="")

        ok_bad_ip4, msg_bad_ip4 = apply_wifi_connection_settings(
            "uuid-1", {"ipv4_method": "manual", "ipv4_addr_cfg": ""}, runner=_wifi_runner
        )
        self.assertFalse(ok_bad_ip4)
        self.assertIn("IPv4", msg_bad_ip4)
        self.assertEqual(wifi_cmds, [])

        ok_dis6, _ = apply_wifi_connection_settings(
            "uuid-1",
            {
                "ipv6_method": "disabled",
                "ipv6_dns_cfg": "2001:4860:4860::8888",
                "ipv6_dns_auto": False,
                "key_mgmt": "none",
            },
            runner=_wifi_runner,
        )
        self.assertTrue(ok_dis6)
        self.assertNotIn("ipv6.dns", wifi_cmds[0])
        self.assertNotIn("ipv6.ignore-auto-dns", wifi_cmds[0])
        self.assertIn(["nmcli", "connection", "modify", "uuid-1", "remove", "802-11-wireless-security"], wifi_cmds)

        # 4. apply_dns_preset & get_active_dns_preset with IPv6 and device reapply
        dns_cmds = []

        def _dns_runner(cmd, **_kw):
            dns_cmds.append(list(cmd))
            if cmd[:4] == ["nmcli", "-t", "-f", "UUID,TYPE"]:
                return SimpleNamespace(returncode=0, stdout="uuid-1:802-11-wireless\n", stderr="")
            if cmd[:3] == ["nmcli", "-g", "ipv6.method"]:
                return SimpleNamespace(returncode=0, stdout="auto\n", stderr="")
            if cmd[:3] == ["nmcli", "-g", "GENERAL.DEVICES"]:
                return SimpleNamespace(returncode=0, stdout="wlp4s0\n", stderr="")
            return SimpleNamespace(returncode=0, stdout="", stderr="")

        self.assertTrue(apply_dns_preset("cloudflare", runner=_dns_runner))
        self.assertIn(["nmcli", "connection", "modify", "uuid-1", "ipv6.dns", DNS_V6_PRESETS["cloudflare"], "ipv6.ignore-auto-dns", "yes"], dns_cmds)
        self.assertIn(["nmcli", "device", "reapply", "wlp4s0"], dns_cmds)
        self.assertFalse(any(c[:3] == ["nmcli", "connection", "up"] for c in dns_cmds))

        # Match IPv6-only DNS preset in get_active_dns_preset
        def _v6_detect_runner(cmd, **_kw):
            if cmd[:4] == ["nmcli", "-t", "-f", "UUID,TYPE"]:
                return SimpleNamespace(returncode=0, stdout="uuid-1:802-11-wireless\n", stderr="")
            if cmd[:3] == ["nmcli", "-g", "ipv4.dns"]:
                return SimpleNamespace(returncode=0, stdout="", stderr="")
            if cmd[:3] == ["nmcli", "-g", "ipv6.dns"]:
                return SimpleNamespace(returncode=0, stdout=DNS_V6_PRESETS["quad9"] + "\n", stderr="")
            return SimpleNamespace(returncode=0, stdout="", stderr="")

        self.assertEqual(get_active_dns_preset(runner=_v6_detect_runner), "quad9")

        # 5. parse_flatpak_effective_permissions (:ro/:rw/:create & !negations)
        p_ro = parse_flatpak_effective_permissions("[Context]\nfilesystems=home:ro;xdg-download:create;\n")
        self.assertTrue(p_ro["home"])
        p_host_ro = parse_flatpak_effective_permissions("[Context]\nfilesystems=host:ro;\n")
        self.assertTrue(p_host_ro["home"])
        p_neg = parse_flatpak_effective_permissions(
            "[Context]\nshared=network;!network;\ndevices=dri;!dri;\nfilesystems=home;!home;\n"
        )
        self.assertFalse(p_neg["network"])
        self.assertFalse(p_neg["gpu"])
        self.assertFalse(p_neg["home"])
        # host still exposes $HOME even when !home is present
        p_host_neg_home = parse_flatpak_effective_permissions("[Context]\nfilesystems=host;!home;\n")
        self.assertTrue(p_host_neg_home["home"])
        p_neg_host = parse_flatpak_effective_permissions("[Context]\nfilesystems=host:rw;!host;\n")
        self.assertFalse(p_neg_host["home"])

        # 6. User wallpapers prioritized before 12-item slice
        self.assertTrue(WALLPAPER_DIRS[0].endswith("/.local/share/backgrounds"))
        with tempfile.TemporaryDirectory() as tmp:
            u_dir = os.path.join(tmp, "user_bg")
            s_dir = os.path.join(tmp, "sys_bg")
            os.makedirs(u_dir)
            os.makedirs(s_dir)
            atomic_write_text(os.path.join(u_dir, "my-custom.png"), "x")
            for idx in range(15):
                atomic_write_text(os.path.join(s_dir, f"sys-{idx:02d}.jpg"), "x")
            listed = list_system_wallpapers((u_dir, s_dir))[:12]
            self.assertEqual(len(listed), 12)
            self.assertEqual(listed[0]["path"], os.path.join(u_dir, "my-custom.png"))

        # 7. set_rdp_enabled rolls back GSettings if systemctl --user fails
        fake_state = {"enable": False}
        fake_gs = SimpleNamespace(
            get_boolean=lambda _k: fake_state["enable"],
            set_boolean=lambda _k, v: fake_state.__setitem__("enable", bool(v)),
        )
        with mock.patch("backends.users_backend.open_gsettings", return_value=fake_gs):
            self.assertFalse(set_rdp_enabled(True, runner=lambda *_a, **_kw: SimpleNamespace(returncode=1, stdout="", stderr="err")))
            self.assertFalse(fake_state["enable"])
            self.assertTrue(set_rdp_enabled(True, runner=lambda *_a, **_kw: SimpleNamespace(returncode=0, stdout="", stderr="")))
            self.assertTrue(fake_state["enable"])

        # 8. Open saved Wi-Fi QR formatting treats '-' / 'none' as nopass
        self.assertEqual(format_wifi_qr_payload("OpenCafe", "", "-"), "WIFI:T:nopass;S:OpenCafe;;")

    def test_phase2_disk_tag_illustrations_cache_signals_and_spec(self):
        from backends.system_backend import _format_disk_tag
        import illustrations

        # 1. _format_disk_tag: >= 1000 GB threshold & rstrip before ' TB'
        self.assertEqual(_format_disk_tag({"name": "sda", "size_bytes": 1000 * (1000 ** 3), "model": "Samsung SSD"}), "1 TB Samsung")
        self.assertEqual(_format_disk_tag({"name": "nvme0n1", "size_bytes": 1500 * (1000 ** 3), "model": ""}), "1.5 TB NVMe")
        self.assertEqual(_format_disk_tag({"name": "sda", "size_bytes": 512 * (1000 ** 3), "model": ""}), "512 GB")

        # 2. illustrations.py: accent cache avoids repeated disk reads
        illustrations.invalidate_accent_cache()
        with mock.patch("illustrations.detect_current_color", return_value="#135d66") as det_mock:
            for _ in range(10):
                _is_dark, acc = illustrations._palette()
                self.assertEqual(acc, "#135d66")
            self.assertEqual(det_mock.call_count, 1)
            illustrations.invalidate_accent_cache()
            illustrations._palette()
            self.assertEqual(det_mock.call_count, 2)

        # 3. illustrations.py: StyleManager signals disconnected cleanly on unrealize without extra render
        class _FakeSM:
            def __init__(self):
                self._next_id = 1
                self.handlers = {}

            def get_dark(self):
                return True

            def connect(self, sig, cb):
                sid = self._next_id
                self._next_id += 1
                self.handlers[sid] = (sig, cb)
                return sid

            def disconnect(self, sid):
                self.handlers.pop(sid, None)

        class _FakeWidget:
            def __init__(self):
                self.signals = {}
                self.controllers = []

            def add_controller(self, c):
                self.controllers.append(c)

            def connect(self, sig, cb):
                self.signals.setdefault(sig, []).append(cb)
                return len(self.signals[sig])

            def emit_fake(self, sig):
                for cb in self.signals.get(sig, []):
                    cb(self)

        class _FakeMotion:
            def __init__(self):
                self.callbacks = {}

            def connect(self, sig, cb):
                self.callbacks[sig] = cb

        fake_sm = _FakeSM()
        fake_host = _FakeWidget()
        fake_pic = mock.MagicMock()
        fake_motion = _FakeMotion()
        illustrations.invalidate_accent_cache()
        captured_ticks = []

        def _fake_timeout_add(_ms, fn):
            captured_ticks.append(fn)
            return 42

        with mock.patch.object(illustrations.Adw.StyleManager, "get_default", return_value=fake_sm), \
             mock.patch.object(illustrations.Gtk.EventControllerMotion, "new", return_value=fake_motion), \
             mock.patch("illustrations.detect_current_color", return_value="#7a1c33") as det_tick_mock, \
             mock.patch("illustrations._svg_texture", return_value="fake-tex") as tex_mock, \
             mock.patch.object(illustrations.GLib, "timeout_add", side_effect=_fake_timeout_add), \
             mock.patch.object(illustrations.GLib, "source_remove") as src_rem_mock:
            illustrations._attach_hover_animation(fake_host, fake_pic, "theme_dark")
            self.assertEqual(len(fake_sm.handlers), 2)
            self.assertEqual(det_tick_mock.call_count, 1)

            # Simulate hover enter & 5 ticks -> zero additional detect_current_color calls
            fake_motion.callbacks["enter"]()
            self.assertEqual(len(captured_ticks), 1)
            for _ in range(5):
                captured_ticks[0]()
            self.assertEqual(det_tick_mock.call_count, 1)
            tex_before = tex_mock.call_count
            # unrealize must cancel timer & disconnect StyleManager signals WITHOUT rendering a fresh texture
            fake_host.emit_fake("unrealize")
            src_rem_mock.assert_called_once_with(42)
            self.assertEqual(fake_sm.handlers, {})
            self.assertEqual(tex_mock.call_count, tex_before)
            self.assertEqual(det_tick_mock.call_count, 1)

        # 4. Broken systemd updater symlink is gone and spec does not package usr/lib/systemd
        dangling = os.path.join(REPO_ROOT, "usr/lib/systemd/user/timers.target.wants/sadeem-updater-check.timer")
        self.assertFalse(os.path.lexists(dangling))
        with open(os.path.join(REPO_ROOT, "sadeem-system.spec"), "r", encoding="utf-8") as fp:
            spec_txt = fp.read()
        self.assertIn("Name:           sadeem-system", spec_txt)
        self.assertNotIn("usr/lib/systemd", spec_txt)

    def test_extra_locales_full_key_parity_and_placeholders(self):
        import re
        from locale_packs import EXTRA_LOCALES

        en_base = TRANSLATIONS["en"]
        en_keys = set(en_base.keys())
        ph_re = re.compile(r"\{[a-zA-Z0-9_]+\}")
        expected_langs = ("fr", "es", "de", "tr", "ru", "pt", "it", "zh")
        self.assertEqual(set(EXTRA_LOCALES.keys()), set(expected_langs))

        for lang_code in expected_langs:
            pack = EXTRA_LOCALES[lang_code]
            self.assertEqual(set(pack.keys()), en_keys, f"Missing or extra keys in EXTRA_LOCALES[{lang_code!r}]")
            for k, en_val in en_base.items():
                tr_val = pack[k]
                if isinstance(en_val, list):
                    self.assertIsInstance(tr_val, list, f"{lang_code}.{k} must be a list")
                    self.assertEqual(len(tr_val), len(en_val), f"{lang_code}.{k} list length mismatch")
                    for idx, elem in enumerate(tr_val):
                        self.assertTrue(isinstance(elem, str) and bool(elem.strip()), f"Empty item in {lang_code}.{k}[{idx}]")
                else:
                    self.assertIsInstance(tr_val, str, f"{lang_code}.{k} must be a str")
                    self.assertTrue(bool(tr_val.strip()), f"Empty translation for {lang_code}.{k}")
                    self.assertEqual(
                        set(ph_re.findall(tr_val)),
                        set(ph_re.findall(en_val)),
                        f"Placeholder mismatch in {lang_code}.{k}",
                    )

    def test_v216_hover_animation_survives_gc_and_subtab_cli(self):
        import gc
        import illustrations
        from utils import parse_cli_subtab

        self.assertEqual(parse_cli_subtab(["sadeem-system", "--tab=bar", "--subtab=behavior"]), "behavior")
        self.assertEqual(parse_cli_subtab(["sadeem-system", "--tab", "menu", "--subtab", "content"]), "content")
        self.assertIsNone(parse_cli_subtab(["sadeem-system", "--tab=menu"]))

        if _has_display():
            Adw.init()
            def _make_btn():
                b, _pic = illustrations.build_visual_option_button("menu_layout_board", "Board", lambda: None)
                return b
            btn = _make_btn()
            gc.collect()
            self.assertIsNotNone(getattr(btn, "_sadeem_anim_pic", None))

    def test_18_language_localization_rtl_locales_and_keyboards(self):
        import re
        from backends.input_backend import COMMON_INPUT_LAYOUTS, KEYBINDING_SHORTCUTS
        from backends.locale_backend import SADEEM_CORE_LOCALES
        from i18n import (
            SUPPORTED_LANGS,
            TRANSLATIONS,
            detect_language,
            get_lang,
            is_rtl,
            set_lang,
            t,
        )
        from locale_packs import EXTRA_LOCALES
        from locale_packs_asia import ASIA_LOCALES
        from locale_packs_central import CENTRAL_LOCALES

        all_18 = (
            "en", "ar", "fr", "es", "de", "tr", "ru", "pt", "it", "zh",
            "hi", "ur", "ms", "id", "fa", "ps", "uz", "tk",
        )
        self.assertEqual(len(all_18), 18)
        self.assertEqual(set(SUPPORTED_LANGS), set(all_18))
        self.assertEqual(set(TRANSLATIONS.keys()), set(all_18))
        self.assertEqual(set(ASIA_LOCALES.keys()), {"hi", "ur", "ms", "id"})
        self.assertEqual(set(CENTRAL_LOCALES.keys()), {"fa", "ps", "uz", "tk"})

        en_base = TRANSLATIONS["en"]
        en_keys = set(en_base.keys())
        ph_re = re.compile(r"\{[a-zA-Z0-9_]+\}")

        # Verify raw pack parity (not just merged fallback) for all 18 languages
        raw_packs = {
            "en": TRANSLATIONS["en"],
            "ar": TRANSLATIONS["ar"],
            **EXTRA_LOCALES,
            **ASIA_LOCALES,
            **CENTRAL_LOCALES,
        }
        self.assertEqual(set(raw_packs.keys()), set(all_18))
        for lang_code in all_18:
            pack = raw_packs[lang_code]
            self.assertEqual(set(pack.keys()), en_keys, f"Key parity mismatch in raw pack {lang_code!r}")
            tr = TRANSLATIONS[lang_code]
            self.assertEqual(set(tr.keys()), en_keys, f"Key parity mismatch in TRANSLATIONS[{lang_code!r}]")
            for k, en_val in en_base.items():
                val = pack[k]
                if isinstance(en_val, list):
                    self.assertIsInstance(val, list, f"{lang_code}.{k} must be list")
                    self.assertEqual(len(val), len(en_val), f"{lang_code}.{k} length mismatch")
                    for idx, item in enumerate(val):
                        self.assertTrue(isinstance(item, str) and item.strip(), f"Empty {lang_code}.{k}[{idx}]")
                        self.assertNotIn("zorin", item.lower())
                else:
                    self.assertIsInstance(val, str, f"{lang_code}.{k} must be str")
                    self.assertTrue(val.strip(), f"Empty {lang_code}.{k}")
                    self.assertNotIn("zorin", val.lower())
                    self.assertEqual(
                        set(ph_re.findall(val)),
                        set(ph_re.findall(en_val)),
                        f"Placeholder mismatch in {lang_code}.{k}: {val!r} vs {en_val!r}",
                    )
            for _schema, _key, title_key in KEYBINDING_SHORTCUTS:
                self.assertIn(title_key, pack)

        # Locale detection, Dari/prs -> fa mapping, unknown -> en fallback, and RTL detection
        prev_lang = get_lang()
        try:
            rtl_4 = {"ar", "ur", "fa", "ps"}
            for code in all_18:
                set_lang(code)
                self.assertEqual(get_lang(), code)
                self.assertEqual(is_rtl(), code in rtl_4, f"RTL mismatch for {code}")
                self.assertTrue(bool(t("app_title").strip()))

            self.assertTrue(is_rtl("he"))
            self.assertTrue(is_rtl("prs"))
            self.assertTrue(is_rtl("fa_AF"))
            self.assertFalse(is_rtl("uz"))
            self.assertFalse(is_rtl("tk"))

            set_lang("prs")
            self.assertEqual(get_lang(), "fa")
            self.assertTrue(is_rtl())

            set_lang("fa_AF.UTF-8")
            self.assertEqual(get_lang(), "fa")
            self.assertTrue(is_rtl())

            for env_val, expected in (
                ("prs_AF.UTF-8", "fa"),
                ("prs", "fa"),
                ("fa_AF.UTF-8", "fa"),
                ("fa_AF", "fa"),
                ("ps_AF.UTF-8", "ps"),
                ("uz_UZ.UTF-8", "uz"),
                ("tk_TM.UTF-8", "tk"),
                ("hi_IN.UTF-8", "hi"),
                ("ur_PK.UTF-8", "ur"),
                ("ms_MY.UTF-8", "ms"),
                ("id_ID.UTF-8", "id"),
                ("zz_ZZ.UTF-8", "en"),
            ):
                with mock.patch.dict(os.environ, {"LC_ALL": env_val, "LC_MESSAGES": "", "LANGUAGE": "", "LANG": ""}, clear=False), \
                     mock.patch("i18n.GLib.get_language_names", return_value=[]):
                    self.assertEqual(detect_language(), expected, f"detect_language failed for {env_val}")
        finally:
            set_lang(prev_lang)

        # SADEEM_CORE_LOCALES: all 18 official Sadeem locales
        self.assertEqual(len(SADEEM_CORE_LOCALES), 18)
        core_codes = [c for c, _lbl in SADEEM_CORE_LOCALES]
        self.assertEqual(
            core_codes,
            [
                "ar_EG.UTF-8",
                "en_US.UTF-8",
                "fr_FR.UTF-8",
                "es_ES.UTF-8",
                "de_DE.UTF-8",
                "tr_TR.UTF-8",
                "ru_RU.UTF-8",
                "pt_BR.UTF-8",
                "it_IT.UTF-8",
                "zh_CN.UTF-8",
                "hi_IN.UTF-8",
                "ur_PK.UTF-8",
                "ms_MY.UTF-8",
                "id_ID.UTF-8",
                "fa_IR.UTF-8",
                "ps_AF.UTF-8",
                "uz_UZ.UTF-8",
                "tk_TM.UTF-8",
            ],
        )

        # Curated keyboard layouts include all required regional layouts
        layout_codes = {code for code, _lbl in COMMON_INPUT_LAYOUTS}
        for req_layout in ("af", "af+ps", "af+uz", "ir", "uz", "tm", "pk", "in", "my", "id"):
            self.assertIn(req_layout, layout_codes, f"Missing curated keyboard layout: {req_layout}")

        # .desktop file has Name[xx], GenericName[xx], Comment[xx] for all 17 non-en locales
        desktop_path = os.path.join(REPO_ROOT, "usr/share/applications/org.sadeem.System.desktop")
        with open(desktop_path, "r", encoding="utf-8") as fp:
            desk = fp.read()
        for loc in ("ar", "fr", "es", "de", "tr", "ru", "pt", "it", "zh_CN", "hi", "ur", "ms", "id", "fa", "ps", "uz", "tk"):
            self.assertIn(f"Name[{loc}]=", desk)
            self.assertIn(f"GenericName[{loc}]=", desk)
            self.assertIn(f"Comment[{loc}]=", desk)


if __name__ == "__main__":
    unittest.main()
