#!/usr/bin/env python3
"""Find a root XWayland authority path for the exact local display.

Used only by the root live-ISO launcher. Never read/copy cookie bytes or
provide the path to the unprivileged browser. Refuse ambiguous candidates.
"""
import os
from pathlib import Path
import re
import stat
import sys

DISPLAY = re.compile(r":([0-9]+)(?:\.[0-9]+)?")
AUTH_ROOT = Path("/run/user/0")


def authority_argument(args, display):
    match = DISPLAY.fullmatch(display)
    if not match or ":" + match[1] not in args or args.count("-auth") != 1:
        return None
    index = args.index("-auth") + 1
    return args[index] if index < len(args) else None


def private_authority(value):
    if not value:
        return None
    path = Path(value)
    try:
        if not path.is_absolute() or path.resolve(strict=True) != path or AUTH_ROOT not in path.parents:
            return None
        info = path.lstat()
        if info.st_uid != 0 or not stat.S_ISREG(info.st_mode) or stat.S_IMODE(info.st_mode) & 0o077:
            return None
        return path
    except (OSError, RuntimeError):
        return None


def find(display):
    if os.geteuid() != 0 or not DISPLAY.fullmatch(display):
        return None
    candidates = set()
    for proc in Path("/proc").iterdir():
        if not proc.name.isdigit():
            continue
        try:
            if proc.stat().st_uid != 0 or (proc / "comm").read_text().strip() != "Xwayland":
                continue
            args = (proc / "cmdline").read_bytes().decode().rstrip("\0").split("\0")
            path = private_authority(authority_argument(args, display))
            if path:
                candidates.add(path)
        except (OSError, UnicodeError):
            continue
    return next(iter(candidates)) if len(candidates) == 1 else None


if __name__ == "__main__":
    result = find(sys.argv[1]) if len(sys.argv) == 2 else None
    if result is None:
        sys.exit(1)
    print(result)
