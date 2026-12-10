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

Run from the repository root:

    python3 test/appliance/native-obs-acceptance.py --disposable-guest \
      --phase install --obs-password-file /private/test-obs-password \
      --operator-key-file /private/test-operator-key \
      --evidence /private/evidence/obs-before-reboot.png

The script checks idle outputs, real browser plugin availability, installs
the reviewed offline scene via the authenticated API, checks that install
does not change the program scene, verifies the exact source and custom
URL parameters, then explicitly selects the scene to capture a real OBS
source screenshot. It restores the original scene if outputs remain idle.
It never calls StartStream or StartRecord. If an independent controller
starts an output, the test aborts rather than changing an on-air scene.
Only run with exclusive control of the disposable guest.

Reboot that same guest manually, restore the loopback tunnels, and run:

    python3 test/appliance/native-obs-acceptance.py --disposable-guest \
      --phase verify --obs-password-file /private/test-obs-password \
      --evidence /private/evidence/obs-after-reboot.png

Record exact source SHA, guest boot IDs before and after, OBS version,
display backend and screenshots. Inspect both PNGs visually for the
reviewed design and title/subtitle text, correct dimensions, no blank
frames, and meaningful rendering. Nonuniform pixels alone are **not**
proof that the browser rendered the correct overlay. Check the OBS
program scene was restored and both outputs remain inactive.

Do not certify a physical GPU, VirtualBox display or general OBS reliability
from this script alone. The test intentionally leaves the installed scene
in the throwaway collection for reboot verification. Dispose of the guest
after acceptance; do not run this against a production scene collection.
The script has not yet been run against a graphical appliance.
