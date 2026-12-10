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

Before integration: prove the test passes; reproduce using the pinned
Fedora runtime packages; test live RTSP ingest, audio and video, RTMPS
certificate verification, interruption/timeouts, independent destination
workers, bounded retries and trustworthy per-output health. Restrict
credential paths to the managed secret directory and address core dumps,
process memory and same-UID access. The prototype does not solve all
local credential exposure or guarantee remote delivery.

The current installed tee worker remains subject to its documented
process-argument exposure; do not claim this experiment fixes production.
