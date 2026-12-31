# -*- coding: utf-8 -*-
"""Main GTK4 / Libadwaita application shell for Sadeem Settings (org.sadeem.System)."""

from __future__ import annotations

import os
import shutil
import subprocess
import sys
from typing import Any, Callable, Optional

import gi

gi.require_version("Gtk", "4.0")
gi.require_version("Adw", "1")
from gi.repository import Adw, Gdk, Gio, GLib, Gtk

from backends.theme_backend import PRESET_HEXES
from i18n import is_rtl, t
from pages.apps_page import AppsPage
from pages.appearance_page import AppearancePage
from pages.bluetooth_page import BluetoothPage
from pages.desktop_page import build_bar_page, build_menu_page, build_windows_page
from pages.devices_page import DevicesPage
from pages.display_page import DisplayPage
from pages.language_page import LanguagePage
from pages.network_page import NetworkPage
from pages.power_page import PowerPage
from pages.privacy_page import PrivacyPage
from pages.sound_page import SoundPage
from pages.system_page import AboutPage, SystemPage
from utils import (
    SignalRegistry,
    open_sadeem_store,
    parse_cli_details,
    parse_cli_subtab,
    safe_icon,
    setup_icon_theme,
    shutdown_bg_executor,
)

APP_ID = "org.sadeem.System"


def _build_base_css() -> str:
    css = """
    .sadeem-gradient-badge {
        background: linear-gradient(135deg, #7a1c33 0%, #115e59 100%);
        border: 2px solid rgba(203, 213, 225, 0.45);
        border-radius: 9999px;
        box-shadow: 0 4px 12px rgba(0, 0, 0, 0.22);
    }
    .sadeem-gradient-badge image {
        color: #ffffff;
    }
    .sadeem-header-title {
        font-size: 21px;
        font-weight: 800;
    }
    .sadeem-header-subtitle {
        font-size: 13px;
        opacity: 0.82;
    }
    .sadeem-sidebar-group {
        font-size: 11px;
        font-weight: 700;
        opacity: 0.65;
        padding: 10px 14px 4px 14px;
    }
    .sadeem-pill-badge {
        border-radius: 9999px;
        padding: 3px 10px;
        font-size: 11px;
        font-weight: 700;
        background-color: rgba(122, 28, 51, 0.16);
        color: #c24162;
    }
    .color-circle {
        min-width: 30px;
        min-height: 30px;
        border-radius: 9999px;
        padding: 0;
        margin: 2px 3px;
        border: 1.5px solid alpha(currentColor, 0.18);
        transition: transform 120ms ease, box-shadow 120ms ease;
    }
    .color-circle:hover {
        transform: scale(1.09);
    }
    .color-circle.selected {
        border: 2px solid @window_bg_color;
        box-shadow: 0 0 0 2px alpha(currentColor, 0.75);
    }
    .sadeem-color-picker button {
        min-width: 30px;
        min-height: 30px;
        padding: 3px;
        border-radius: 9999px;
    }
    .check-icon {
        color: #ffffff;
        -gtk-icon-size: 14px;
    }
    .sadeem-segmented-bar {
        background-color: rgba(128, 128, 128, 0.14);
        border: 1px solid rgba(128, 128, 128, 0.18);
        border-radius: 10px;
        padding: 3px;
    }
    .sadeem-segmented-bar toggle {
        border-radius: 8px;
        padding: 6px 14px;
        font-weight: 600;
        color: @window_fg_color;
        background-color: transparent;
        border: none;
        box-shadow: none;
    }
    .sadeem-segmented-bar toggle:checked {
        background-color: alpha(currentColor, 0.16);
        color: @window_fg_color;
        box-shadow: 0 1px 2px rgba(0, 0, 0, 0.18);
    }
    .sadeem-wall-thumb {
        border-radius: 10px;
        padding: 3px;
        border: 1px solid alpha(currentColor, 0.16);
    }
    .sadeem-wall-thumb:hover {
        border-color: alpha(currentColor, 0.45);
    }
    .sadeem-visual-card {
        border-radius: 10px;
        padding: 8px 10px;
        border: 1px solid alpha(currentColor, 0.10);
        background-color: alpha(currentColor, 0.04);
        transition: background-color 140ms ease, border-color 140ms ease;
    }
    .sadeem-visual-card:hover {
        background-color: alpha(currentColor, 0.08);
        border-color: alpha(currentColor, 0.24);
    }
    .sadeem-visual-card.selected {
        border: 1.5px solid alpha(currentColor, 0.48);
        background-color: alpha(currentColor, 0.13);
    }
    .sadeem-battery-bar trough {
        min-height: 10px;
        border-radius: 9999px;
        background-color: alpha(currentColor, 0.16);
    }
    .sadeem-battery-bar progress {
        min-height: 10px;
        border-radius: 9999px;
        background-color: #2ec27e;
    }
    """
    for i, hex_code in enumerate(PRESET_HEXES):
        css += f"""
        .preset-color-{i} {{
            background-color: {hex_code};
            background-image: none;
        }}
        .preset-color-{i}:hover {{
            background-color: {hex_code};
        }}
        """
    return css


SIDEBAR_SECTIONS: list[tuple[str, list[dict[str, Any]]]] = [
    (
        "nav_group_connectivity",
        [
            {
                "id": "network",
                "title_key": "nav_network",
                "desc_key": "nav_network_desc",
                "icons": ["network-wireless-symbolic", "network-workgroup-symbolic"],
                "keywords": "network wifi internet ethernet vpn proxy dns hotspot شبكة واي فاي إنترنت سلكية",
            },
            {
                "id": "bluetooth",
                "title_key": "nav_bluetooth",
                "desc_key": "nav_bluetooth_desc",
                "icons": ["bluetooth-active-symbolic", "bluetooth-symbolic"],
                "keywords": "bluetooth wireless audio devices pair بلوتوث لاسلكي سماعات اقتران",
            },
        ],
    ),
    (
        "nav_group_personalization",
        [
            {
                "id": "appearance",
                "title_key": "nav_appearance",
                "desc_key": "nav_appearance_desc",
                "icons": ["preferences-desktop-appearance-symbolic", "preferences-desktop-theme-symbolic"],
                "keywords": "appearance theme dark light accent color wallpaper icon cursor shell gtk font scale lock clock مظهر داكن فاتح ألوان تمييز خلفية خلفيات أيقونات مؤشر خطوط قفل ساعة",
            },
            {
                "id": "desktop",
                "title_key": "nav_desktop",
                "desc_key": "nav_desktop_desc",
                "icons": ["preferences-system-windows-symbolic", "view-grid-symbolic"],
                "keywords": "desktop windows multitasking titlebar minimize maximize workspaces hot corner tiling نوافذ شريط عنوان تصغير تكبير ركن فعال تبليط مساحات عمل تعدد مهام",
            },
            {
                "id": "bar",
                "title_key": "nav_bar",
                "desc_key": "nav_bar_desc",
                "icons": ["view-continuous-symbolic", "preferences-desktop-display-symbolic"],
                "keywords": "bar dock panel archipelago islands transparency indicator شريط مهام حوض أرخبيل جزر عائمة شفافية مؤشر",
            },
            {
                "id": "menu",
                "title_key": "nav_menu",
                "desc_key": "nav_menu_desc",
                "icons": ["view-app-grid-symbolic", "start-here-symbolic"],
                "keywords": "menu launcher super width height smart groups recent most used قائمة سديم أبعاد عرض ارتفاع مجموعات ذكية",
            },
        ],
    ),
    (
        "nav_group_hardware",
        [
            {
                "id": "displays",
                "title_key": "nav_displays",
                "desc_key": "nav_displays_desc",
                "icons": ["video-display-symbolic", "preferences-desktop-display-symbolic"],
                "keywords": "display monitor resolution scale refresh night light شاشات عرض دقة تحجيم معدل تحديث إضاءة ليلية",
            },
            {
                "id": "sound",
                "title_key": "nav_sound",
                "desc_key": "nav_sound_desc",
                "icons": ["audio-speakers-symbolic", "audio-volume-high-symbolic"],
                "keywords": "sound audio speaker microphone volume alerts balance over-amplification صوت سماعات ميكروفون تنبيهات",
            },
            {
                "id": "power",
                "title_key": "nav_power",
                "desc_key": "nav_power_desc",
                "icons": ["battery-good-symbolic", "system-shutdown-symbolic"],
                "keywords": "power battery suspend balanced performance health cycles طاقة بطارية توفير أداء",
            },
            {
                "id": "devices",
                "title_key": "nav_devices",
                "desc_key": "nav_devices_desc",
                "icons": ["input-mouse-symbolic", "preferences-desktop-accessibility-symbolic"],
                "keywords": "mouse touchpad printers devices test accessibility high contrast reduced motion screen reader large text magnifier فأرة لوحة لمس طابعات أجهزة إمكانية الوصول تباين عالٍ تقليل الحركة قارئ الشاشة تكبير النص",
            },
        ],
    ),
    (
        "nav_group_system",
        [
            {
                "id": "language",
                "title_key": "nav_language",
                "desc_key": "nav_language_desc",
                "icons": ["preferences-desktop-locale-symbolic", "globe-symbolic"],
                "keywords": "language region locale calendar date time timezone clock keyboard shortcuts input sources compose لغة تقويم تاريخ وقت منطقة زمنية لوحة مفاتيح اختصارات",
            },
            {
                "id": "apps",
                "title_key": "nav_apps",
                "desc_key": "nav_apps_desc",
                "icons": ["application-x-executable-symbolic", "applications-other-symbolic"],
                "keywords": "apps installed default browser autostart startup notifications dnd flatpak permissions تطبيقات مثبّتة افتراضية بدء تشغيل تنبيهات إشعارات عدم الإزعاج صلاحيات",
            },
            {
                "id": "privacy",
                "title_key": "nav_privacy",
                "desc_key": "nav_privacy_desc",
                "icons": ["security-high-symbolic", "preferences-system-privacy-symbolic"],
                "keywords": "privacy security screen lock idle delay location camera mic history trash secure boot search wellbeing screen time break reminders خصوصية أمان قفل شاشة موقع كاميرا ميكروفون تاريخ مهملات إقلاع آمن بحث رفاهية وقت الشاشة تنبيهات الراحة",
            },
            {
                "id": "system",
                "title_key": "nav_system",
                "desc_key": "nav_system_desc",
                "icons": ["system-users-symbolic", "avatar-default-symbolic"],
                "keywords": "users accounts avatar password automatic login administrator ssh rdp remote desktop online accounts مستخدمون حسابات صورة كلمة مرور ولوج تلقائي دخول بعيد سطح مكتب سحابية",
            },
            {
                "id": "about",
                "title_key": "nav_about",
                "desc_key": "nav_about_desc",
                "icons": ["help-about-symbolic", "dialog-information-symbolic"],
                "keywords": "about sadeem device hostname specs cpu gpu nvidia ram zram disk kernel gnome recovery rollback pin ostree عن سديم مواصفات جهاز معالج رسوميات ذاكرة قرص نواة تعافي ذري تراجع تثبيت",
            },
        ],
    ),
]


class SadeemSettingsWindow(Adw.ApplicationWindow):
    """Unified Sadeem Settings window with lazy-loaded pages and instant sidebar search."""

    def __init__(
        self,
        app: Adw.Application,
        initial_tab: str = "appearance",
        store_redirect: Optional[str] = None,
        initial_subtab: Optional[str] = None,
    ) -> None:
        super().__init__(application=app, title=t("app_title"))
        self._ui_direction = Gtk.Widget.get_default_direction()
        self.set_direction(Gtk.TextDirection.LTR)
        self.set_default_size(1160, 760)
        self.set_size_request(360, 480)

        self._signals = SignalRegistry()
        self._bar_widgets: dict[str, Any] = {}
        self._base_css_provider: Optional[Gtk.CssProvider] = None
        self._live_css_provider: Optional[Gtk.CssProvider] = None
        self._setup_css()

        self._nav_rows: dict[str, Gtk.ListBoxRow] = {}
        self._group_header_rows: list[tuple[Gtk.ListBoxRow, list[dict[str, Any]]]] = []
        self._page_meta: dict[str, dict[str, Any]] = {}
        self._page_factories: dict[str, Callable[[], Gtk.Widget]] = {}
        self._built_pages: dict[str, Gtk.Widget] = {}

        self._toast_overlay = Adw.ToastOverlay()
        self._toast_overlay.set_direction(self._ui_direction)
        self.set_content(self._toast_overlay)

        self._split = Adw.NavigationSplitView()
        self._split.set_min_sidebar_width(240)
        self._split.set_max_sidebar_width(300)
        self._toast_overlay.set_child(self._split)
        if hasattr(Adw, "Breakpoint"):
            bp = Adw.Breakpoint.new(Adw.BreakpointCondition.parse("max-width: 720sp"))
            bp.add_setter(self._split, "collapsed", True)
            self.add_breakpoint(bp)

        sc = Gtk.ShortcutController()
        sc.set_scope(Gtk.ShortcutScope.MANAGED)
        for accel in ("<Control>q", "<Control>w"):
            sc.add_shortcut(
                Gtk.Shortcut.new(
                    Gtk.ShortcutTrigger.parse_string(accel),
                    Gtk.CallbackAction.new(lambda *_a: (self.close(), True)[1]),
                )
            )
        self.add_controller(sc)

        self._build_sidebar()
        self._build_content()

        if store_redirect in ("updates", "drivers"):
            self._show_store_redirect_banner(store_redirect)

        self.set_active_tab(initial_tab, subtab=initial_subtab)
        self.connect("close-request", self._on_close_request)
        self.connect("destroy", self._on_window_destroy)

    def _setup_css(self) -> None:
        display = Gdk.Display.get_default()
        if display is None:
            return
        self._base_css_provider = Gtk.CssProvider()
        self._base_css_provider.load_from_string(_build_base_css())
        Gtk.StyleContext.add_provider_for_display(
            display,
            self._base_css_provider,
            Gtk.STYLE_PROVIDER_PRIORITY_APPLICATION,
        )
        self._live_css_provider = Gtk.CssProvider()
        Gtk.StyleContext.add_provider_for_display(
            display,
            self._live_css_provider,
            Gtk.STYLE_PROVIDER_PRIORITY_APPLICATION + 200,
        )
        sm = Adw.StyleManager.get_default()
        if sm is not None:
            self._signals.connect(sm, "notify::dark", lambda *_a: self._refresh_theme_css())
        self._refresh_theme_css()

    def _refresh_theme_css(self) -> None:
        if self._live_css_provider is None:
            return
        sm = Adw.StyleManager.get_default()
        is_dark = bool(sm.get_dark()) if sm is not None else False
        border_col = "rgba(255, 255, 255, 0.44)" if is_dark else "rgba(0, 0, 0, 0.40)"
        bg_col = "rgba(255, 255, 255, 0.12)" if is_dark else "rgba(0, 0, 0, 0.08)"
        self._live_css_provider.load_from_string(
            f".sadeem-visual-card.selected {{ border: 1.5px solid {border_col}; background-color: {bg_col}; }}"
        )

    def _on_close_request(self, *_args: Any) -> bool:
        self._signals.cleanup()
        return False

    def _on_window_destroy(self, *_args: Any) -> None:
        self._signals.cleanup()

    def show_toast(self, message: str) -> None:
        self._toast_overlay.add_toast(Adw.Toast.new(message))

    def _build_sidebar(self) -> None:
        sb_toolbar = Adw.ToolbarView()
        sb_header = Adw.HeaderBar()
        sb_header.set_title_widget(Adw.WindowTitle(title=t("app_title"), subtitle=""))
        sb_toolbar.add_top_bar(sb_header)

        sb_box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=8)

        search_entry = Gtk.SearchEntry()
        search_entry.set_placeholder_text(t("search_placeholder"))
        search_entry.set_margin_top(6)
        search_entry.set_margin_start(10)
        search_entry.set_margin_end(10)
        search_entry.connect("notify::text", self._on_sidebar_search_changed)
        sb_box.append(search_entry)
        self._search_entry = search_entry

        self._sidebar_list = Gtk.ListBox()
        self._sidebar_list.add_css_class("navigation-sidebar")
        self._sidebar_list.set_selection_mode(Gtk.SelectionMode.SINGLE)
        self._sidebar_list.connect("row-selected", self._on_nav_row_selected)

        for grp_key, entries in SIDEBAR_SECTIONS:
            hdr_row = Gtk.ListBoxRow()
            hdr_row.set_selectable(False)
            hdr_row.set_activatable(False)
            hdr_lbl = Gtk.Label(label=t(grp_key), xalign=0)
            hdr_lbl.add_css_class("sadeem-sidebar-group")
            hdr_row.set_child(hdr_lbl)
            self._sidebar_list.append(hdr_row)
            self._group_header_rows.append((hdr_row, entries))

            for entry in entries:
                pid = entry["id"]
                self._page_meta[pid] = entry
                row = Gtk.ListBoxRow()
                row._page_id = pid  # type: ignore[attr-defined]
                box = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=10)
                box.set_margin_top(8)
                box.set_margin_bottom(8)
                box.set_margin_start(10)
                box.set_margin_end(10)
                box.append(Gtk.Image.new_from_icon_name(safe_icon(entry["icons"])))
                lbl = Gtk.Label(label=t(entry["title_key"]), xalign=0)
                lbl.set_hexpand(True)
                box.append(lbl)
                row.set_child(box)
                self._sidebar_list.append(row)
                self._nav_rows[pid] = row

        sb_scroll = Gtk.ScrolledWindow()
        sb_scroll.set_vexpand(True)
        sb_scroll.set_child(self._sidebar_list)
        sb_box.append(sb_scroll)
        sb_toolbar.set_content(sb_box)

        sb_page = Adw.NavigationPage(title=t("app_title"), child=sb_toolbar)
        self._split.set_sidebar(sb_page)

    def _build_content(self) -> None:
        content_toolbar = Adw.ToolbarView()
        self._content_header = Adw.HeaderBar()
        self._content_title = Adw.WindowTitle(title=t("app_title"), subtitle="")
        self._content_header.set_title_widget(self._content_title)
        content_toolbar.add_top_bar(self._content_header)

        content_vbox = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=0)

        self._redirect_banner = Adw.Banner()
        self._redirect_banner.set_button_label(t("btn_open_store"))
        self._redirect_banner.set_revealed(False)
        self._redirect_target_store = "updates"
        self._redirect_banner.connect("button-clicked", lambda _b: open_sadeem_store(self._redirect_target_store))
        content_vbox.append(self._redirect_banner)

        self._content_stack = Adw.ViewStack()
        self._content_stack.set_vexpand(True)
        content_vbox.append(self._content_stack)
        content_toolbar.set_content(content_vbox)

        def _make_bar() -> Gtk.Widget:
            bar_page, self._bar_widgets = build_bar_page(signals=self._signals, on_toast=self.show_toast)
            return bar_page

        # Register lazy factories for all 15 pages — built ONLY on first visit!
        self._page_factories = {
            "network": lambda: NetworkPage(signals=self._signals, parent_window=self, on_toast=self.show_toast),
            "bluetooth": lambda: BluetoothPage(
                signals=self._signals,
                parent_window=self,
                on_toast=self.show_toast,
                on_open_sound=lambda: self.set_active_tab("sound"),
            ),
            "appearance": lambda: AppearancePage(
                signals=self._signals,
                live_css_provider=self._live_css_provider,
                on_toast=self.show_toast,
                parent_window=self,
            ),
            "desktop": lambda: build_windows_page(signals=self._signals),
            "bar": _make_bar,
            "menu": lambda: build_menu_page(signals=self._signals, parent_window=self, on_toast=self.show_toast),
            "displays": lambda: DisplayPage(signals=self._signals, on_toast=self.show_toast),
            "sound": lambda: SoundPage(signals=self._signals, on_toast=self.show_toast),
            "power": lambda: PowerPage(signals=self._signals, on_toast=self.show_toast),
            "devices": lambda: DevicesPage(signals=self._signals, parent_window=self, on_toast=self.show_toast),
            "language": lambda: LanguagePage(signals=self._signals, parent_window=self, on_toast=self.show_toast),
            "apps": lambda: AppsPage(signals=self._signals, parent_window=self, on_toast=self.show_toast),
            "privacy": lambda: PrivacyPage(signals=self._signals, parent_window=self, on_toast=self.show_toast),
            "system": lambda: SystemPage(signals=self._signals, parent_window=self, on_toast=self.show_toast),
            "about": lambda: AboutPage(parent_window=self, on_toast=self.show_toast),
        }

        content_page = Adw.NavigationPage(title=t("app_title"), child=content_toolbar)
        self._split.set_content(content_page)

    def _ensure_page(self, pid: str) -> Optional[Gtk.Widget]:
        if pid in self._built_pages:
            return self._built_pages[pid]
        factory = self._page_factories.get(pid)
        if factory is None:
            return None
        widget = factory()
        self._built_pages[pid] = widget
        self._content_stack.add_named(widget, pid)
        return widget

    @property
    def _appearance_page(self) -> Any:
        return self._ensure_page("appearance")

    @property
    def _devices_page(self) -> Any:
        return self._ensure_page("devices")

    @property
    def _privacy_page(self) -> Any:
        return self._ensure_page("privacy")

    @property
    def _language_page(self) -> Any:
        return self._ensure_page("language")

    def _show_store_redirect_banner(self, store_tab: str) -> None:
        self._redirect_target_store = store_tab
        msg_key = "store_redirect_drivers" if store_tab == "drivers" else "store_redirect_updates"
        self._redirect_banner.set_title(f"{t('store_redirect_title')} — {t(msg_key)}")
        self._redirect_banner.set_revealed(True)

    def _on_sidebar_search_changed(self, entry: Gtk.SearchEntry, *_args: Any) -> None:
        q = (entry.get_text() or "").strip().lower()
        for hdr_row, entries in self._group_header_rows:
            any_visible = False
            for item in entries:
                pid = item["id"]
                row = self._nav_rows[pid]
                haystack = " ".join([
                    t(item["title_key"]),
                    t(item["desc_key"]),
                    item.get("keywords", ""),
                    pid,
                ]).lower()
                matched = (not q) or (q in haystack)
                row.set_visible(matched)
                if matched:
                    any_visible = True
            hdr_row.set_visible(any_visible)

    def _on_nav_row_selected(self, _lb: Gtk.ListBox, row: Optional[Gtk.ListBoxRow]) -> None:
        if row is None:
            return
        pid = getattr(row, "_page_id", None)
        if pid:
            self._activate_page(pid)

    def _activate_page(self, pid: str) -> None:
        if pid in self._page_meta:
            self._ensure_page(pid)
            self._content_stack.set_visible_child_name(pid)
        meta = self._page_meta.get(pid)
        if meta:
            self._content_title.set_title(t(meta["title_key"]))
            self._content_title.set_subtitle(t(meta["desc_key"]))

    def set_active_tab(self, tab_name: str, subtab: Optional[str] = None) -> None:
        """Select a tab programmatically (handles legacy aliases like 'colors' and optional subtabs)."""
        norm = "appearance" if tab_name == "colors" else tab_name
        if norm not in self._nav_rows:
            norm = "appearance"
        row = self._nav_rows[norm]
        if self._sidebar_list.get_selected_row() is not row:
            self._sidebar_list.select_row(row)
        self._activate_page(norm)
        if subtab:
            page_widget = self._built_pages.get(norm)
            selector = getattr(page_widget, "_select_subtab", None)
            if callable(selector):
                selector(subtab)

    # Helpers preserved for direct unit testing of Bar/Menu pages with test schemas
    def build_bar_page(self, settings: Any = None) -> Gtk.Widget:
        page, widgets = build_bar_page(settings=settings, signals=self._signals, on_toast=self.show_toast)
        self._bar_widgets = widgets
        return page

    def build_menu_page(self, settings: Any = None) -> Gtk.Widget:
        return build_menu_page(settings=settings, signals=self._signals, parent_window=self, on_toast=self.show_toast)


# Alias for seamless compatibility with any external code/tests expecting SadeemSystemWindow
SadeemSystemWindow = SadeemSettingsWindow


class SadeemSettingsApp(Adw.Application):
    """Application entrypoint managing CLI arguments and single-instance window activation."""

    def __init__(self) -> None:
        super().__init__(
            application_id=APP_ID,
            flags=Gio.ApplicationFlags.HANDLES_COMMAND_LINE,
        )
        self.window: Optional[SadeemSettingsWindow] = None

    def do_startup(self) -> None:
        Adw.Application.do_startup(self)
        sc_act = Gio.SimpleAction.new("shortcuts", None)
        sc_act.connect("activate", self._on_shortcuts)
        self.add_action(sc_act)
        self.set_accels_for_action("app.shortcuts", ["F1", "<Primary>question"])

        about_act = Gio.SimpleAction.new("about", None)
        about_act.connect("activate", self._on_about)
        self.add_action(about_act)

    def _on_about(self, *_args: Any) -> None:
        dlg = Adw.AboutDialog(
            application_name=t("app_title"),
            application_icon=APP_ID,
            version="2.1.11",
            developer_name="Sadeem OS",
            website="https://github.com/saifdiv432/sadeem-system",
        )
        dlg.present(self.get_active_window())

    def _on_shortcuts(self, *_args: Any) -> None:
        win = Gtk.ShortcutsWindow(transient_for=self.get_active_window(), modal=True)
        sec = Gtk.ShortcutsSection(visible=True)
        grp = Gtk.ShortcutsGroup(title=t("app_title"), visible=True)
        for accel, lbl in [
            ("F1", t("app_title")),
            ("<Primary>q", "Quit"),
            ("<Primary>w", "Close"),
        ]:
            grp.append(Gtk.ShortcutsShortcut(accelerator=accel, title=lbl, visible=True))
        sec.append(grp)
        win.add_section(sec)
        win.present()

    def do_command_line(self, command_line: Gio.ApplicationCommandLine) -> int:
        args = command_line.get_arguments()
        tab, redirect_store, autostart = parse_cli_details(args)
        subtab = parse_cli_subtab(args)

        if autostart:
            return 0

        # If updates or drivers was requested via CLI, open Sadeem Store automatically
        if redirect_store in ("updates", "drivers"):
            opened = open_sadeem_store(redirect_store)
            if opened and self.window is None:
                # Store opened cleanly on cold CLI launch
                return 0

        setup_icon_theme()
        try:
            GLib.set_application_name(t("app_title"))
            Gtk.Window.set_default_icon_name(APP_ID)
        except Exception:
            pass
        Gtk.Widget.set_default_direction(Gtk.TextDirection.RTL if is_rtl() else Gtk.TextDirection.LTR)

        if not self.window:
            self.window = SadeemSettingsWindow(
                self,
                initial_tab=tab,
                store_redirect=redirect_store,
                initial_subtab=subtab,
            )
        else:
            if redirect_store in ("updates", "drivers"):
                self.window._show_store_redirect_banner(redirect_store)
            else:
                self.window.set_active_tab(tab, subtab=subtab)

        self.window.present()
        return 0

    def do_shutdown(self) -> None:
        if self.window is not None:
            self.window._signals.cleanup()
        shutdown_bg_executor(wait=False)
        Adw.Application.do_shutdown(self)


def redirect_check_background(argv: Optional[list[str]] = None) -> int:
    """Delegate legacy --check-background invocations to sadeem-store, or exit quietly."""
    store_bin = "/usr/bin/sadeem-store" if os.path.isfile("/usr/bin/sadeem-store") else shutil.which("sadeem-store")
    if store_bin:
        try:
            res = subprocess.run(
                [store_bin, "--check-background"],
                stdin=subprocess.DEVNULL,
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
                check=False,
                timeout=120,
            )
            return int(res.returncode)
        except Exception:
            return 0
    return 0


def main(argv: Optional[list[str]] = None) -> int:
    args = list(argv if argv is not None else sys.argv)
    if "--check-background" in args or "--background-update-check" in args:
        return redirect_check_background(args)
    GLib.set_prgname(APP_ID)
    app = SadeemSettingsApp()
    return app.run(args)
