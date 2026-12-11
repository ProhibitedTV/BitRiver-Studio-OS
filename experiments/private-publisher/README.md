# Experimental private RTMP publisher

This is a **non-production, unwired** single-output libavformat remux proof.
It does not replace the installed MediaMTX/FFmpeg tee worker or enable a
new destination. It accepts an input URL or file, a key-free RTMP server
URL and a credential file path. The credential value is read in-process,
not accepted on argv or printed. The file must be a regular, same-owner,
0600 file with a 48-character hex key (optional final LF). Library logging
is disabled; fixed failure stages are emitted instead.

The dedicated CI job compiles with Ubuntu libav development headers and
uses generated video and a synthetic key on loopback only. It checks
credential file refusals, sender argv, log redaction and actual received
video. It does not use any real platform or user credential.

The initial Ubuntu video-only proof passed on source revision
`f63aadda4cef91e989c1926099fb058561cb5e13` in
[workflow 48640715202](https://github.com/ProhibitedTV/BitRiver-Studio-OS/actions/runs/48640715202),
including actual decoded received video and the sender argv/log check.
The extended proof now requires both decoded audio and video, rejects FIFO
credential paths, and adds a second job building from the appliance's
locked Fedora 44 base. That job runs as an unprivileged user with Docker
network isolation (loopback only), without adding a compiler or worker
to the actual OS image. The worker also refuses to start if it cannot
disable core dumps and ordinary same-UID process memory inspection.
The extended Ubuntu and Fedora proof passed in workflow 48645153910.

Before integration: reproduce the result using the Fedora runtime packages;
test live RTSP ingest, production codec combinations, RTMPS
certificate verification, interruption/timeouts, independent destination
workers, bounded retries and trustworthy per-output health. Restrict
credential paths to the managed secret directory and verify the new
process hardening, credential-file access and remaining privileged memory
inspection limitations. The prototype does not solve all
local credential exposure or guarantee remote delivery.

The current installed tee worker remains subject to its documented
process-argument exposure; do not claim this experiment fixes production.

## Staged appliance packaging

The stacked packaging branch builds this binary using a separate Fedora
stage based on the same reviewed digest as the appliance, copies only the
executable into the final image, checks runtime library resolution and the
no-argument usage exit status, and runs the existing synthetic loopback
A/V test inside the assembled image with networking disabled and an
unprivileged UID. No compiler, test dependencies or activation unit are
copied from the builder. The existing restream hook remains unchanged;
the binary is inert until a later independently reviewed integration.
The assembled-image proof passed in [run 48663266850](https://github.com/ProhibitedTV/BitRiver-Studio-OS/actions/runs/48663266850); boot and integration gates remain separate.

## Bounded I/O candidate

This stacked candidate adds a ten-second monotonic deadline to each
libavformat open, probe, read, write and trailer operation, and requests
interruptible shutdown on SIGTERM/SIGINT. Cleanup requests a shorter
deadline. This is not a maximum broadcast duration. The new loopback test
holds an RTMP TCP connection open without completing the handshake and
requires both deadline failure and prompt cancellation without logging
the synthetic key. The existing successful A/V path remains covered.

These changes depend on the underlying protocol honoring the libavformat
interrupt callback; DNS resolution, unsupported transports and cleanup
may still require an independent supervisor-enforced termination limit.
RTMPS certificate and hostname validation are not yet proven, and no
production activation is included. The new tests must pass before merging.

The initial bounded-I/O revision `c3d8f9ee000acf84f371dca322aac38a75617d89`
passed assembled-image A/V, stalled-handshake deadline and SIGTERM tests in
[run 48663933428](https://github.com/ProhibitedTV/BitRiver-Studio-OS/actions/runs/48663933428).

### TLS acceptance gate

The FFmpeg 7.1 [OpenSSL backend](https://github.com/FFmpeg/FFmpeg/blob/n7.1/libavformat/tls_openssl.c)
explicitly notes that enabling peer verification does not check whether the
certificate matches the requested hostname. This is an upstream backend
limitation, not evidence of the exact appliance's backend configuration.
Until the actual runtime passes positive trusted/matching-host and negative
untrusted/wrong-host certificate tests, RTMPS is rejected before any
connection or credential read. There is no automatic plaintext fallback.
Plain RTMP is not encrypted and remains appropriate only for isolated
acceptance or explicitly trusted local transport. Never enable external
production publishing on the basis of this experimental proof.

## Supervised local publishing candidate

The draft supervisor candidate removes managed-key expansion from the legacy
FFmpeg restream hook. An explicitly enabled managed destination is routed to
an independent native worker; only the key-file reference is passed on argv.
The supervisor never reads key contents. It validates the entire plan before
starting children, requires an owned 0700 canonical secret directory and
owned regular 0600 files, and limits the plan to eight enabled destinations.
Only literal loopback RTMP receivers on a separate explicit port and /live
are allowed. Remote managed targets (including RTMPS) and mixed legacy/managed
plans fail closed; there is no fallback to the old credential-bearing path.
Legacy destinations without managed keys remain unchanged and their configured
URLs are not protected from process inspection.

The candidate supervises each child separately, retries with bounded exponential
backoff (1–30 seconds), and terminates then kills remaining children on shutdown.
The test fixtures cover plan validation and simulated child shutdown. Native
MediaMTX runOnReady lifecycle, actual multiple receiver behavior, retry timing,
worker death, guest stop/reload, API/UI readiness and trusted TLS remain gates.
Do not integrate into main or enable external publishing until those gates pass.
