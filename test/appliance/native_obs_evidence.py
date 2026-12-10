"""Non-secret evidence contract for the opt-in graphical OBS acceptance test."""
import hashlib
import json
from pathlib import Path
import re
import uuid

SHA = re.compile(r"[0-9a-f]{40}")
DIGEST = re.compile(r"[0-9a-f]{64}")


def guest_state(path):
    raw = json.loads(Path(path).read_text(encoding="utf-8"))
    if set(raw) != {"bootId", "machineIdSha256"}:
        raise ValueError("guest state must contain only boot ID and machine ID hash")
    boot_id = str(uuid.UUID(raw["bootId"]))
    identity = raw["machineIdSha256"]
    if not isinstance(identity, str) or not DIGEST.fullmatch(identity):
        raise ValueError("invalid guest identity hash")
    return {"bootId": boot_id, "machineIdSha256": identity}


def read_previous(path, state, revision):
    previous = json.loads(Path(path).read_text(encoding="utf-8"))
    if previous.get("schemaVersion") != 1 or previous.get("phase") != "install":
        raise ValueError("expected completed installation evidence")
    if previous.get("sourceRevision") != revision:
        raise ValueError("source revision changed between phases")
    if previous.get("guest", {}).get("machineIdSha256") != state["machineIdSha256"]:
        raise ValueError("verification must use the same disposable guest")
    if previous.get("guest", {}).get("bootId") == state["bootId"]:
        raise ValueError("guest has not rebooted since installation")
    image = Path(path).parent / previous["screenshot"]
    if image.name != previous["screenshot"] or not DIGEST.fullmatch(previous.get("screenshotSha256", "")):
        raise ValueError("invalid screenshot evidence reference")
    if hashlib.sha256(image.read_bytes()).hexdigest() != previous["screenshotSha256"]:
        raise ValueError("installation screenshot integrity mismatch")
    return previous


def write_evidence(path, screenshot, state, revision, phase, version):
    path, screenshot = Path(path), Path(screenshot)
    if not SHA.fullmatch(revision):
        raise ValueError("expected exact source revision")
    if path.parent.resolve() != screenshot.parent.resolve():
        raise ValueError("manifest and screenshot must share an evidence directory")
    payload = {
        "schemaVersion": 1,
        "phase": phase,
        "sourceRevision": revision,
        "guest": state,
        "obsVersion": version,
        "screenshot": screenshot.name,
        "screenshotSha256": hashlib.sha256(screenshot.read_bytes()).hexdigest(),
        "nonuniformCapture": True,
        "visualReviewRequired": True,
    }
    with path.open("x", encoding="utf-8") as output:
        json.dump(payload, output, indent=2)
        output.write("\n")
