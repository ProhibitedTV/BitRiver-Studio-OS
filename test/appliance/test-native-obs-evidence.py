import hashlib
import json
from pathlib import Path
import tempfile
import unittest
from native_obs_evidence import guest_state, read_previous, write_evidence


class NativeOBSEvidenceTests(unittest.TestCase):
    def test_reboot_and_identity_contract(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            first = {"bootId": "11111111-1111-1111-1111-111111111111",
                     "machineIdSha256": "a" * 64}
            second = {**first, "bootId": "22222222-2222-2222-2222-222222222222"}
            state_file = root / "guest.json"
            state_file.write_text(json.dumps(first))
            self.assertEqual(guest_state(state_file), first)
            screenshot = root / "before.png"
            screenshot.write_bytes(b"synthetic evidence fixture")
            manifest = root / "before.json"
            revision = "b" * 40
            write_evidence(manifest, screenshot, first, revision, "install", "31.0")
            self.assertEqual(read_previous(manifest, second, revision)["screenshotSha256"],
                             hashlib.sha256(screenshot.read_bytes()).hexdigest())
            with self.assertRaisesRegex(ValueError, "has not rebooted"):
                read_previous(manifest, first, revision)
            with self.assertRaisesRegex(ValueError, "same disposable guest"):
                read_previous(manifest, {**second, "machineIdSha256": "c" * 64}, revision)
            with self.assertRaisesRegex(ValueError, "source revision changed"):
                read_previous(manifest, second, "d" * 40)
            with self.assertRaises(FileExistsError):
                write_evidence(manifest, screenshot, first, revision, "install", "31.0")
            screenshot.write_bytes(b"altered")
            with self.assertRaisesRegex(ValueError, "integrity mismatch"):
                read_previous(manifest, second, revision)

    def test_reject_extra_guest_fields(self):
        with tempfile.TemporaryDirectory() as temp:
            state = Path(temp) / "guest.json"
            state.write_text(json.dumps({"bootId": "11111111-1111-1111-1111-111111111111",
                                         "machineIdSha256": "a" * 64, "secret": "fixture"}))
            with self.assertRaises(ValueError):
                guest_state(state)


if __name__ == "__main__":
    unittest.main()
