"""Non-secret evidence contract for the opt-in graphical OBS acceptance test."""
import hashlib
import json
from pathlib import Path
import re
import uuid

SHA = re.compile(r"[0-9a-f]{40}")
DIGEST = re.compile(r"[0-9a-f]{64}")


def validate_guest(raw):
    if not isinstance(raw, dict) or set(raw) != {"bootId", "machineIdSha256"}:
        raise ValueError("guest state must contain only boot ID and machine ID hash")
    if not isinstance(raw["bootId"], str):
        raise ValueError("invalid guest boot ID")
    boot_id = str(uuid.UUID(raw["bootId"]))
    identity = raw["machineIdSha256"]
    if not isinstance(identity, str) or not DIGEST.fullmatch(identity):
        raise ValueError("invalid guest identity hash")
    return {"bootId": boot_id, "machineIdSha256": identity}


def guest_state(path):
    return validate_guest(json.loads(Path(path).read_text(encoding="utf-8")))


def read_previous(path, state, revision):
    state = validate_guest(state)
    previous = json.loads(Path(path).read_text(encoding="utf-8"))
    if not isinstance(previous, dict) or previous.get("schemaVersion") != 1 or previous.get("phase") != "install":
        raise ValueError("expected completed installation evidence")
    if previous.get("sourceRevision") != revision:
        raise ValueError("source revision changed between phases")
    prior_guest = validate_guest(previous.get("guest"))
    if prior_guest["machineIdSha256"] != state["machineIdSha256"]:
        raise ValueError("verification must use the same disposable guest")
    if prior_guest["bootId"] == state["bootId"]:
        raise ValueError("guest has not rebooted since installation")
    name = previous.get("screenshot")
    digest = previous.get("screenshotSha256")
    if not isinstance(name, str) or not name or Path(name).name != name or not name.endswith(".png") or not isinstance(digest, str) or not DIGEST.fullmatch(digest):
        raise ValueError("invalid screenshot evidence reference")
    if previous.get("nonuniformCapture") is not True or previous.get("visualReviewRequired") is not True:
        raise ValueError("missing capture evidence flags")
    image = Path(path).parent / name
    if image.is_symlink() or not image.is_file():
        raise ValueError("screenshot must be a local regular file")
    if hashlib.sha256(image.read_bytes()).hexdigest() != previous["screenshotSha256"]:
        raise ValueError("installation screenshot integrity mismatch")
    return previous


def write_evidence(path, screenshot, state, revision, phase, version):
    path, screenshot = Path(path), Path(screenshot)
    state = validate_guest(state)
    if phase not in ("install", "verify") or not isinstance(version, str) or not version.strip():
        raise ValueError("invalid evidence phase or OBS version")
    if screenshot.is_symlink() or not screenshot.is_file() or screenshot.suffix != ".png":
        raise ValueError("screenshot must be a local regular PNG file")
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
