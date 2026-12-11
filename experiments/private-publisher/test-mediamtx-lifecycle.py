#!/usr/bin/env python3
"""Real MediaMTX runOnReady lifecycle, two synthetic local RTMP receivers.

Run only inside a disposable network-isolated appliance container with a
private tmpfs at the managed credential directory. No real stream or account.
"""
import json
from pathlib import Path
import socket
import subprocess
import sys
import tempfile
import time

SECRET_ROOT = Path("/var/lib/bitriver/secrets/stream-keys")
HOOK = "/usr/local/libexec/bitriver/mediamtx-restream.sh"
SUPERVISOR = "/usr/local/libexec/bitriver/private-publisher-supervisor.py"
PUBLISHER = "/usr/local/libexec/bitriver/bitriver-private-publisher"
SOURCE = "rtsp://127.0.0.1:8554/program-live"


def wait_for(predicate, seconds, message):
    deadline = time.monotonic() + seconds
    while time.monotonic() < deadline:
        result = predicate()
        if result:
            return result
        time.sleep(0.2)
    raise RuntimeError(message)


def processes(executable):
    found = []
    for entry in Path("/proc").iterdir():
        if not entry.name.isdigit():
            continue
        try:
            args = (entry / "cmdline").read_bytes().split(b"\0")
        except (OSError, PermissionError):
            continue
        if executable.encode() in args[:2]:
            found.append((int(entry.name), args))
    return found


def launch(children, args):
    child = subprocess.Popen(args, stdin=subprocess.DEVNULL,
                             stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    children.append(child)
    return child


def stop(child):
    if child.poll() is None:
        child.terminate()
        try:
            child.wait(timeout=5)
        except subprocess.TimeoutExpired:
            child.kill()
            child.wait()


def ports():
    with socket.socket() as a, socket.socket() as b:
        a.bind(("127.0.0.1", 0))
        b.bind(("127.0.0.1", 0))
        return [a.getsockname()[1], b.getsockname()[1]]


def main():
    fixture = Path(sys.argv[1]).resolve()
    if not fixture.is_file() or any(SECRET_ROOT.iterdir()):
        raise RuntimeError("require isolated fixture and empty managed key directory")
    children = []
    credentials = []
    with tempfile.TemporaryDirectory() as directory:
        root = Path(directory)
        try:
            entries, receivers, keys = [], [], []
            for index, port in enumerate(ports()):
                ident = f"acceptance-{index}"
                key = ("0123456789abcdef" if index == 0 else "fedcba9876543210") * 3
                keys.append(key.encode())
                path = SECRET_ROOT / ident
                with path.open("x") as file:
                    file.write(key + "\n")
                path.chmod(0o600)
                credentials.append(path)
                target = f"rtmp://127.0.0.1:{port}/live"
                output = root / f"receiver-{index}.flv"
                receiver = launch(children, ["ffmpeg", "-nostdin", "-v", "error",
                    "-listen", "1", "-i", target + "/" + key, "-c", "copy", str(output)])
                receivers.append((receiver, output))
                entries.append({"id": ident, "protocol": "rtmp", "targetUrl": target,
                                "streamKeyFile": str(path), "enabled": True})
            sidecar = root / "destinations.json"
            sidecar.write_text(json.dumps({"publishDestinations": entries}))
            config = root / "mediamtx.yml"
            config.write_text(f"""logLevel: warn
rtsp: yes
rtspAddress: 127.0.0.1:8554
rtspTransports: [tcp]
rtmp: no
hls: no
webrtc: no
srt: no
paths:
  program-live:
    source: publisher
    runOnReady: '{HOOK} {sidecar} {SOURCE}'
    runOnReadyRestart: yes
""")
            router = launch(children, ["/usr/local/bin/mediamtx", str(config)])

            def ready():
                if router.poll() is not None:
                    raise RuntimeError("MediaMTX exited before readiness")
                try:
                    with socket.create_connection(("127.0.0.1", 8554), timeout=0.2):
                        return True
                except OSError:
                    return False

            wait_for(ready, 10, "MediaMTX did not listen")
            assert not processes(PUBLISHER) and not processes(SUPERVISOR)
            source = launch(children, ["ffmpeg", "-nostdin", "-v", "error",
                "-re", "-stream_loop", "-1", "-i", str(fixture), "-map", "0:v:0",
                "-map", "0:a:0", "-c", "copy", "-f", "rtsp", "-rtsp_transport", "tcp", SOURCE])

            def active():
                if source.poll() is not None or router.poll() is not None:
                    raise RuntimeError("source or router exited")
                workers = processes(PUBLISHER)
                return workers if len(workers) == 2 and len(processes(SUPERVISOR)) == 1 else None

            workers = wait_for(active, 25, "two native workers did not start")
            for _, args in workers:
                assert not any(key in b" ".join(args) for key in keys), "key in worker argv"
            # Give both receivers time to capture independent real packets.
            time.sleep(8)
            assert all(child.poll() is None for child, _ in receivers), "receiver exited early"
            assert {pid for pid, _ in active()} == {pid for pid, _ in workers}, "worker restarted unexpectedly"
            stop(source)
            wait_for(lambda: not processes(PUBLISHER) and not processes(SUPERVISOR),
                     12, "workers survived MediaMTX source stop")
            assert router.poll() is None, "router stopped with source"
            for receiver, output in receivers:
                try:
                    receiver.wait(timeout=12)
                except subprocess.TimeoutExpired:
                    raise RuntimeError("receiver did not finish after source stop")
                assert output.stat().st_size > 1024
                metadata = subprocess.check_output(["ffprobe", "-v", "error", "-show_streams",
                    "-of", "json", str(output)], timeout=10)
                kinds = sorted(stream["codec_type"] for stream in json.loads(metadata)["streams"])
                assert kinds == ["audio", "video"], "receiver lost an A/V stream"
            print("PASS: two native MediaMTX RTSP-to-RTMP workers delivered A/V and stopped on source loss")
        finally:
            for child in reversed(children):
                stop(child)
            for credential in credentials:
                credential.unlink(missing_ok=True)


if __name__ == "__main__":
    main()
