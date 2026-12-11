#!/usr/bin/env python3
"""Experimental supervised private publishing, isolated local RTMP only.

No credential is read by the supervisor or passed as a value in argv.
Remote managed publishing is intentionally unavailable until TLS acceptance.
"""
import json
import os
from pathlib import Path
import re
import signal
import stat
import subprocess
import sys
import threading
import time

SECRET_ROOT = Path("/var/lib/bitriver/secrets/stream-keys")
PUBLISHER = "/usr/local/libexec/bitriver/bitriver-private-publisher"
ID = re.compile(r"[A-Za-z0-9][A-Za-z0-9_-]{0,63}")
SOURCE = re.compile(r"rtsp://127\.0\.0\.1:8554/[A-Za-z0-9._-]+")
TARGET = re.compile(r"rtmp://127\.0\.0\.1:([0-9]{1,5})/live")
MAX_DESTINATIONS = 8
MAX_DOCUMENT = 256 * 1024


def plan(document, source, secret_root=SECRET_ROOT):
    if not SOURCE.fullmatch(source):
        raise ValueError("expected local program RTSP source")
    if not isinstance(document, dict):
        raise ValueError("invalid destination document")
    entries = document.get("publishDestinations")
    if not isinstance(entries, list) or any(
        not isinstance(e, dict) or type(e.get("enabled")) is not bool for e in entries
    ):
        raise ValueError("invalid destination entries")
    enabled = [e for e in entries if e["enabled"]]
    if not 1 <= len(enabled) <= MAX_DESTINATIONS:
        raise ValueError("private publisher requires one to eight enabled destinations")
    # No partial start or fallback to the legacy key-bearing command line.
    if any(not e.get("streamKeyFile") for e in enabled):
        raise ValueError("mixed managed and legacy outputs are not yet supported")
    if secret_root.resolve() != secret_root:
        raise ValueError("managed credential directory is not canonical")
    root_info = secret_root.stat()
    if not stat.S_ISDIR(root_info.st_mode) or root_info.st_uid != os.geteuid() or stat.S_IMODE(root_info.st_mode) != 0o700:
        raise ValueError("managed credential directory must be private")
    result, seen = [], set()
    for entry in enabled:
        ident, target = entry.get("id"), entry.get("targetUrl")
        if not isinstance(ident, str) or not ID.fullmatch(ident) or ident in seen:
            raise ValueError("invalid or duplicate destination ID")
        match = TARGET.fullmatch(target) if isinstance(target, str) else None
        if entry.get("protocol") != "rtmp" or not match or not 1 <= int(match[1]) <= 65535 or int(match[1]) == 1935:
            raise ValueError("managed destinations require a separate loopback RTMP receiver; remote TLS is unverified")
        path = secret_root / ident
        if entry.get("streamKeyFile") != str(path):
            raise ValueError("invalid managed credential reference")
        info = path.lstat()
        if not stat.S_ISREG(info.st_mode) or info.st_uid != os.geteuid() or stat.S_IMODE(info.st_mode) != 0o600:
            raise ValueError("managed credential must be a private regular file")
        seen.add(ident)
        result.append((ident, (PUBLISHER, source, target, str(path))))
    return result


def supervise(planned, stop, spawn=subprocess.Popen, clock=time.monotonic):
    children = {}
    next_start = {ident: 0.0 for ident, _ in planned}
    delays = {ident: 1.0 for ident, _ in planned}
    started = {}
    try:
        while not stop.is_set():
            now = clock()
            for ident, args in planned:
                if stop.is_set():
                    break
                child = children.get(ident)
                if child is not None:
                    if child.poll() is None:
                        continue
                    child.wait()
                    del children[ident]
                    if now - started[ident] >= 30:
                        delays[ident] = 1.0
                    next_start[ident] = now + delays[ident]
                    delays[ident] = min(delays[ident] * 2, 30.0)
                if now >= next_start[ident]:
                    try:
                        children[ident] = spawn(args, stdin=subprocess.DEVNULL)
                        started[ident] = now
                    except OSError:
                        next_start[ident] = now + delays[ident]
                        delays[ident] = min(delays[ident] * 2, 30.0)
            stop.wait(0.2)
    finally:
        for child in children.values():
            if child.poll() is None:
                child.terminate()
        deadline = clock() + 3.0
        for child in children.values():
            try:
                child.wait(timeout=max(0, deadline - clock()))
            except subprocess.TimeoutExpired:
                child.kill()
                child.wait()


def main():
    if len(sys.argv) != 3:
        return 2
    stop = threading.Event()
    for sig in (signal.SIGINT, signal.SIGTERM):
        signal.signal(sig, lambda *_: stop.set())
    try:
        with open(sys.argv[1], "rb") as file:
            data = file.read(MAX_DOCUMENT + 1)
        if len(data) > MAX_DOCUMENT:
            raise ValueError("destination document too large")
        planned = plan(json.loads(data), sys.argv[2])
        supervise(planned, stop)
    except (ValueError, OSError):
        # Do not print raw paths, URLs, JSON, or exceptions.
        print("private publisher supervisor refused or failed", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
