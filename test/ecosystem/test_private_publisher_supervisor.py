"""No-network regression checks for the private publisher supervisor."""
import importlib.util
import os
from pathlib import Path
import tempfile
import threading
import unittest

ROOT = Path(__file__).resolve().parents[2]
SCRIPT = ROOT / "deploy/image/rootfs-overlay/usr/local/libexec/bitriver/private-publisher-supervisor.py"
spec = importlib.util.spec_from_file_location("supervisor", SCRIPT)
supervisor = importlib.util.module_from_spec(spec)
spec.loader.exec_module(supervisor)


class PrivatePublisherTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name).resolve()
        self.root.chmod(0o700)
        self.key = self.root / "one"
        self.key.write_text("a" * 48)
        self.key.chmod(0o600)
        self.source = "rtsp://127.0.0.1:8554/program-live"
        self.entry = {"id": "one", "protocol": "rtmp",
                      "targetUrl": "rtmp://127.0.0.1:1936/live",
                      "streamKeyFile": str(self.key), "enabled": True}

    def plan(self, entries, source=None):
        return supervisor.plan({"publishDestinations": entries},
                               source or self.source, self.root)

    def test_private_plan_passes_reference_not_key(self):
        planned = self.plan([self.entry, {"enabled": False}])
        self.assertEqual(planned, [("one", (supervisor.PUBLISHER, self.source,
                                           self.entry["targetUrl"], str(self.key)))])
        self.assertNotIn("a" * 48, repr(planned))

    def test_refuse_entire_unsafe_plan(self):
        for target in ("rtmps://127.0.0.1:1936/live",
                       "rtmp://example.test:1936/live",
                       "rtmp://127.0.0.1:1935/live",
                       "rtmp://127.0.0.1:65536/live",
                       "rtmp://127.0.0.1:1936/live?key=value"):
            with self.subTest(target=target), self.assertRaises(ValueError):
                self.plan([self.entry, {**self.entry, "id": "two",
                                       "targetUrl": target}])
        for entries in ([self.entry, self.entry],
                        [self.entry, {"enabled": True}],
                        [{**self.entry, "streamKeyFile": "/etc/passwd"}],
                        [{**self.entry, "enabled": "true"}]):
            with self.subTest(entries=entries), self.assertRaises(ValueError):
                self.plan(entries)
        with self.assertRaises(ValueError):
            self.plan([self.entry], "rtsp://example.test:8554/program-live")

    def test_refuse_symlink_and_wrong_permissions(self):
        self.key.chmod(0o644)
        with self.assertRaises(ValueError):
            self.plan([self.entry])
        self.key.unlink()
        self.key.symlink_to("/etc/passwd")
        with self.assertRaises(ValueError):
            self.plan([self.entry])

    def test_workers_are_independent_and_stopped(self):
        second = self.root / "two"
        second.write_text("b" * 48)
        second.chmod(0o600)
        planned = self.plan([self.entry, {**self.entry, "id": "two",
                                         "streamKeyFile": str(second)}])
        stop = threading.Event()
        children = []

        class Child:
            def __init__(self, args):
                self.args = args
                self.stopped = False
            def poll(self):
                return 0 if self.stopped else None
            def terminate(self):
                self.stopped = True
            def wait(self, timeout=None):
                if not self.stopped:
                    raise AssertionError("child waited before shutdown")
                return 0

        def spawn(args, **kwargs):
            child = Child(args)
            children.append(child)
            if len(children) == 2:
                stop.set()
            return child

        supervisor.supervise(planned, stop, spawn=spawn)
        self.assertEqual(len(children), 2)
        self.assertTrue(all(c.stopped for c in children))
        self.assertNotEqual(children[0].args[-1], children[1].args[-1])


if __name__ == "__main__":
    unittest.main()
