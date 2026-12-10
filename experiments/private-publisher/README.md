# Experimental private RTMP publisher

This is a **non-production, unwired** single-output libavformat remux proof.
It does not replace the installed MediaMTX/FFmpeg tee worker or enable a
new destination. It accepts an input URL or file, a key-free RTMP(S) server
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
These extensions are pending their own CI validation.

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
The earlier Fedora experiment passed; the assembled-image proof is new
and must pass before this packaging branch is integrated.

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
