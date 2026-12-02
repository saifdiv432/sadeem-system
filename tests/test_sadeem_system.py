#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
Unit tests for sadeem-system pure helpers and i18n parity:
1. parse_ostree_deployments: booted + rollback, booted + staged (no false rollback),
   single deployment, and malformed/empty JSON handling.
2. find_shadowed_extensions & remove_shadowed_extensions: detection, directory and
   symlink cleanup, preserving non-shadowed user extensions, and blocking path traversal.
3. TRANSLATIONS parity across all 10 supported locales for rollback, extension detector,
   and quick-start/shortcuts guide keys.
"""

import importlib.machinery
import importlib.util
import json
import os
import py_compile
import shutil
import subprocess
import tempfile
import time
import unittest
from types import SimpleNamespace
from unittest import mock
import xml.etree.ElementTree as ET

import gi
gi.require_version("Gio", "2.0")
gi.require_version("GLib", "2.0")
gi.require_version("Gtk", "4.0")
gi.require_version("Adw", "1")
from gi.repository import Adw, Gio, GLib, Gtk

Adw.init()

REPO_ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
SADEEM_SYSTEM_PATH = os.path.join(REPO_ROOT, "usr/bin/sadeem-system")
BAR_FIXTURE_SCHEMA = os.path.join(REPO_ROOT, "tests/fixtures/org.sadeem.bar.gschema.xml")
MENU_FIXTURE_SCHEMA = os.path.join(REPO_ROOT, "tests/fixtures/org.sadeem.menu.gschema.xml")


def load_sadeem_system_module():
    loader = importlib.machinery.SourceFileLoader("sadeem_system_test_mod", SADEEM_SYSTEM_PATH)
    spec = importlib.util.spec_from_loader("sadeem_system_test_mod", loader)
    mod = importlib.util.module_from_spec(spec)
    loader.exec_module(mod)
    return mod


class TestSadeemSystemHelpers(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.mod = load_sadeem_system_module()

    def test_parse_ostree_deployments_booted_and_rollback(self):
        payload = json.dumps({
            "deployments": [
                {
                    "booted": True,
                    "staged": False,
                    "version": "44.20261126.0",
                    "timestamp": 1764115200,
                    "origin": "ostree-image-signed:docker://ghcr.io/sadeem/sadeem:latest",
                },
                {
                    "booted": False,
                    "staged": False,
                    "version": "44.20261120.0",
                    "timestamp": 1763596800,
                    "container-image-reference": "ostree-image-signed:docker://ghcr.io/sadeem/sadeem:prev",
                },
            ]
        })
        parsed = self.mod.parse_ostree_deployments(payload)
        self.assertIsNotNone(parsed["booted"])
        self.assertEqual(parsed["booted"]["version"], "44.20261126.0")
        self.assertEqual(parsed["booted"]["timestamp"], 1764115200)
        self.assertIn("sadeem:latest", parsed["booted"]["origin"])
        self.assertIsNone(parsed["staged"])
        self.assertIsNotNone(parsed["rollback"])
        self.assertEqual(parsed["rollback"]["version"], "44.20261120.0")
        self.assertEqual(parsed["rollback"]["timestamp"], 1763596800)

    def test_parse_ostree_deployments_staged_is_never_rollback(self):
        payload = json.dumps({
            "deployments": [
                {
                    "booted": False,
                    "staged": True,
                    "version": "44.20261127.0",
                    "timestamp": 1764201600,
                    "origin": "ostree-image-signed:docker://ghcr.io/sadeem/sadeem:next",
                },
                {
                    "booted": True,
                    "staged": False,
                    "version": "44.20261126.0",
                    "timestamp": 1764115200,
                    "origin": "ostree-image-signed:docker://ghcr.io/sadeem/sadeem:latest",
                },
            ]
        })
        parsed = self.mod.parse_ostree_deployments(payload)
        self.assertIsNotNone(parsed["booted"])
        self.assertEqual(parsed["booted"]["version"], "44.20261126.0")
        self.assertIsNotNone(parsed["staged"])
        self.assertEqual(parsed["staged"]["version"], "44.20261127.0")
        self.assertIsNone(parsed["rollback"], "Staged deployment must never be mistaken for rollback")

    def test_parse_ostree_deployments_single_and_malformed(self):
        single = json.dumps({
            "deployments": [
                {"booted": True, "staged": False, "version": "44.1", "timestamp": 1700000000}
            ]
        })
        parsed_single = self.mod.parse_ostree_deployments(single)
        self.assertEqual(parsed_single["booted"]["version"], "44.1")
        self.assertIsNone(parsed_single["staged"])
        self.assertIsNone(parsed_single["rollback"])

        for bad in ("", "   ", "{not json", "[]", json.dumps({"deployments": "bad"}), None):
            res = self.mod.parse_ostree_deployments(bad)
            self.assertEqual(res, {"booted": None, "staged": None, "rollback": None})

    def test_find_and_remove_shadowed_extensions_safety(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            user_dir = os.path.join(tmpdir, "user_ext")
            sys_dir = os.path.join(tmpdir, "sys_ext")
            outside_dir = os.path.join(tmpdir, "outside_target")
            os.makedirs(user_dir)
            os.makedirs(sys_dir)
            os.makedirs(outside_dir)

            # System extensions
            os.makedirs(os.path.join(sys_dir, "emoji-copy@felipeftn"))
            os.makedirs(os.path.join(sys_dir, "sadeem-bar@sadeem.os"))
            os.makedirs(os.path.join(sys_dir, "sadeem-menu@sadeem.os"))

            # User extensions:
            # 1) folder shadowing sadeem-bar
            shadow_folder = os.path.join(user_dir, "sadeem-bar@sadeem.os")
            os.makedirs(shadow_folder)
            with open(os.path.join(shadow_folder, "extension.js"), "w", encoding="utf-8") as f:
                f.write("// old local copy")

            # 2) symlink shadowing emoji-copy (pointing outside_dir; unlink must not touch outside_dir!)
            shadow_link = os.path.join(user_dir, "emoji-copy@felipeftn")
            os.symlink(outside_dir, shadow_link)
            outside_marker = os.path.join(outside_dir, "keep.txt")
            with open(outside_marker, "w", encoding="utf-8") as f:
                f.write("keep")

            # 3) user-only extension (not in sys_dir) -> must NEVER be flagged or deleted
            user_only = os.path.join(user_dir, "blur-my-shell@aunetx")
            os.makedirs(user_only)

            conflicts = self.mod.find_shadowed_extensions(user_dir, sys_dir)
            self.assertEqual(
                conflicts,
                ["emoji-copy@felipeftn", "sadeem-bar@sadeem.os"],
            )

            # Attempt to remove valid conflicts + non-system ext + path traversal payloads
            to_remove = conflicts + [
                "blur-my-shell@aunetx",
                "../outside_target",
                "a/b",
                "..",
            ]
            removed, errors = self.mod.remove_shadowed_extensions(to_remove, user_dir, sys_dir)

            self.assertEqual(
                removed,
                ["emoji-copy@felipeftn", "sadeem-bar@sadeem.os"],
            )
            self.assertEqual(len(errors), 4)
            self.assertFalse(os.path.lexists(shadow_folder))
            self.assertFalse(os.path.lexists(shadow_link))
            self.assertTrue(os.path.isfile(outside_marker), "Unlinking symlink must not delete its target")
            self.assertTrue(os.path.isdir(user_only), "Non-shadowed user extension must remain intact")
            self.assertEqual(self.mod.find_shadowed_extensions(user_dir, sys_dir), [])

    def test_translations_complete_for_wave2_keys(self):
        expected_langs = ("ar", "en", "fr", "es", "de", "tr", "ru", "pt", "it", "zh")
        required_prefixes = ("rollback_", "ext_shadow_", "guide_")
        en_dict = self.mod.TRANSLATIONS["en"]
        wave2_keys = {
            k for k in en_dict if k.startswith(required_prefixes)
        } | {"btn_ok"}
        self.assertGreaterEqual(len(wave2_keys), 35)

        for lang in expected_langs:
            self.assertIn(lang, self.mod.TRANSLATIONS)
            loc = self.mod.TRANSLATIONS[lang]
            for key in wave2_keys:
                val = loc.get(key)
                self.assertTrue(
                    isinstance(val, str) and bool(val.strip()),
                    f"Missing or empty translation '{key}' in locale '{lang}'",
                )

    def test_updater_skips_missing_sadeem_box_and_uses_devnull_stdin(self):
        calls = []

        def _podman_missing(cmd, **kwargs):
            calls.append((cmd, kwargs))
            return SimpleNamespace(returncode=1, stdout="", stderr="")

        self.assertFalse(self.mod.sadeem_box_container_exists(runner=_podman_missing))
        self.assertEqual(calls[-1][0], ["podman", "container", "exists", "sadeem-box"])
        self.assertEqual(calls[-1][1].get("stdin"), subprocess.DEVNULL)
        self.assertEqual(calls[-1][1].get("timeout"), 10)

        def _podman_present(cmd, **kwargs):
            calls.append((cmd, kwargs))
            return SimpleNamespace(returncode=0, stdout="", stderr="")

        self.assertTrue(self.mod.sadeem_box_container_exists(runner=_podman_present))

        def _distrobox_fallback_missing(cmd, **kwargs):
            if cmd[0] == "podman":
                raise FileNotFoundError("podman absent")
            calls.append((cmd, kwargs))
            return SimpleNamespace(returncode=0, stdout="ID | NAME | STATUS | IMAGE\n", stderr="")

        self.assertFalse(self.mod.sadeem_box_container_exists(runner=_distrobox_fallback_missing))
        self.assertEqual(calls[-1][0], ["distrobox", "list", "--no-color"])
        self.assertEqual(calls[-1][1].get("stdin"), subprocess.DEVNULL)

        def _distrobox_fallback_present(cmd, **kwargs):
            if cmd[0] == "podman":
                raise FileNotFoundError("podman absent")
            return SimpleNamespace(
                returncode=0,
                stdout="ID | NAME | STATUS | IMAGE\nabc123 | sadeem-box | Up | fedora:43\n",
                stderr="",
            )

        self.assertTrue(self.mod.sadeem_box_container_exists(runner=_distrobox_fallback_present))

        with open(SADEEM_SYSTEM_PATH, "r", encoding="utf-8") as f:
            src = f.read()
        run_cmd_block = src.split("def run_upd_command(", 1)[1].split("def run_updates_thread(", 1)[0]
        self.assertGreaterEqual(run_cmd_block.count("stdin=subprocess.DEVNULL"), 2)
        run_thread_block = src.split("def run_updates_thread(", 1)[1].split("def on_updates_finished(", 1)[0]
        self.assertIn("sadeem_box_container_exists()", run_thread_block)
        self.assertIn("finally:", run_thread_block)
        self.assertIn("on_updates_finished", run_thread_block.split("finally:", 1)[1])

    def test_sadeem_system_bar_page_bindings_and_i18n(self):
        mod = self.mod
        self.assertIn("bar", mod.SADEEM_SYSTEM_VALID_TABS)
        tab, _ = mod.parse_sadeem_system_cli_args(["sadeem-system", "--page=bar"])
        self.assertEqual(tab, "bar")

        expected_langs = ("ar", "en", "fr", "es", "de", "tr", "ru", "pt", "it", "zh")
        en_dict = mod.TRANSLATIONS["en"]
        bar_keys = {k for k in en_dict if k.startswith("bar_")} | {"tab_bar"}
        self.assertGreaterEqual(len(bar_keys), 75)
        for lang in expected_langs:
            loc = mod.TRANSLATIONS[lang]
            for k in bar_keys:
                self.assertTrue(isinstance(loc.get(k), str) and loc[k].strip(), f"Missing {lang}.{k}")
        self.assertEqual(mod.TRANSLATIONS["ar"]["bar_mode_islands"], "أرخبيل")
        self.assertEqual(mod.TRANSLATIONS["en"]["bar_mode_islands"], "Archipelago")

        with tempfile.TemporaryDirectory(prefix="sadeem_bar_ui_") as tmp:
            shutil.copyfile(BAR_FIXTURE_SCHEMA, os.path.join(tmp, "org.sadeem.bar.gschema.xml"))
            comp = subprocess.run(["glib-compile-schemas", "--strict", tmp], capture_output=True, text=True)
            self.assertEqual(comp.returncode, 0, comp.stderr)

            src = Gio.SettingsSchemaSource.new_from_directory(tmp, Gio.SettingsSchemaSource.get_default(), False)
            schema = src.lookup("org.sadeem.bar", True)
            gs = Gio.Settings.new_full(schema, Gio.memory_settings_backend_new(), None)

            app = Adw.Application(
                application_id="org.sadeem.System.TestBarPage",
                flags=Gio.ApplicationFlags.NON_UNIQUE,
            )
            app.register(None)
            win = mod.SadeemSystemWindow(app, initial_tab="updates")
            try:
                page = win.build_bar_page(settings=gs)
                self.assertIsInstance(page, Adw.PreferencesPage)
                w = win._bar_widgets
                self.assertFalse(w["corner-radius-custom-row"].get_visible())
                w["corner-radius-preset"].set_selected(3)
                self.assertEqual(gs.get_string("corner-radius-preset"), "custom")
                self.assertTrue(w["corner-radius-custom-row"].get_visible())
                w["layout-mode"].set_selected(1)
                self.assertEqual(gs.get_string("layout-mode"), "panel")
                w["position"].set_selected(1)
                self.assertEqual(gs.get_string("position"), "top")
                w["layout-mode"].set_selected(2)
                self.assertEqual(gs.get_string("layout-mode"), "dock")
                self.assertFalse(w["position"].get_sensitive())
                w["reset-btn"].emit("clicked")
                self.assertEqual(gs.get_string("layout-mode"), "islands")
                self.assertEqual(gs.get_string("position"), "bottom")
            finally:
                win.destroy()

    def test_sadeem_system_menu_settings_page_and_translations(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            py_compile.compile(SADEEM_SYSTEM_PATH, cfile=os.path.join(tmpdir, "sadeem_system.pyc"), doraise=True)
            dest_xml = os.path.join(tmpdir, "org.sadeem.menu.gschema.xml")
            shutil.copyfile(MENU_FIXTURE_SCHEMA, dest_xml)
            comp = subprocess.run(["glib-compile-schemas", "--strict", tmpdir], capture_output=True, text=True)
            self.assertEqual(comp.returncode, 0, f"Schema compile failed:\n{comp.stderr}")
            schema_src = Gio.SettingsSchemaSource.new_from_directory(tmpdir, None, False)
            schema = schema_src.lookup("org.sadeem.menu", False)
            self.assertIsNotNone(schema)
            schema_keys = set(schema.list_keys())

        with open(SADEEM_SYSTEM_PATH, "r", encoding="utf-8") as f:
            sys_code = f.read()

        self.assertNotIn("tile-columns", sys_code)
        self.assertNotIn("Adw.ViewSwitcher", sys_code)
        self.assertIn("Adw.NavigationSplitView", sys_code)
        self.assertIn("build_menu_page", sys_code)

        mod = self.mod
        self.assertEqual(mod.parse_sadeem_system_cli_args(["sadeem-system", "--page=menu"]), ("menu", False))
        self.assertEqual(mod.parse_sadeem_system_cli_args(["sadeem-system", "--page", "menu"]), ("menu", False))
        self.assertEqual(mod.parse_sadeem_system_cli_args(["sadeem-system", "--tab=menu"]), ("menu", False))
        self.assertIn("menu", mod.SADEEM_SYSTEM_VALID_TABS)

        bound = set(mod.SADEEM_MENU_BOUND_KEYS)
        self.assertTrue(bound.issubset(schema_keys), f"Unknown GSettings keys in sadeem-system: {bound - schema_keys}")
        self.assertIn("menu-opacity", bound)
        self.assertIn("most-used-count", bound)
        self.assertIn("recently-installed-count", bound)

        expected_langs = ("ar", "en", "fr", "es", "de", "tr", "ru", "pt", "it", "zh")
        en_keys = set(mod.TRANSLATIONS["en"].keys())
        menu_keys = {k for k in en_keys if k.startswith("menu_") or k == "tab_menu"}
        self.assertGreaterEqual(len(menu_keys), 40)
        for lang in expected_langs:
            loc = mod.TRANSLATIONS[lang]
            for k in en_keys:
                self.assertTrue(bool(loc.get(k)), f"Missing or empty key '{k}' in locale '{lang}'")

    def test_kde_non_gnome_fallbacks_when_schemas_absent(self):
        with mock.patch.object(Gio.SettingsSchemaSource, "get_default", return_value=None):
            self.assertIsNone(self.mod.open_sadeem_menu_settings())
            self.assertIsNone(self.mod.open_sadeem_bar_settings(schema_dir="/nonexistent-dir"))

    def test_packaging_desktop_polkit_systemd_gpu_db_and_license(self):
        with open(os.path.join(REPO_ROOT, "usr/share/applications/org.sadeem.System.desktop"), "r", encoding="utf-8") as fp:
            desk = fp.read()
        self.assertIn("Exec=/usr/bin/sadeem-system", desk)
        self.assertIn("StartupWMClass=org.sadeem.System", desk)
        self.assertTrue(ET.parse(os.path.join(REPO_ROOT, "usr/share/icons/hicolor/scalable/apps/sadeem-system.svg")).getroot().tag.endswith("svg"))
        self.assertTrue(os.path.exists(os.path.join(REPO_ROOT, "usr/share/icons/hicolor/scalable/apps/org.sadeem.System.svg")))

        with open(os.path.join(REPO_ROOT, "usr/share/sadeem-system/gpu-ids.json"), "r", encoding="utf-8") as fp:
            self.assertIsInstance(json.load(fp), (dict, list))

        for rel in (
            "etc/polkit-1/rules.d/49-sadeem-updater.rules",
            "usr/lib/systemd/user/sadeem-updater-check.service",
            "usr/lib/systemd/user/sadeem-updater-check.timer",
            "usr/lib/systemd/user/timers.target.wants/sadeem-updater-check.timer",
        ):
            self.assertTrue(os.path.exists(os.path.join(REPO_ROOT, rel)), f"Missing {rel}")

        with open(os.path.join(REPO_ROOT, "sadeem-system.spec"), "r", encoding="utf-8") as fp:
            spec = fp.read()
        for tok in ("GPL-3.0-or-later", "BuildArch:      noarch", "49-sadeem-updater.rules", "%license LICENSE"):
            self.assertIn(tok, spec)
        with open(os.path.join(REPO_ROOT, "LICENSE"), "r", encoding="utf-8") as fp:
            self.assertIn("Version 3, 29 June 2007", fp.read())




class TestNetworkRetry(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        bin_file = os.path.join(REPO_ROOT, "usr/bin/sadeem-system")
        loader = importlib.machinery.SourceFileLoader("sadeem_system_retry_mod", bin_file)
        spec = importlib.util.spec_from_loader(loader.name, loader)
        mod = importlib.util.module_from_spec(spec)
        loader.exec_module(mod)
        cls.mod = mod

    def test_transient_network_error_classification(self):
        fn = self.mod.is_transient_network_error
        for sample in (
            'error: Importing: failed to invoke method GetBlob: Get "https://ghcr.io/token": dial tcp 140.82.121.34:443: i/o timeout',
            "Temporary failure in name resolution",
            "TLS handshake timeout",
            "unexpected EOF",
            "connection reset by peer",
            "503 Service Unavailable",
        ):
            self.assertTrue(fn(sample), f"Expected transient network error: {sample}")

        for sample in (
            "",
            None,
            "error: No space left on device",
            "error: Checksum mismatch for object",
            "error: Package foo conflicts with bar",
            "Permission denied",
        ):
            self.assertFalse(fn(sample), f"Should NOT classify as transient network error: {sample!r}")

    def test_network_retry_resumes_and_succeeds(self):
        attempts = []
        waits = []
        responses = [
            (1, 'error: Importing: failed to invoke method GetBlob: dial tcp 140.82.121.34:443: i/o timeout'),
            (1, "error: connection reset by peer"),
            (0, "Staging deployment... done"),
        ]

        def fake_run(attempt):
            attempts.append(attempt)
            return responses[attempt]

        code, out = self.mod.run_command_with_network_retry(
            run_fn=fake_run,
            is_cancelled_fn=lambda: False,
            on_retry_wait=lambda a, m, d: waits.append((a, m, d)),
            wait_fn=lambda _d: True,
            backoff_schedule=(1.0, 2.0, 3.0),
        )
        self.assertEqual(code, 0)
        self.assertIn("Staging deployment", out)
        self.assertEqual(attempts, [0, 1, 2])
        self.assertEqual(waits, [(1, 3, 1.0), (2, 3, 2.0)])

    def test_network_retry_skips_non_network_error(self):
        attempts = []
        code, out = self.mod.run_command_with_network_retry(
            run_fn=lambda a: (attempts.append(a) or 1, "error: No space left on device"),
            is_cancelled_fn=lambda: False,
            wait_fn=lambda _d: self.fail("Should not wait for non-network errors"),
        )
        self.assertEqual(code, 1)
        self.assertEqual(attempts, [0])

    def test_network_retry_stops_immediately_on_cancel(self):
        import threading as _th
        cancel_ev = _th.Event()
        attempts = []

        def fake_wait(_delay):
            cancel_ev.set()
            return self.mod.wait_for_network_recovery(
                cancel_check=cancel_ev.is_set,
                probe_fn=lambda: False,
                backoff_sec=30.0,
                max_wait_sec=300.0,
                cancel_event=cancel_ev,
            )

        t0 = time.monotonic()
        code, _ = self.mod.run_command_with_network_retry(
            run_fn=lambda a: (attempts.append(a) or 1, "dial tcp: i/o timeout"),
            is_cancelled_fn=cancel_ev.is_set,
            wait_fn=fake_wait,
        )
        elapsed = time.monotonic() - t0
        self.assertEqual(code, 1)
        self.assertEqual(attempts, [0])
        self.assertLess(elapsed, 1.0)

    def test_network_retry_translation_parity(self):
        for lang, table in self.mod.TRANSLATIONS.items():
            self.assertIn("status_upd_network_retry", table, f"Missing key in {lang}")
            self.assertIn("{attempt}", table["status_upd_network_retry"])
            self.assertIn("{max_attempts}", table["status_upd_network_retry"])


class TestWave1SecurityAndCorrectness(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        import pathlib

        cls.mod = load_sadeem_system_module()
        cls.repo_root = pathlib.Path(__file__).resolve().parent.parent

    def test_polkit_rule_restricts_to_native_rpm_ostree_actions(self):
        import inspect

        rules_path = self.repo_root / "etc/polkit-1/rules.d/49-sadeem-updater.rules"
        content = rules_path.read_text(encoding="utf-8")
        normalized = " ".join(content.split())
        self.assertNotIn("org.freedesktop.policykit.exec", content)
        self.assertNotIn("/usr/bin/rpm-ostree", content)
        for action_id in (
            "org.projectatomic.rpmostree1.upgrade",
            "org.projectatomic.rpmostree1.cleanup",
            "org.projectatomic.rpmostree1.cancel",
        ):
            self.assertIn(action_id, content)
        self.assertIn('subject.local && subject.active && subject.isInGroup("wheel")', normalized)

        for method_name in ("on_cleanup_cache_clicked", "on_cancel_update_clicked", "run_updates_thread"):
            src = inspect.getsource(getattr(self.mod.SadeemSystemWindow, method_name))
            self.assertNotIn('"pkexec", "rpm-ostree"', src)
            self.assertIn('"rpm-ostree"', src)

        for method_name in ("run_selected_drivers_thread", "run_uninstall_thread", "run_mok_enroll_thread", "run_fw_update_thread"):
            src = inspect.getsource(getattr(self.mod.SadeemSystemWindow, method_name))
            self.assertIn('"pkexec"', src)

    def test_send_desktop_notification_has_no_shell_injection_and_i18n(self):
        import inspect
        import unittest.mock as mock

        src = inspect.getsource(self.mod.send_desktop_notification)
        self.assertNotIn("bash -c", src)
        self.assertNotIn("shell=True", src)

        for lang, table in self.mod.TRANSLATIONS.items():
            self.assertIn("notif_open_updates", table, f"Missing notif_open_updates in {lang}")
            self.assertTrue(str(table["notif_open_updates"]).strip())

        fake_proc = mock.MagicMock()
        fake_proc.communicate.return_value = ("", "")
        with mock.patch.object(self.mod.subprocess, "Popen", return_value=fake_proc) as popen_mock, \
             mock.patch.object(self.mod.threading, "Thread") as thread_mock:
            self.mod.send_desktop_notification("Title $(id)", "Body `uname -a`", urgency="normal")
            popen_mock.assert_called_once()
            cmd = popen_mock.call_args[0][0]
            self.assertEqual(cmd[0], "notify-send")
            self.assertIn(f"default={self.mod.t('notif_open_updates')}", cmd)
            self.assertIn("--", cmd)
            self.assertEqual(cmd[-2:], ["Title $(id)", "Body `uname -a`"])
            thread_mock.assert_called_once()

    def test_booted_deployment_port_ref_and_background_check_guards(self):
        import json
        import subprocess as sp
        import unittest.mock as mock

        status_payload = {
            "deployments": [
                {
                    "booted": False,
                    "staged": True,
                    "container-image-reference": "ostree-image-signed:docker://localhost:5000/sadeem/os:staged",
                    "container-image-reference-digest": "sha256:staged000",
                },
                {
                    "booted": True,
                    "container-image-reference": "ostree-image-signed:docker://localhost:5000/sadeem/os:latest",
                    "container-image-reference-digest": "sha256:booted111",
                },
            ]
        }
        with mock.patch.object(
            self.mod.subprocess,
            "run",
            return_value=sp.CompletedProcess(["rpm-ostree"], 0, stdout=json.dumps(status_payload), stderr=""),
        ):
            digest, ref = self.mod.get_active_deployment_image_info()
            self.assertEqual(digest, "sha256:booted111")
            self.assertEqual(ref, "localhost:5000/sadeem/os:latest")

        index_json = json.dumps({
            "schemaVersion": 2,
            "manifests": [
                {"platform": {"os": "linux", "architecture": "amd64"}, "digest": "sha256:archdigest"}
            ],
        })
        arch_json = json.dumps({
            "layers": [{"digest": "sha256:missinglayer", "size": 1024 * 1024}]
        })
        skopeo_calls = []

        def fake_skopeo(cmd, **_kwargs):
            skopeo_calls.append(cmd)
            if len(skopeo_calls) == 1:
                return sp.CompletedProcess(cmd, 0, stdout=index_json, stderr="")
            return sp.CompletedProcess(cmd, 0, stdout=arch_json, stderr="")

        with mock.patch.object(self.mod.subprocess, "run", side_effect=fake_skopeo), \
             mock.patch.object(self.mod.os.path, "exists", return_value=False):
            mb = self.mod.compute_rpm_ostree_update_size_mb("localhost:5000/sadeem/os:latest", "sha256:old")
            self.assertEqual(mb, 1.0)
            self.assertEqual(
                skopeo_calls[1],
                ["skopeo", "inspect", "--raw", "docker://localhost:5000/sadeem/os@sha256:archdigest"],
            )

        def run_bg_with_rc(ostree_rc):
            recorded_cmds = []

            def fake_run(cmd, **_kwargs):
                recorded_cmds.append(cmd)
                if cmd[:2] == ["rpm-ostree", "upgrade"]:
                    return sp.CompletedProcess(cmd, ostree_rc, stdout="", stderr="")
                return sp.CompletedProcess(cmd, 0, stdout="", stderr="")

            with mock.patch.object(self.mod, "load_updater_config", return_value={"policy": "smart"}), \
                 mock.patch.object(self.mod, "load_updater_state", return_value={"last_full_update": 1e12, "last_reminder_sent": 0.0}), \
                 mock.patch.object(self.mod, "save_updater_state"), \
                 mock.patch.object(self.mod, "time") as time_mock, \
                 mock.patch.object(self.mod, "get_active_deployment_image_info", return_value=("sha256:a", "ghcr.io/x/y:latest")), \
                 mock.patch.object(self.mod, "compute_rpm_ostree_update_size_mb", return_value=10.0), \
                 mock.patch.object(self.mod, "compute_flatpak_update_size_mb", return_value=5.0), \
                 mock.patch.object(self.mod, "is_network_metered", return_value=False), \
                 mock.patch.object(self.mod, "is_battery_low", return_value=False), \
                 mock.patch.object(self.mod, "send_desktop_notification") as notif_mock, \
                 mock.patch.object(self.mod.subprocess, "run", side_effect=fake_run):
                time_mock.time.return_value = 1e12 + 60.0
                self.mod.run_background_update_check()
                return recorded_cmds, notif_mock

        cmds_fail, notif_fail = run_bg_with_rc(1)
        self.assertIn(["flatpak", "update", "-y", "--noninteractive"], cmds_fail)
        notif_fail.assert_not_called()

        cmds_ok, notif_ok = run_bg_with_rc(0)
        self.assertIn(["flatpak", "update", "-y", "--noninteractive"], cmds_ok)
        notif_ok.assert_called_once()

    def test_mok_stdin_and_driver_package_validation(self):
        import inspect
        import unittest.mock as mock

        self.assertEqual(
            self.mod.validate_rpm_package_names(["akmod-nvidia", "xorg-x11-drv-nvidia-cuda"]),
            ["akmod-nvidia", "xorg-x11-drv-nvidia-cuda"],
        )
        for bad in ("--install-from-file=/tmp/evil.rpm", "-y", "pkg;id", "pkg$(whoami)", ""):
            with self.assertRaises(ValueError):
                self.mod.validate_rpm_package_names([bad])

        enroll_click_src = inspect.getsource(self.mod.SadeemSystemWindow.on_enroll_mok_clicked)
        self.assertNotIn(".get_text().strip()", enroll_click_src)

        for mname in ("run_selected_drivers_thread", "run_uninstall_thread"):
            src = inspect.getsource(getattr(self.mod.SadeemSystemWindow, mname))
            self.assertIn("validate_rpm_package_names", src)
            for line in src.splitlines():
                if "rpm-ostree " in line or "akmods --force" in line:
                    self.assertNotIn("|| true", line)

        dummy = mock.MagicMock()
        dummy._set_drv_progress = mock.MagicMock()
        dummy.append_drv_log = mock.MagicMock()
        dummy._finish_drv_operation = mock.MagicMock()

        fake_proc = mock.MagicMock()
        fake_proc.stdin = mock.MagicMock()
        fake_proc.stdout = iter(["ok\n"])
        fake_proc.wait.return_value = 0

        with mock.patch.object(self.mod.subprocess, "Popen", return_value=fake_proc) as popen_mock, \
             mock.patch.object(self.mod.GLib, "idle_add"):
            self.mod.SadeemSystemWindow.run_mok_enroll_thread(dummy, " p@ss word ")
            cmd = popen_mock.call_args[0][0]
            self.assertNotIn("p@ss word", " ".join(str(x) for x in cmd))
            fake_proc.stdin.write.assert_called_once_with(" p@ss word \n p@ss word \n")

    def test_ui_timers_cancel_race_fw_exit2_no_upgrade_and_exact_box(self):
        import inspect
        import types
        import unittest.mock as mock

        dummy = types.SimpleNamespace(
            _stop_upd_timers_sync=mock.MagicMock(),
            drv_pulse_timer=101,
            _drv_busy_poll_id=102,
            _bar_debounce_timers={"btn": 103},
            _menu_settings=None,
            _menu_signal_ids=[],
            _bar_settings=None,
            _bar_signal_ids=[],
        )
        with mock.patch.object(self.mod.GLib, "source_remove") as remove_mock:
            self.mod.SadeemSystemWindow._on_window_destroy(dummy)
            dummy._stop_upd_timers_sync.assert_called_once()
            removed = [call.args[0] for call in remove_mock.call_args_list]
            self.assertEqual(sorted(removed), [101, 102, 103])
            self.assertIsNone(dummy.drv_pulse_timer)
            self.assertIsNone(dummy._drv_busy_poll_id)

        cancel_dummy = types.SimpleNamespace(
            is_updating=True,
            _update_cancelled=False,
            _update_cancel_event=mock.MagicMock(),
            btn_cancel_update=mock.MagicMock(),
            upd_status_label=mock.MagicMock(),
            append_upd_log=mock.MagicMock(),
            _current_update_proc=mock.MagicMock(args=["rpm-ostree", "upgrade"]),
        )
        with mock.patch.object(self.mod.threading, "Thread") as thread_mock:
            self.mod.SadeemSystemWindow.on_cancel_update_clicked(cancel_dummy, None)
            self.assertTrue(cancel_dummy.is_updating)
            self.assertTrue(cancel_dummy._update_cancelled)
            cancel_dummy.btn_cancel_update.set_sensitive.assert_called_once_with(False)
            thread_mock.assert_called_once()

        fw_dummy = types.SimpleNamespace(
            _set_drv_progress=mock.MagicMock(),
            append_drv_log=mock.MagicMock(),
            _finish_drv_operation=mock.MagicMock(),
        )
        fw_proc = mock.MagicMock()
        fw_proc.stdout = iter(["Devices are up to date\n"])
        fw_proc.wait.return_value = 2
        with mock.patch.object(self.mod.subprocess, "Popen", return_value=fw_proc), \
             mock.patch.object(self.mod.GLib, "idle_add") as idle_mock:
            self.mod.SadeemSystemWindow.run_fw_update_thread(fw_dummy)
            idle_mock.assert_any_call(fw_dummy._finish_drv_operation, 0, self.mod.t("status_all_updated"), False)

        upd_dummy = types.SimpleNamespace(
            _current_update_proc=None,
            _update_cancelled=False,
            _upd_current_frac=0.05,
            start_upd_checking_progression=mock.MagicMock(),
            start_upd_downloading_progression=mock.MagicMock(),
            start_upd_staging_progression=mock.MagicMock(),
            start_upd_pulse=mock.MagicMock(),
            stop_upd_pulse=mock.MagicMock(),
            stop_all_upd_timers=mock.MagicMock(),
            update_upd_progress=mock.MagicMock(),
            _set_upd_status_text=mock.MagicMock(),
            append_upd_log=mock.MagicMock(),
        )

        def fake_upd_popen(cmd, **kwargs):
            os.write(kwargs["stdout"], b"No upgrade available.\n")
            p = mock.MagicMock()
            p.args = cmd
            p.returncode = 0
            p.wait.return_value = 0
            p.poll.return_value = 0
            return p

        with mock.patch.object(self.mod.subprocess, "Popen", side_effect=fake_upd_popen), \
             mock.patch.object(self.mod.GLib, "idle_add"):
            rc, out = self.mod.SadeemSystemWindow.run_upd_command(upd_dummy, ["rpm-ostree", "upgrade"], "System", 0, 1)
            self.assertEqual(rc, 0)
            self.assertIn("No upgrade available.", out)
            upd_dummy.update_upd_progress.assert_any_call(1.0, text=self.mod.t("status_upd_complete"))
            upd_dummy._set_upd_status_text.assert_called_with(self.mod.t("status_upd_complete"))
            for call in upd_dummy._set_upd_status_text.call_args_list:
                self.assertNotEqual(call.args[0], self.mod.t("status_sys_ready_reboot"))

        box_src = inspect.getsource(self.mod.SadeemSystemWindow.check_box_availability)
        self.assertIn("sadeem_box_container_exists()", box_src)


if __name__ == "__main__":
    unittest.main()
