#!/usr/bin/env python3
"""Opt-in native OBS smoke for a disposable graphical appliance only.

Run from a local graphical guest or via loopback SSH tunnels. No output
start commands are sent. The test explicitly activates a new test scene,
then restores the original program scene. Never run on a production rig.
Requires websocket-client and Pillow in the test environment.
"""
import argparse
import base64
import hashlib
import http.cookiejar
import io
import json
import os
from pathlib import Path
import stat
import time
import urllib.error
import urllib.request
import uuid

import websocket
from PIL import Image, ImageStat
from native_obs_evidence import SHA, guest_state, read_previous, write_evidence

ASSET = "scenes/starting-soon.html"
TITLE = "BitRiver native acceptance"
SUBTITLE = "Disposable guest only"
SCENE = "BitRiver - Starting Soon"
SOURCE = "BitRiver overlay - starting-soon"


def private_text(path):
    with open(path, encoding="utf-8") as f:
        info = os.fstat(f.fileno())
        if not stat.S_ISREG(info.st_mode) or info.st_mode & 0o077:
            raise RuntimeError("credential file must be private and regular")
        value = f.read(4096).strip()
    if not value:
        raise RuntimeError("empty credential file")
    return value


class OBS:
    def __init__(self, port, password):
        self.ws = websocket.create_connection(
            f"ws://127.0.0.1:{port}", timeout=15,
            http_proxy_host=None, http_no_proxy=["127.0.0.1"])
        hello = self.receive(0)
        auth = hello.get("authentication")
        if not auth:
            self.ws.close()
            raise RuntimeError("OBS authentication must be enabled")
        def digest(value):
            return base64.b64encode(hashlib.sha256(value.encode()).digest()).decode()
        self.send(1, {"rpcVersion": 1, "eventSubscriptions": 0,
                      "authentication": digest(digest(password + auth["salt"]) + auth["challenge"])})
        self.receive(2)

    def send(self, op, data):
        self.ws.send(json.dumps({"op": op, "d": data}))

    def receive(self, op):
        message = json.loads(self.ws.recv())
        if message["op"] != op:
            raise RuntimeError("unexpected OBS protocol response")
        return message["d"]

    def request(self, name, **data):
        ident = uuid.uuid4().hex
        self.send(6, {"requestType": name, "requestId": ident, "requestData": data})
        reply = self.receive(7)
        if reply["requestId"] != ident or not reply["requestStatus"]["result"]:
            raise RuntimeError(f"OBS request failed: {name}")
        return reply.get("responseData", {})

    def idle(self):
        for name in ("GetStreamStatus", "GetRecordStatus"):
            if self.request(name).get("outputActive") is not False:
                raise RuntimeError("OBS output active or unknown; refusing acceptance mutations")


def api_install(port, key):
    base = f"http://127.0.0.1:{port}"
    opener = urllib.request.build_opener(
        urllib.request.ProxyHandler({}),
        urllib.request.HTTPCookieProcessor(http.cookiejar.CookieJar()))
    def post(path, body, csrf=None):
        headers = {"Content-Type": "application/json"}
        if csrf:
            headers["X-BitRiver-CSRF"] = csrf
        req = urllib.request.Request(base + path, json.dumps(body).encode(), headers)
        with opener.open(req, timeout=30) as resp:
            return resp.status, json.load(resp)
    _, login = post("/api/v1/auth/login", {"key": key})
    if login.get("authenticated") is not True or not login.get("csrfToken"):
        raise RuntimeError("authenticated appliance session required")
    status, result = post("/api/v1/creator-assets/install",
                          {"path": ASSET, "title": TITLE, "subtitle": SUBTITLE},
                          login["csrfToken"])
    if status != 201 or result.get("sceneName") != SCENE or result.get("inputName") != SOURCE:
        raise RuntimeError("unexpected creator installation response")


def capture(obs, directory):
    for _ in range(15):
        result = obs.request("GetSourceScreenshot", sourceName=SCENE,
                             imageFormat="png", imageWidth=960, imageHeight=540)
        prefix, payload = result["imageData"].split(",", 1)
        if prefix != "data:image/png;base64":
            raise RuntimeError("OBS did not return a PNG screenshot")
        raw = base64.b64decode(payload, validate=True)
        with Image.open(io.BytesIO(raw)) as image:
            if image.size != (960, 540):
                raise RuntimeError("unexpected screenshot size")
            if max(ImageStat.Stat(image.convert("RGB")).stddev) > 5:
                with directory.open("xb") as output:
                    output.write(raw)
                return
        time.sleep(1)
    raise RuntimeError("OBS source remained uniform; visual acceptance failed")


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--disposable-guest", action="store_true", required=True)
    p.add_argument("--phase", choices=("install", "verify"), required=True)
    p.add_argument("--obs-password-file", type=Path, required=True)
    p.add_argument("--operator-key-file", type=Path)
    p.add_argument("--obs-port", type=int, default=4455)
    p.add_argument("--api-port", type=int, default=8080)
    p.add_argument("--evidence", type=Path, required=True)
    p.add_argument("--guest-state-file", type=Path, required=True)
    p.add_argument("--source-revision", required=True)
    p.add_argument("--manifest", type=Path, required=True)
    p.add_argument("--previous-manifest", type=Path)
    args = p.parse_args()
    if not SHA.fullmatch(args.source_revision):
        p.error("--source-revision must be the exact 40-character appliance source SHA")
    if args.manifest.parent.resolve() != args.evidence.parent.resolve():
        p.error("manifest and screenshot must share an evidence directory")
    if args.manifest.exists() or args.evidence.exists():
        p.error("refusing to overwrite existing evidence")
    state = guest_state(args.guest_state_file)
    if args.phase == "verify":
        if not args.previous_manifest:
            p.error("--previous-manifest required for verify")
        read_previous(args.previous_manifest, state, args.source_revision)
    elif args.previous_manifest:
        p.error("--previous-manifest only applies to verify")
    if args.phase == "install" and not args.operator_key_file:
        p.error("--operator-key-file required for install")
    obs = OBS(args.obs_port, private_text(args.obs_password_file))
    try:
        obs.idle()
        version = obs.request("GetVersion")["obsVersion"]
        before = obs.request("GetCurrentProgramScene")["currentProgramSceneName"]
        scenes = obs.request("GetSceneList")["scenes"]
        exists = any(s["sceneName"] == SCENE for s in scenes)
        if args.phase == "install":
            if exists:
                raise RuntimeError("test scene already exists; start with a clean disposable guest")
            if "browser_source" not in obs.request("GetInputKindList")["inputKinds"]:
                raise RuntimeError("native OBS Browser Source plugin missing")
            api_install(args.api_port, private_text(args.operator_key_file))
            if obs.request("GetCurrentProgramScene")["currentProgramSceneName"] != before:
                raise RuntimeError("installation unexpectedly switched program")
        elif not exists:
            raise RuntimeError("installed scene missing after guest restart")
        items = obs.request("GetSceneItemList", sceneName=SCENE)["sceneItems"]
        if len(items) != 1 or items[0].get("sourceName") != SOURCE or items[0].get("sceneItemEnabled") is not True:
            raise RuntimeError("test scene does not contain exactly the enabled browser source")
        settings = obs.request("GetInputSettings", inputName=SOURCE)
        if settings.get("inputKind") != "browser_source":
            raise RuntimeError("installed input is not a native Browser Source")
        if (settings["inputSettings"].get("width"), settings["inputSettings"].get("height")) != (1920, 1080):
            raise RuntimeError("unexpected browser source dimensions")
        from urllib.parse import urlsplit, parse_qs
        url = urlsplit(settings["inputSettings"]["url"])
        if url.scheme != "file" or url.netloc or not url.path.endswith("/" + ASSET):
            raise RuntimeError("unexpected installed browser source URL")
        if parse_qs(url.query) != {"title": [TITLE], "subtitle": [SUBTITLE]}:
            raise RuntimeError("custom overlay text not preserved")
        obs.idle()
        try:
            obs.request("SetCurrentProgramScene", sceneName=SCENE)
            time.sleep(3)
            args.evidence.parent.mkdir(parents=True, exist_ok=True)
            capture(obs, args.evidence)
            obs.idle()
        finally:
            obs.idle()
            obs.request("SetCurrentProgramScene", sceneName=before)
        if obs.request("GetCurrentProgramScene")["currentProgramSceneName"] != before:
            raise RuntimeError("original program scene was not restored")
        obs.idle()
        write_evidence(args.manifest, args.evidence, state, args.source_revision, args.phase, version)
        print(f"PASS: native OBS {args.phase} phase; source screenshot is nonuniform; visual review still required")
    finally:
        obs.ws.close()


if __name__ == "__main__":
    main()
