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
    parse_flatpak_effective_permissions,
    set_flatpak_permission,
    validate_flatpak_app_id,
)
from backends.autostart_backend import (  # noqa: E402
    add_autostart_app,
    list_autostart_entries,
    remove_user_autostart,
    set_autostart_enabled,
)
from backends.background_updater import (  # noqa: E402
    is_transient_network_error,
    run_background_update_check,
    run_command_with_network_retry,
    send_desktop_notification,
    wait_for_network_recovery,
)
from backends.system_backend import (  # noqa: E402
    clear_recent_files,
    empty_user_trash,
    find_shadowed_extensions,
    parse_ostree_deployments,
    pin_ostree_deployment,
    remove_shadowed_extensions,
    validate_hostname,
)
from backends.theme_backend import (  # noqa: E402
    GNOME_ACCENT_MAP,
    PRESET_HEXES,
    compute_color_palette,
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
            "usr/share/sadeem-system/utils.py",
            "usr/share/sadeem-system/backends/__init__.py",
            "usr/share/sadeem-system/backends/theme_backend.py",
            "usr/share/sadeem-system/backends/autostart_backend.py",
            "usr/share/sadeem-system/backends/apps_backend.py",
            "usr/share/sadeem-system/backends/system_backend.py",
            "usr/share/sadeem-system/backends/background_updater.py",
            "usr/share/sadeem-system/pages/__init__.py",
            "usr/share/sadeem-system/pages/appearance_page.py",
            "usr/share/sadeem-system/pages/desktop_page.py",
            "usr/share/sadeem-system/pages/apps_page.py",
            "usr/share/sadeem-system/pages/privacy_page.py",
            "usr/share/sadeem-system/pages/system_page.py",
            "usr/share/sadeem-system/pages/placeholder_page.py",
        )
        for rel in expected_rel:
            self.assertTrue(os.path.isfile(os.path.join(REPO_ROOT, rel)), f"Missing modular file: {rel}")

        with open(BIN_PATH, "r", encoding="utf-8") as f:
            launcher_lines = f.read().splitlines()
        self.assertLess(len(launcher_lines), 45, "usr/bin/sadeem-system must be a thin launcher")

        # Legacy updates & drivers pages must be absent from sidebar UI
        self.assertNotIn("updates", ALL_SIDEBAR_TABS)
        self.assertNotIn("drivers", ALL_SIDEBAR_TABS)
        self.assertEqual(len(ALL_SIDEBAR_TABS), 14)

    def test_polkit_rule_desktop_and_spec_preserved(self):
        polkit_path = os.path.join(REPO_ROOT, "etc/polkit-1/rules.d/49-sadeem-updater.rules")
        with open(polkit_path, "r", encoding="utf-8") as f:
            polkit = f.read()
        self.assertNotIn("org.freedesktop.policykit.exec", polkit)
        for action in (
            "org.projectatomic.rpmostree1.upgrade",
            "org.projectatomic.rpmostree1.cleanup",
            "org.projectatomic.rpmostree1.cancel",
        ):
            self.assertIn(action, polkit)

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
        self.assertIn("49-sadeem-updater.rules", spec)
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
        en_keys = set(TRANSLATIONS["en"].keys())
        ar_keys = set(TRANSLATIONS["ar"].keys())
        self.assertEqual(en_keys, ar_keys)
        for lang in ("en", "ar"):
            for k, v in TRANSLATIONS[lang].items():
                if isinstance(v, list):
                    self.assertTrue(len(v) >= 5)
                else:
                    self.assertTrue(isinstance(v, str) and bool(v.strip()), f"Empty {lang}.{k}")
        set_lang("ar")
        self.assertEqual(t("app_title"), "إعدادات سديم")
        for mixed in ("Scale", "Multitasking", "Appearance"):
            self.assertNotIn(mixed, str(TRANSLATIONS["ar"].values()))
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

    def test_network_retry_and_background_updater(self):
        self.assertTrue(is_transient_network_error("TLS handshake timeout"))
        self.assertFalse(is_transient_network_error("error: No space left on device"))
        code, out = run_command_with_network_retry(
            lambda a: (0, "ok") if a > 0 else (1, "unexpected EOF"),
            lambda: False,
            wait_fn=lambda _d: True,
            backoff_schedule=(0.0,),
        )
        self.assertEqual((code, out), (0, "ok"))

        with mock.patch("backends.background_updater.load_updater_config", return_value={"policy": "manual"}):
            self.assertEqual(run_background_update_check(), 0)

        ev = threading.Event()
        ev.set()
        self.assertFalse(wait_for_network_recovery(ev.is_set, probe_fn=lambda: True, backoff_sec=0.0))

        with mock.patch("backends.background_updater.shutil.which", return_value="/usr/bin/notify-send"), \
             mock.patch("backends.background_updater.subprocess.Popen") as pm, \
             mock.patch("backends.background_updater.threading.Thread"):
            pm.return_value.communicate.return_value = ("", "")
            send_desktop_notification("Hi", "Body")
            pm.assert_called_once()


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
            self.assertIn("menu-width", SADEEM_MENU_BOUND_KEYS)
            self.assertIn("menu-height", SADEEM_MENU_BOUND_KEYS)

    def test_live_sadeem_settings_window_bar_and_14_pages(self):
        if not _has_display():
            self.skipTest("No graphical display available in headless test environment")

        Adw.init()
        from app import SIDEBAR_SECTIONS, SadeemSettingsWindow

        total_pages = sum(len(entries) for _g, entries in SIDEBAR_SECTIONS)
        self.assertEqual(len(SIDEBAR_SECTIONS), 4)
        self.assertEqual(total_pages, 14)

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
            win = SadeemSettingsWindow(app, initial_tab="appearance")
            try:
                self.assertEqual(len(win._nav_rows), 14)
                win.set_active_tab("menu")
                self.assertEqual(win._desktop_page._stack.get_visible_child_name(), "menu")
                win.set_active_tab("desktop")
                self.assertEqual(win._desktop_page._stack.get_visible_child_name(), "windows")
                win.set_active_tab("privacy")

                # Sidebar instant search test
                win._search_entry.set_text("rollback")
                self.assertTrue(win._nav_rows["system"].get_visible())
                self.assertFalse(win._nav_rows["bluetooth"].get_visible())
                win._search_entry.set_text("")

                # Bar bindings fixture test
                win.build_bar_page(settings=gs)
                w = win._bar_widgets
                self.assertFalse(w["corner-radius-custom-row"].get_visible())
                w["corner-radius-preset"].set_selected(3)
                self.assertEqual(gs.get_string("corner-radius-preset"), "custom")
                self.assertTrue(w["corner-radius-custom-row"].get_visible())
                w["layout-mode"].set_selected(2)
                self.assertFalse(w["position"].get_sensitive())
                w["reset-btn"].emit("clicked")
                self.assertEqual(gs.get_string("layout-mode"), "islands")
            finally:
                win._signals.cleanup()
                win.destroy()


if __name__ == "__main__":
    unittest.main()
