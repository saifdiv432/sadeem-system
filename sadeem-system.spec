Name:           sadeem-system
Version:        %{?pkg_version}%{!?pkg_version:2.1.10}
Release:        1
Summary:        Sadeem Settings — Unified Control Center for Sadeem OS (GTK4 + Libadwaita)
License:        GPL-3.0-or-later
URL:            https://github.com/saifdiv432/sadeem-system
Source0:        %{name}-%{version}.tar.gz
BuildArch:      noarch

Requires:       python3
Requires:       python3-gobject
Requires:       python3-cairo
Requires:       glib2
Requires:       gtk4
Requires:       libadwaita
Requires:       NetworkManager
Requires:       polkit
Requires:       systemd
Requires:       pciutils
Requires:       hicolor-icon-theme
Requires:       fontconfig
Recommends:     bluez
Recommends:     rpm-ostree
Recommends:     ostree
Recommends:     flatpak
Recommends:     distrobox
Recommends:     podman

%description
Sadeem Settings (إعدادات سديم, packaged as sadeem-system / org.sadeem.System)
is the modular GTK4 + Libadwaita settings center for Sadeem OS (Fedora 45 /
GNOME 51.1 / Wayland), providing full appearance personalization, unified
Sadeem Bar/Menu/Window management, autostart & Flatpak permissions, privacy &
security controls, hardware info, and rpm-ostree atomic recovery.

%prep
%setup -q

%build
# Pure modular Python + GTK4/Libadwaita UI; no native compilation required.

%install
install -D -m 0755 usr/bin/sadeem-system %{buildroot}%{_bindir}/sadeem-system
install -d -m 0755 %{buildroot}%{_datadir}/sadeem-system
cp -a usr/share/sadeem-system/* %{buildroot}%{_datadir}/sadeem-system/
find %{buildroot}%{_datadir}/sadeem-system -name '__pycache__' -exec rm -rf {} +

install -D -m 0644 usr/share/applications/org.sadeem.System.desktop %{buildroot}%{_datadir}/applications/org.sadeem.System.desktop
install -D -m 0644 usr/share/icons/hicolor/scalable/apps/sadeem-system.svg %{buildroot}%{_datadir}/icons/hicolor/scalable/apps/sadeem-system.svg
ln -sfn sadeem-system.svg %{buildroot}%{_datadir}/icons/hicolor/scalable/apps/org.sadeem.System.svg

%post
gtk-update-icon-cache -f -t %{_datadir}/icons/hicolor >/dev/null 2>&1 || :

%postun
gtk-update-icon-cache -f -t %{_datadir}/icons/hicolor >/dev/null 2>&1 || :

%files
%license LICENSE
%doc README.md
%attr(0755,root,root) %{_bindir}/sadeem-system
%{_datadir}/applications/org.sadeem.System.desktop
%{_datadir}/icons/hicolor/scalable/apps/sadeem-system.svg
%{_datadir}/icons/hicolor/scalable/apps/org.sadeem.System.svg
%{_datadir}/sadeem-system/

%changelog
* Sun Dec 27 2026 Sadeem OS <saifdiv432@users.noreply.github.com> - 2.1.9-1
- Show a clear Libadwaita Log Out Required dialog (Log Out Now / Cancel) in all 18 languages immediately after changing system language or region format

* Thu Dec 24 2026 Sadeem OS <saifdiv432@users.noreply.github.com> - 2.1.6-1
- Fix hover-animated SVG illustrations stopping after PyGObject GC by holding strong picture reference until widget destroy
- Add --subtab CLI option for direct navigation to segmented subpages (e.g., --tab=bar --subtab=behavior, --tab=menu --subtab=content)
- Set localized application name (Sadeem Settings / إعدادات سديم) and add hi/ur/ms/id desktop translations

* Fri Dec 04 2026 Sadeem OS <saifdiv432@users.noreply.github.com> - 2.1.1-1
- Replace hide-corner-mode and menu-layout ComboRows with interactive animated SVG visual cards in Taskbar & Menu pages (RTL/LTR aware)
- Remove legacy Zorin label from menu_layout_classic across all 10 languages and highlight selected visual card with burgundy accent border

* Fri Dec 04 2026 Sadeem OS <saifdiv432@users.noreply.github.com> - 2.1.0-1
- Add hide-corner-mode ComboRow ('none', 'clock', 'system-island') to Taskbar & Dock behavior tab
- Add menu-layout ComboRow ('board', 'grid', 'classic', 'compact', 'fullscreen') to Sadeem Menu appearance tab with full 10-language translations

* Fri Dec 04 2026 Sadeem OS <saifdiv432@users.noreply.github.com> - 2.0.1-1
- Remove migrated updater remnants (background_updater.py, sadeem-updater-check systemd units, and 49-sadeem-updater.rules now owned by sadeem-store) to eliminate RPM file conflicts
- Redirect legacy --check-background invocations to sadeem-store cleanly

* Fri Dec 04 2026 Sadeem OS <saifdiv432@users.noreply.github.com> - 2.0.0-1
- Reorganize Appearance into Style & Wallpapers and direct Themes, Fonts & Lock Screen tabs without #HEX clutter
- Split Taskbar & Dock and Sadeem Menu settings into calm segmented tabs using .sadeem-segmented-bar
- Exclude nvidia-settings from user autostart list, clean Arabic/English recovery button labels, keep Display Apply insensitive until modified, and sum all internal physical disks via lsblk in About specs

* Thu Dec 03 2026 Sadeem OS <saifdiv432@users.noreply.github.com> - 1.1.0-1
- Modular refactor into Sadeem Settings (إعدادات سديم) under usr/share/sadeem-system/ with thin launcher in usr/bin/sadeem-system
- Remove legacy updates & drivers pages (now handled by sadeem-store) while preserving CLI --tab=updates/--tab=drivers redirection and Polkit 49-sadeem-updater.rules
- Add full Connectivity & Hardware pages (Network, Bluetooth, Displays, Sound, Power, Devices), Cairo vector illustrations, searchable App Picker for Autostart, and complete Appearance/Desktop/Bar/Menu/Apps/Privacy/System/About pages

* Wed Dec 02 2026 Sadeem OS <saifdiv432@users.noreply.github.com> - 1.0.2-1
- Wave 1 security and reliability fixes: native rpm-ostreed Polkit policy, safe notification invocation, MOK stdin password delivery, package name validation, and update lifecycle/timer fixes

* Mon Nov 30 2026 Sadeem OS <saifdiv432@users.noreply.github.com> - 1.0.1-1
- Add transient network error detection and automatic retry with connectivity wait for rpm-ostree, Flatpak, and Distrobox updates

* Sun Nov 29 2026 Sadeem OS <saifdiv432@users.noreply.github.com> - 1.0.0-1
- Initial standalone RPM release (v1.0.0) split from Sadeem OS
