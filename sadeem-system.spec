Name:           sadeem-system
Version:        %{?pkg_version}%{!?pkg_version:1.0.2}
Release:        1
Summary:        Sadeem System — Unified Fedora Atomic Control Center (GTK4 + Libadwaita)
License:        GPL-3.0-or-later
URL:            https://github.com/saifdiv432/sadeem-system
Source0:        %{name}-%{version}.tar.gz
BuildArch:      noarch

Requires:       python3
Requires:       python3-gobject
Requires:       gtk4
Requires:       libadwaita
Requires:       polkit
Requires:       systemd
Requires:       pciutils
Requires:       hicolor-icon-theme
Recommends:     rpm-ostree
Recommends:     flatpak
Recommends:     distrobox
Recommends:     podman

%description
Sadeem System (إعدادات ونظام سديم) is the unified GTK4 + Libadwaita system
control center for Fedora Atomic systems (Silverblue GNOME and Kinoite KDE),
providing rpm-ostree upgrades and rollback, accent theming, GPU driver detection,
sadeem-box container controls, and dynamic Sadeem Bar / Sadeem Menu settings
pages that gracefully hide or degrade when GNOME schemas are absent.

%prep
%setup -q

%build
# Pure Python + GTK4/Libadwaita UI; no native compilation required.

%install
install -D -m 0755 usr/bin/sadeem-system %{buildroot}%{_bindir}/sadeem-system
install -D -m 0644 usr/share/applications/org.sadeem.System.desktop %{buildroot}%{_datadir}/applications/org.sadeem.System.desktop
install -D -m 0644 usr/share/icons/hicolor/scalable/apps/sadeem-system.svg %{buildroot}%{_datadir}/icons/hicolor/scalable/apps/sadeem-system.svg
ln -sfn sadeem-system.svg %{buildroot}%{_datadir}/icons/hicolor/scalable/apps/org.sadeem.System.svg
install -D -m 0644 usr/share/sadeem-system/gpu-ids.json %{buildroot}%{_datadir}/sadeem-system/gpu-ids.json

install -D -m 0644 etc/polkit-1/rules.d/49-sadeem-updater.rules %{buildroot}%{_sysconfdir}/polkit-1/rules.d/49-sadeem-updater.rules

install -D -m 0644 usr/lib/systemd/user/sadeem-updater-check.service %{buildroot}%{_prefix}/lib/systemd/user/sadeem-updater-check.service
install -D -m 0644 usr/lib/systemd/user/sadeem-updater-check.timer %{buildroot}%{_prefix}/lib/systemd/user/sadeem-updater-check.timer
install -d -m 0755 %{buildroot}%{_prefix}/lib/systemd/user/timers.target.wants
ln -sfn ../sadeem-updater-check.timer %{buildroot}%{_prefix}/lib/systemd/user/timers.target.wants/sadeem-updater-check.timer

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
* Wed Dec 02 2026 Sadeem OS <saifdiv432@users.noreply.github.com> - 1.0.2-1
- Wave 1 security and reliability fixes: native rpm-ostreed Polkit policy, safe notification invocation, MOK stdin password delivery, package name validation, and update lifecycle/timer fixes

* Mon Nov 30 2026 Sadeem OS <saifdiv432@users.noreply.github.com> - 1.0.1-1
- Add transient network error detection and automatic retry with connectivity wait for rpm-ostree, Flatpak, and Distrobox updates

* Sun Nov 29 2026 Sadeem OS <saifdiv432@users.noreply.github.com> - 1.0.0-1
- Initial standalone RPM release (v1.0.0) split from Sadeem OS
