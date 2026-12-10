# Native OBS creator scene acceptance (disposable guest only)

This stacked test branch is based on PR #22 revision
`d14d1b757d2b9b03bf369bc9a9573de1c9aa76dc`. It is not a new production
feature or a replacement for the running branch's existing CI. It provides
a repeatable manual test for a graphical Fedora bootc guest.

## Prerequisites

- A throwaway appliance built from PR #22 plus this test branch, with OBS
  and the native Browser Source plugin installed and functioning on the
  guest display. Use isolated networking; do not connect streaming accounts.
- Exclusive control of OBS; streaming and recording stopped. Use a clean
  scene collection without the test scene.
- Local authenticated OBS websocket and BitRiver control API. If running
  the script on the host, use loopback-only SSH tunnels to both endpoints.
- Python 3, websocket-client and Pillow in a disposable **test environment**
  (not added to the appliance image). Private 0600 files containing the
  throwaway OBS websocket password and initial operator key. Never put
  secrets in argv, screenshots, commits, or uploaded artifacts.

Before each phase, generate a fresh guest-state JSON **inside that same
disposable guest** (if using a host test environment, securely copy this
non-secret JSON over the existing SSH connection). Never use the host boot ID:

    python3 -c 'import hashlib,json,pathlib; p=pathlib.Path; print(json.dumps({"bootId":p("/proc/sys/kernel/random/boot_id").read_text().strip(),"machineIdSha256":hashlib.sha256(p("/etc/machine-id").read_bytes()).hexdigest()}))' > guest-state.json

Set REV to the exact appliance image source revision from its build
provenance, not the test harness branch. The manifest checks the same guest
identity and revision across phases, a changed boot ID, and the hash of
the first screenshot. The identity is a guest-specific hash, so keep these
artifacts private until reviewed. This is an operator-supplied guest state
and not cryptographic remote attestation.

Run from the repository root:

    python3 test/appliance/native-obs-acceptance.py --disposable-guest \
      --phase install --obs-password-file /private/test-obs-password \
      --operator-key-file /private/test-operator-key \
      --guest-state-file guest-state.json --source-revision "$REV" \
      --manifest /private/evidence/before.json \
      --evidence /private/evidence/obs-before-reboot.png

The script checks idle outputs, real browser plugin availability, installs
the reviewed offline scene via the authenticated API, checks that install
does not change the program scene, verifies the exact source and custom
URL parameters, then explicitly selects the scene to capture a real OBS
source screenshot. It restores the original scene if outputs remain idle.
It never calls StartStream or StartRecord. If an independent controller
starts an output, the test aborts rather than changing an on-air scene.
Only run with exclusive control of the disposable guest.

Reboot that same guest manually, restore the loopback tunnels, regenerate
its guest-state JSON, and run:

    python3 test/appliance/native-obs-acceptance.py --disposable-guest \
      --phase verify --obs-password-file /private/test-obs-password \
      --guest-state-file guest-state.json --source-revision "$REV" \
      --previous-manifest /private/evidence/before.json \
      --manifest /private/evidence/after.json \
      --evidence /private/evidence/obs-after-reboot.png

The manifest records source SHA, guest boot IDs, OBS version, and screenshot
hash. Record the display backend separately. Inspect both PNGs visually for the
reviewed design and title/subtitle text, correct dimensions, no blank
frames, and meaningful rendering. Nonuniform pixels alone are **not**
proof that the browser rendered the correct overlay. Check the OBS
program scene was restored and both outputs remain inactive.

Do not certify a physical GPU, VirtualBox display or general OBS reliability
from this script alone. The test intentionally leaves the installed scene
in the throwaway collection for reboot verification. Dispose of the guest
after acceptance; do not run this against a production scene collection.
The script has not yet been run against a graphical appliance.

The evidence contract can be tested without OBS or external dependencies:

    python3 test/appliance/test-native-obs-evidence.py

## Authenticated guest prerequisite

The control API now accepts `-obs-websocket-password-file /private/path`
for OBS authentication without passing the password value on argv. The file
must be a private regular file (no group/other permission bits, no final
symlink, at most 4096 bytes, one nonempty line). Keep its parent directory
under trusted administrator or systemd control. The legacy password flag
and password-file option are mutually exclusive. The service does not yet
provision this credential automatically.

The remaining graphical CI runner must configure the disposable guest's
OBS websocket authentication and supply the matching private password file
to the API using a guest-only systemd override, without weakening OBS auth
or adding any real credential to a command line. It must verify that the
actual sway/OBS session starts on the guest display and that OBS can load
the browser plugin. The new file-reader tests are not evidence that those
native prerequisites have been satisfied.
