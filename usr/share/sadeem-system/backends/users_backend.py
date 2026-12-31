# -*- coding: utf-8 -*-
"""Native local user management via org.freedesktop.Accounts D-Bus + stdin chpasswd + RDP."""

from __future__ import annotations

import os
import re
import subprocess
from typing import Any, Callable, Optional

from gi.repository import Gio, GLib

from utils import open_gsettings, run_command

USERNAME_RE = re.compile(r"^[a-z_][a-z0-9_-]{0,31}$")
FACES_DIR = "/usr/share/pixmaps/faces"


def validate_username(username: str) -> str:
    clean = (username or "").strip()
    if not USERNAME_RE.fullmatch(clean):
        raise ValueError(f"Invalid Linux username: {username!r}")
    return clean


def list_face_avatars(faces_dir: str = FACES_DIR) -> list[str]:
    if not os.path.isdir(faces_dir):
        return []
    exts = (".png", ".jpg", ".jpeg", ".webp", ".svg")
    items = [
        os.path.join(faces_dir, fn)
        for fn in sorted(os.listdir(faces_dir))
        if fn.lower().endswith(exts) and os.path.isfile(os.path.join(faces_dir, fn))
    ]
    return items[:24]


def _accounts_bus() -> Gio.DBusConnection:
    return Gio.bus_get_sync(Gio.BusType.SYSTEM, None)


def list_local_users(*, bus: Optional[Any] = None, current_uid: Optional[int] = None) -> list[dict[str, Any]]:
    """Enumerate local accounts via org.freedesktop.Accounts D-Bus."""
    cur_uid = os.getuid() if current_uid is None else int(current_uid)
    users: list[dict[str, Any]] = []
    try:
        conn = bus or _accounts_bus()
        acc = Gio.DBusProxy.new_sync(
            conn, Gio.DBusProxyFlags.NONE, None, "org.freedesktop.Accounts", "/org/freedesktop/Accounts", "org.freedesktop.Accounts", None
        )
        paths = acc.call_sync("ListCachedUsers", None, Gio.DBusCallFlags.NONE, 3000, None).unpack()[0]
        for upath in paths:
            p = Gio.DBusProxy.new_sync(
                conn, Gio.DBusProxyFlags.NONE, None, "org.freedesktop.Accounts", str(upath), "org.freedesktop.DBus.Properties", None
            )
            props = p.call_sync(
                "GetAll", GLib.Variant("(s)", ("org.freedesktop.Accounts.User",)), Gio.DBusCallFlags.NONE, 3000, None
            ).unpack()[0]
            uid = int(props.get("Uid") or 0)
            uname = str(props.get("UserName") or "").strip()
            rname = str(props.get("RealName") or "").strip() or uname
            icon = str(props.get("IconFile") or "").strip()
            users.append({
                "path": str(upath),
                "uid": uid,
                "username": uname,
                "real_name": rname,
                "icon_file": icon,
                "account_type": int(props.get("AccountType") or 0),
                "is_admin": int(props.get("AccountType") or 0) == 1,
                "automatic_login": bool(props.get("AutomaticLogin")),
                "locked": bool(props.get("Locked")),
                "is_current": uid == cur_uid,
            })
    except Exception:
        return []
    return sorted(users, key=lambda u: (0 if u["is_current"] else 1, u["uid"], u["username"].lower()))


def _user_proxy(user_path: str, bus: Optional[Any] = None) -> Gio.DBusProxy:
    conn = bus or _accounts_bus()
    return Gio.DBusProxy.new_sync(
        conn, Gio.DBusProxyFlags.NONE, None, "org.freedesktop.Accounts", user_path, "org.freedesktop.Accounts.User", None
    )


def set_user_real_name(user_path: str, real_name: str, *, bus: Optional[Any] = None) -> tuple[bool, str]:
    try:
        _user_proxy(user_path, bus=bus).call_sync(
            "SetRealName", GLib.Variant("(s)", ((real_name or "").strip(),)), Gio.DBusCallFlags.NONE, 6000, None
        )
        return True, ""
    except Exception as exc:
        return False, str(exc)


def set_user_icon_file(user_path: str, icon_path: str, *, bus: Optional[Any] = None) -> tuple[bool, str]:
    clean = os.path.abspath(os.path.expanduser(icon_path or ""))
    if not os.path.isfile(clean):
        return False, "Avatar image not found"
    try:
        _user_proxy(user_path, bus=bus).call_sync(
            "SetIconFile", GLib.Variant("(s)", (clean,)), Gio.DBusCallFlags.NONE, 6000, None
        )
        return True, ""
    except Exception as exc:
        return False, str(exc)


def set_user_automatic_login(user_path: str, enabled: bool, *, bus: Optional[Any] = None) -> tuple[bool, str]:
    try:
        _user_proxy(user_path, bus=bus).call_sync(
            "SetAutomaticLogin", GLib.Variant("(b)", (bool(enabled),)), Gio.DBusCallFlags.NONE, 6000, None
        )
        return True, ""
    except Exception as exc:
        return False, str(exc)


def set_user_account_type(user_path: str, is_admin: bool, *, bus: Optional[Any] = None) -> tuple[bool, str]:
    try:
        _user_proxy(user_path, bus=bus).call_sync(
            "SetAccountType", GLib.Variant("(i)", (1 if is_admin else 0,)), Gio.DBusCallFlags.NONE, 6000, None
        )
        return True, ""
    except Exception as exc:
        return False, str(exc)


def change_current_user_password_pam(
    current_password: str,
    new_password: str,
    *,
    runner: Optional[Callable[..., Any]] = None,
) -> tuple[bool, str]:
    """
    Change the currently logged-in user's password via PAM (`passwd`) over a PTY.
    Unlike `pkexec chpasswd`, PAM invokes pam_gnome_keyring so the login keyring stays synced.
    """
    if not current_password or not new_password:
        return False, "Empty password"
    for pw in (current_password, new_password):
        if any(ch in pw for ch in ("\n", "\r", "\0")):
            return False, "Password cannot contain newline or null characters"

    if runner is not None:
        res = runner(
            ["passwd"],
            input=f"{current_password}\n{new_password}\n{new_password}\n",
            text=True,
            capture_output=True,
            timeout=30,
            check=False,
        )
        return res.returncode == 0, (res.stderr or res.stdout or "").strip()

    import pty
    import select
    import time

    master_fd, slave_fd = pty.openpty()
    output_chunks: list[bytes] = []
    try:
        proc = subprocess.Popen(
            ["passwd"],
            stdin=slave_fd,
            stdout=slave_fd,
            stderr=slave_fd,
            env={**os.environ, "LC_ALL": "C"},
            close_fds=True,
        )
        os.close(slave_fd)
        slave_fd = -1

        responses = [
            (current_password + "\n").encode("utf-8"),
            (new_password + "\n").encode("utf-8"),
            (new_password + "\n").encode("utf-8"),
        ]
        sent = 0
        deadline = time.monotonic() + 25.0
        buf = b""
        while time.monotonic() < deadline:
            rlist, _, _ = select.select([master_fd], [], [], 0.25)
            if rlist:
                try:
                    chunk = os.read(master_fd, 4096)
                except OSError:
                    break
                if not chunk:
                    break
                output_chunks.append(chunk)
                buf += chunk
                low = buf.lower()
                if sent < len(responses) and (b":" in buf and (b"password" in low or b"current" in low or b"retype" in low or b"new" in low)):
                    os.write(master_fd, responses[sent])
                    sent += 1
                    buf = b""
            if proc.poll() is not None:
                break
        try:
            rc = proc.wait(timeout=5)
        except subprocess.TimeoutExpired:
            proc.kill()
            return False, "passwd timed out"
        out_txt = b"".join(output_chunks).decode("utf-8", errors="ignore").strip()
        return rc == 0, out_txt
    finally:
        if slave_fd >= 0:
            try:
                os.close(slave_fd)
            except OSError:
                pass
        try:
            os.close(master_fd)
        except OSError:
            pass


def set_user_password_stdin(
    username: str,
    password: str,
    *,
    runner: Optional[Callable[..., Any]] = None,
) -> tuple[bool, str]:
    """Update a user's password securely over stdin (`pkexec chpasswd`), never passing password in cmdline."""
    clean_user = validate_username(username)
    if not password:
        return False, "Empty password"
    if any(ch in password for ch in ("\n", "\r", "\0")):
        return False, "Password cannot contain newline or null characters"
    run_fn = runner or subprocess.run
    payload = f"{clean_user}:{password}\n"
    res = run_fn(
        ["pkexec", "chpasswd"],
        input=payload,
        text=True,
        capture_output=True,
        timeout=30,
        check=False,
    )
    return res.returncode == 0, (res.stderr or res.stdout or "").strip()


def create_local_user(
    username: str,
    real_name: str,
    is_admin: bool,
    password: str = "",
    *,
    bus: Optional[Any] = None,
    runner: Optional[Callable[..., Any]] = None,
) -> tuple[bool, str]:
    """Create local user via AccountsService D-Bus and atomically set password (rolling back on failure)."""
    clean_user = validate_username(username)
    clean_real = (real_name or "").strip() or clean_user
    if password and any(ch in password for ch in ("\n", "\r", "\0")):
        return False, "Password cannot contain newline or null characters"
    created_path = ""
    try:
        conn = bus or _accounts_bus()
        acc = Gio.DBusProxy.new_sync(
            conn, Gio.DBusProxyFlags.NONE, None, "org.freedesktop.Accounts", "/org/freedesktop/Accounts", "org.freedesktop.Accounts", None
        )
        ret = acc.call_sync(
            "CreateUser",
            GLib.Variant("(ssi)", (clean_user, clean_real, 1 if is_admin else 0)),
            Gio.DBusCallFlags.NONE,
            15000,
            None,
        )
        if ret is not None:
            unpacked = ret.unpack()
            if unpacked:
                created_path = str(unpacked[0])
    except Exception as exc:
        return False, str(exc)

    if password:
        ok_pw, err_pw = set_user_password_stdin(clean_user, password, runner=runner)
        if not ok_pw:
            # Roll back orphaned passwordless user account if step 2 fails or is cancelled
            try:
                uid_to_del = None
                if created_path:
                    uproxy = _user_proxy(created_path, bus=conn)
                    uid_var = uproxy.get_cached_property("Uid")
                    if uid_var is not None:
                        uid_to_del = int(uid_var.unpack())
                if uid_to_del and uid_to_del > 0:
                    acc.call_sync(
                        "DeleteUser",
                        GLib.Variant("(xb)", (uid_to_del, True)),
                        Gio.DBusCallFlags.NONE,
                        10000,
                        None,
                    )
            except Exception:
                pass
            return False, err_pw
    return True, ""


def delete_local_user(
    uid: int,
    *,
    current_uid: Optional[int] = None,
    remove_files: bool = False,
    bus: Optional[Any] = None,
) -> tuple[bool, str]:
    """Delete a non-active local user via AccountsService D-Bus. Refuses deleting active UID."""
    active_uid = os.getuid() if current_uid is None else int(current_uid)
    target_uid = int(uid)
    if target_uid == active_uid or target_uid <= 0:
        raise ValueError("Cannot delete the currently active user account")
    try:
        conn = bus or _accounts_bus()
        acc = Gio.DBusProxy.new_sync(
            conn, Gio.DBusProxyFlags.NONE, None, "org.freedesktop.Accounts", "/org/freedesktop/Accounts", "org.freedesktop.Accounts", None
        )
        acc.call_sync(
            "DeleteUser",
            GLib.Variant("(xb)", (target_uid, bool(remove_files))),
            Gio.DBusCallFlags.NONE,
            15000,
            None,
        )
        return True, ""
    except Exception as exc:
        return False, str(exc)


def get_rdp_enabled() -> tuple[bool, bool]:
    """Return (available, enabled) for GNOME Remote Desktop RDP."""
    gs = open_gsettings("org.gnome.desktop.remote-desktop.rdp")
    if gs is None:
        return False, False
    return True, bool(gs.get_boolean("enable"))


def _ensure_rdp_tls_certificate() -> None:
    """Ensure GNOME Remote Desktop has a TLS keypair configured before enabling RDP."""
    grd_dir = os.path.expanduser("~/.local/share/gnome-remote-desktop")
    cert_path = os.path.join(grd_dir, "rdp-tls.crt")
    key_path = os.path.join(grd_dir, "rdp-tls.key")
    if not (os.path.isfile(cert_path) and os.path.isfile(key_path)):
        os.makedirs(grd_dir, mode=0o700, exist_ok=True)
        run_command(
            [
                "openssl", "req", "-new", "-x509", "-days", "3650", "-nodes",
                "-subj", "/CN=Sadeem-RDP",
                "-out", cert_path, "-keyout", key_path,
            ],
            timeout=15,
            env_c=True,
        )
        try:
            os.chmod(key_path, 0o600)
        except OSError:
            pass
    if os.path.isfile(cert_path) and os.path.isfile(key_path):
        run_command(["grdctl", "rdp", "set-tls-cert", cert_path], timeout=6, env_c=True)
        run_command(["grdctl", "rdp", "set-tls-key", key_path], timeout=6, env_c=True)


def set_rdp_enabled(enabled: bool, *, runner: Optional[Callable[..., Any]] = None) -> bool:
    gs = open_gsettings("org.gnome.desktop.remote-desktop.rdp")
    if gs is None:
        return False
    prev = bool(gs.get_boolean("enable"))
    if enabled and runner is None:
        _ensure_rdp_tls_certificate()
    gs.set_boolean("enable", bool(enabled))
    res = run_command(
        ["systemctl", "--user", "enable" if enabled else "disable", "--now", "gnome-remote-desktop.service"],
        timeout=8,
        runner=runner,
        env_c=True,
    )
    if res.returncode != 0:
        gs.set_boolean("enable", prev)
        return False
    return True
