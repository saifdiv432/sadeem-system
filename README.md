# Sadeem System (نظام سديم)

Unified **GTK4 + Libadwaita** control center for **Sadeem OS**, **Fedora Silverblue (GNOME)**, and **Fedora Kinoite (KDE)**.

## Features

- `rpm-ostree` system updates, rollback browser, Flatpak updates, and `sadeem-box` container upgrade with container existence checks
- Accent color & GTK/Shell appearance management with KDE-safe `gsettings` guards
- GPU/NVIDIA detection backed by `/usr/share/sadeem-system/gpu-ids.json`
- Background update check systemd user timer (`sadeem-updater-check.timer`) and Polkit authorization rules (`49-sadeem-updater.rules`)
- Dynamic `sadeem-bar` (`--page=bar`) and `sadeem-menu` (`--page=menu`) settings tabs that safely show fallback status when GNOME extension schemas are absent (e.g. on Kinoite)

## Installation on Fedora Atomic (Silverblue & Kinoite)

```bash
sudo dnf install https://github.com/saifdiv432/sadeem-system/releases/latest/download/sadeem-system-latest.noarch.rpm
```

## License

GNU General Public License v3.0 or later — see [LICENSE](LICENSE).
