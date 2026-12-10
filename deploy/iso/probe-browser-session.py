#!/usr/bin/env python3
"""Read only the display-related environment of the live ISO Firefox user.

Never print environment values, cookies, window titles or subprocess output.
Run all display checks as the unprivileged browser account.
"""
import os
from pathlib import Path
import pwd
import re
import subprocess

FIELDS = ("DISPLAY", "XAUTHORITY", "HOME", "WAYLAND_DISPLAY", "XDG_RUNTIME_DIR")
LOCAL_DISPLAY = re.compile(r"^:[0-9]+(?:\.[0-9]+)?$")


def display_environment(raw):
    result = {}
    for entry in raw.split(b"\0"):
        name, separator, value = entry.partition(b"=")
        if separator and name.decode("ascii", "ignore") in FIELDS and value:
            result[name.decode("ascii", "ignore")] = os.fsdecode(value)
    return result


def probe():
    status = dict(session_seen="no", x11_connectable="unavailable",
                  x11_windows="unavailable", xauth_present="no",
                  xauth_readable="unavailable", wayland_present="no",
                  wayland_socket_access="unavailable")
    account = pwd.getpwnam("bitriver-installer")
    env = None
    for proc in sorted(Path("/proc").glob("[0-9]*"), key=lambda p: int(p.name)):
        try:
            if proc.stat().st_uid != account.pw_uid or (proc / "comm").read_text().strip() != "firefox":
                continue
            env = display_environment((proc / "environ").read_bytes())
            break
        except (OSError, ValueError):
            continue
    if env is None:
        return status
    status["session_seen"] = "yes"
    # Do not inherit arbitrary environment variables from the observed process.
    clean = {"PATH": "/usr/sbin:/usr/bin", "HOME": account.pw_dir, "LC_ALL": "C"}
    for field in FIELDS:
        if field in env:
            clean[field] = env[field]

    def run(args):
        try:
            return subprocess.run(args, env=clean, user=account.pw_uid,
                                  group=account.pw_gid, extra_groups=[],
                                  stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
                                  timeout=3, check=False)
        except (OSError, subprocess.TimeoutExpired):
            return None

    def success(args):
        result = run(args)
        return result is not None and result.returncode == 0

    auth = env.get("XAUTHORITY")
    if auth:
        status["xauth_present"] = "yes"
        status["xauth_readable"] = "yes" if os.path.isabs(auth) and success(["test", "-r", auth]) else "no"
    display = env.get("DISPLAY", "")
    if LOCAL_DISPLAY.fullmatch(display):
        status["x11_connectable"] = "yes" if success(["xdpyinfo"]) else "no"
        if status["x11_connectable"] == "yes":
            result = run(["xwininfo", "-root", "-tree"])
            if result is not None and result.returncode == 0:
                match = re.search(rb"(?m)^\s*([0-9]+) children:", result.stdout)
                if match:
                    status["x11_windows"] = match.group(1).decode("ascii")
    wayland = env.get("WAYLAND_DISPLAY")
    if wayland:
        status["wayland_present"] = "yes"
        socket = Path(wayland) if os.path.isabs(wayland) else Path(env.get("XDG_RUNTIME_DIR", "")) / wayland
        status["wayland_socket_access"] = "yes" if socket.is_absolute() and success(["test", "-S", str(socket)]) and success(["test", "-w", str(socket)]) else "no"
    return status


if __name__ == "__main__":
    try:
        print(" ".join(f"{k}={v}" for k, v in probe().items()))
    except (OSError, KeyError, ValueError):
        print("session_seen=no x11_connectable=unavailable x11_windows=unavailable xauth_present=no xauth_readable=unavailable wayland_present=no wayland_socket_access=unavailable")
