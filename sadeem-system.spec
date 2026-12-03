Name:           sadeem-system
Version:        %{?pkg_version}%{!?pkg_version:2.0.0}
Release:        1
Summary:        Sadeem Settings — Unified Control Center for Sadeem OS (GTK4 + Libadwaita)
License:        GPL-3.0-or-later
URL:            https://github.com/saifdiv432/sadeem-system
Source0:        %{name}-%{version}.tar.gz
BuildArch:      noarch

Requires:       python3
Requires:       python3-gobject
Requires:       python3-cairo
Requires:       gtk4
Requires:       libadwaita
Requires:       polkit
Requires:       systemd
Requires:       pciutils
Requires:       hicolor-icon-theme
Requires:       fontconfig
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

install -D -m 0644 etc/polkit-1/rules.d/49-sadeem-updater.rules %{buildroot}%{_sysconfdir}/polkit-1/rules.d/49-sadeem-updater.rules

install -D -m 0644 usr/lib/systemd/user/sadeem-updater-check.service %{buildroot}%{_prefix}/lib/systemd/user/sadeem-updater-check.service
install -D -m 0644 usr/lib/systemd/user/sadeem-updater-check.timer %{buildroot}%{_prefix}/lib/systemd/user/sadeem-updater-check.timer
install -d -m 0755 %{buildroot}%{_prefix}/lib/systemd/user/timers.target.wants
ln -sfn ../sadeem-updater-check.timer %{buildroot}%{_prefix}/lib/systemd/user/timers.target.wants/sadeem-updater-check.timer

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
%config(noreplace) %{_sysconfdir}/polkit-1/rules.d/49-sadeem-updater.rules
%{_prefix}/lib/systemd/user/sadeem-updater-check.service
%{_prefix}/lib/systemd/user/sadeem-updater-check.timer
%{_prefix}/lib/systemd/user/timers.target.wants/sadeem-updater-check.timer

%changelog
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
