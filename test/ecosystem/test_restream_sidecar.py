"""Exercise the restream shell boundary with fake executables; no media/network."""
import json
import os
from pathlib import Path
import shutil
import subprocess
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[2]
WORKER = ROOT / "deploy/image/rootfs-overlay/usr/local/libexec/bitriver/mediamtx-restream.sh"


@unittest.skipUnless(shutil.which("jq"), "jq required for restream worker tests")
class RestreamSidecarTests(unittest.TestCase):
    def invoke(self, payload):
        with tempfile.TemporaryDirectory() as temporary:
            directory = Path(temporary)
            sidecar = directory / "destinations.json"
            sidecar.write_text(payload, encoding="utf-8")
            marker = directory / "worker-invoked"
            for name in ("ffmpeg", "sleep"):
                executable = directory / name
                executable.write_text(
                    '#!/usr/bin/env bash\nprintf "%s\\n" "' + name
                    + '" > "$TEST_MARKER"\nexit 0\n',
                    encoding="utf-8",
                )
                executable.chmod(0o700)
            environment = dict(os.environ, PATH=f"{directory}:{os.environ['PATH']}",
                               TEST_MARKER=str(marker))
            result = subprocess.run(
                ["bash", str(WORKER), str(sidecar), "rtsp://127.0.0.1:8554/program-live"],
                env=environment, capture_output=True, text=True, timeout=5,
            )
            invoked = marker.read_text().strip() if marker.exists() else None
            return result, invoked

    def test_invalid_sidecar_never_launches_ffmpeg(self):
        enabled = {"id": "test", "protocol": "rtmp",
                   "targetUrl": "rtmp://example.test/app", "enabled": True}
        valid = json.dumps({"publishDestinations": [enabled]})
        for payload in ("", "{", "null", "{}", valid + "\n{",
                        valid + "\n" + valid,
                        json.dumps({"publishDestinations": [enabled, None]}),
                        json.dumps({"publishDestinations": [enabled, {"enabled": "false"}]})):
            with self.subTest(payload=payload):
                result, invoked = self.invoke(payload)
                self.assertNotEqual(result.returncode, 0)
                self.assertIsNone(invoked)
                self.assertIn("sidecar is invalid", result.stderr)

    def test_disabled_destinations_do_not_launch_ffmpeg(self):
        for entries in ([], [{"enabled": False}]):
            result, invoked = self.invoke(json.dumps({"publishDestinations": entries}))
            self.assertEqual(result.returncode, 0, result.stderr)
            self.assertEqual(invoked, "sleep")

    def test_explicitly_enabled_destination_uses_fake_worker(self):
        result, invoked = self.invoke(json.dumps({"publishDestinations": [
            {"id": "test", "protocol": "rtmp",
             "targetUrl": "rtmp://example.test/app", "enabled": True}
        ]}))
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(invoked, "ffmpeg")


if __name__ == "__main__":
    unittest.main()
