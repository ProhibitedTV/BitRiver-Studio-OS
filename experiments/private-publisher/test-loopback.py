#!/usr/bin/env python3
"""Disposable loopback-only proof of the experimental publisher."""
import os
import json
from pathlib import Path
import socket
import subprocess
import sys
import tempfile
import time


def run(*args):
    subprocess.run(args, check=True, timeout=30, stdout=subprocess.DEVNULL,
                   stderr=subprocess.DEVNULL)



def verify_stalled_peer(binary, source, credential, key, cancel):
    # TCP accepts the connection but never completes its RTMP handshake.
    # Keep the socket open to distinguish our deadline from peer disconnect.
    with socket.socket() as listener:
        listener.bind(("127.0.0.1", 0))
        listener.listen(1)
        listener.settimeout(8)
        target = f"rtmp://127.0.0.1:{listener.getsockname()[1]}/live"
        start = time.monotonic()
        sender = subprocess.Popen([binary, str(source), target, str(credential)],
                                  stdout=subprocess.PIPE, stderr=subprocess.PIPE)
        try:
            connection, _ = listener.accept()
            with connection:
                if cancel:
                    sender.terminate()
                stdout, stderr = sender.communicate(timeout=5 if cancel else 16)
                elapsed = time.monotonic() - start
                assert sender.returncode == 1, "stalled handshake must fail safely"
                assert b"publisher failed: remote open" in stderr
                assert key.encode() not in stdout + stderr
                if not cancel:
                    assert 8 <= elapsed <= 18, f"unexpected deadline: {elapsed:.1f}s"
        finally:
            if sender.poll() is None:
                sender.kill()
                sender.wait()


def main():
    binary = str(Path(sys.argv[1]).resolve())
    # Synthetic test credential, not an actual account or secret.
    key = "0123456789abcdef" * 3
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        credential = root / "credential"
        credential.write_text(key + "\n")
        credential.chmod(0o600)
        source = root / "source.flv"
        received = root / "received.flv"
        run("ffmpeg", "-nostdin", "-v", "error", "-f", "lavfi", "-i",
            "testsrc2=size=160x90:rate=10", "-f", "lavfi", "-i",
            "sine=frequency=440:sample_rate=48000", "-t", "2",
            "-c:v", "flv", "-c:a", "aac", str(source))
        with socket.socket() as reservation:
            reservation.bind(("127.0.0.1", 0))
            port = reservation.getsockname()[1]
        target = f"rtmp://127.0.0.1:{port}/live"
        args = [binary, str(source), target, str(credential)]
        # Reject world-readable credentials, symlinks and malformed contents
        # before opening input or network. No real publisher is used.
        link = root / "link"
        link.symlink_to(credential)
        fifo = root / "fifo"
        os.mkfifo(fifo, 0o600)
        for path in (link, fifo):
            assert subprocess.run([*args[:-1], str(path)], timeout=5,
                                  capture_output=True).returncode != 0
        credential.chmod(0o644)
        assert subprocess.run(args, timeout=5, capture_output=True).returncode != 0
        credential.chmod(0o600)
        credential.write_text("invalid\n")
        assert subprocess.run(args, timeout=5, capture_output=True).returncode != 0
        credential.write_text(key + "\n")

        # An unverified TLS route must fail before any connection, and must
        # never downgrade silently to plain RTMP. Use only a loopback socket.
        with socket.socket() as tls_listener:
            tls_listener.bind(("127.0.0.1", 0))
            tls_listener.listen(1)
            tls_listener.settimeout(0.5)
            tls_target = f"rtmps://127.0.0.1:{tls_listener.getsockname()[1]}/live"
            refused = subprocess.run([binary, str(source), tls_target, str(credential)],
                                     timeout=5, capture_output=True)
            assert refused.returncode == 2
            assert b"RTMPS disabled pending verified TLS peer identity" in refused.stderr
            assert key.encode() not in refused.stdout + refused.stderr
            try:
                connection, _ = tls_listener.accept()
            except TimeoutError:
                pass
            else:
                connection.close()
                raise AssertionError("unverified TLS route attempted a connection")

        verify_stalled_peer(binary, source, credential, key, cancel=False)
        verify_stalled_peer(binary, source, credential, key, cancel=True)

        receiver = subprocess.Popen(
            ["ffmpeg", "-nostdin", "-v", "error", "-listen", "1",
             "-i", target + "/" + key, "-c", "copy", str(received)],
            stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        sender = None
        try:
            time.sleep(0.5)
            if receiver.poll() is not None:
                raise RuntimeError("loopback receiver exited before publish")
            sender = subprocess.Popen(args, stdout=subprocess.PIPE, stderr=subprocess.PIPE)
            argv = Path(f"/proc/{sender.pid}/cmdline").read_bytes()
            assert argv and key.encode() not in argv, "credential present in publisher argv"
            stdout, stderr = sender.communicate(timeout=15)
            assert key.encode() not in stdout + stderr, "credential printed by publisher"
            if sender.returncode:
                raise RuntimeError("publisher failed: " + stderr.decode(errors="replace"))
            # The receiver may report EOF as an I/O error; verify actual bytes
            # and decoded video instead of interpreting its exit status alone.
            receiver.wait(timeout=15)
            assert received.stat().st_size > 1024
            metadata = subprocess.check_output(
                ["ffprobe", "-v", "error", "-show_streams", "-of", "json", str(received)],
                timeout=10)
            kinds = sorted(stream["codec_type"] for stream in json.loads(metadata)["streams"])
            assert kinds == ["audio", "video"], "receiver did not retain both A/V streams"
            run("ffmpeg", "-nostdin", "-v", "error", "-i", str(received),
                "-map", "0:v:0", "-map", "0:a:0", "-f", "null", "-")
        finally:
            for process in (sender, receiver):
                if process is not None and process.poll() is None:
                    process.kill()
                    process.wait()
    print("Loopback RTMP remux and sender argv credential isolation passed.")
    print("Stalled peer deadline and SIGTERM interruption passed.")


if __name__ == "__main__":
    main()
