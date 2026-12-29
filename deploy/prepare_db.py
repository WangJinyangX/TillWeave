"""Build and scan the project's exact local DB once, then require that identity for tests."""
import hashlib
import json
import os
from pathlib import Path
import re
import subprocess
import sys

from deploy.inspect_candidate import DIGEST, FINDINGS, SCANNER_VERSION, scan

ROOT = Path(__file__).resolve().parents[1]
RECIPE = ROOT / "deploy/docker/postgres"
INPUTS = (".dockerignore", "Dockerfile", "expected-selected.go.sum", "fetch-inputs.sh", "inputs.lock.tsv",
          "licenses.sha256", "licenses/busybox-LICENSE", "licenses/go1.27.5-LICENSE", "licenses/go1.27.5-PATENTS",
          "licenses/gosu-1.20-LICENSE", "licenses/krb5-NOTICE", "licenses/moby-sys-user-v0.4.1-LICENSE",
          "licenses/x-sys-v0.51.0-LICENSE", "licenses/x-sys-v0.51.0-PATENTS")
HEX = re.compile(r"[0-9a-f]{64}")


def recipe_digest(recipe=RECIPE):
    files = {p.relative_to(recipe).as_posix() for p in recipe.rglob("*") if p.is_file()}
    if files != set(INPUTS) or any((recipe / f).is_symlink() for f in INPUTS):
        raise ValueError("Unexpected shared database recipe inputs")
    return hashlib.sha256("".join(f"{name} {hashlib.sha256((recipe / name).read_bytes()).hexdigest()}\n"
                                  for name in sorted(INPUTS)).encode()).hexdigest()


def docker(*args):
    return subprocess.run(["docker", *args], check=True, stdout=subprocess.PIPE, text=True).stdout.strip()


def identity(ref, inspect=docker):
    raw = json.loads(inspect("image", "inspect", "--format", '{{json .}}', ref))
    if not isinstance(raw, dict) or not isinstance(raw.get("RootFS"), dict):
        raise ValueError("Malformed prepared database image inspection")
    image, layers = raw.get("Id"), raw["RootFS"].get("Layers")
    if (raw.get("Os") != "linux" or raw.get("Architecture") != "amd64" or
            not isinstance(image, str) or not DIGEST.fullmatch(image) or not isinstance(layers, list)
            or not layers or any(not isinstance(layer, str) or not DIGEST.fullmatch(layer) for layer in layers)):
        raise ValueError("Missing prepared database image identity")
    return {"ref": ref, "id": image, "orderedDiffIds": layers}


def verified_ref(image):
    if not isinstance(image, str) or not DIGEST.fullmatch(image):
        raise ValueError("Invalid built database ID")
    return "tillweave-postgres-verified:sha-" + image.removeprefix("sha256:")


def check_scan(summary):
    keys = {"reportSha256", "exitCode", "resultCount", "packageCounts", "configurationChecks", "findingCounts", "status"}
    if (not isinstance(summary, dict) or set(summary) != keys or summary["status"] != "clear"
            or type(summary["exitCode"]) is not int or summary["exitCode"] != 0
            or not isinstance(summary["reportSha256"], str) or not HEX.fullmatch(summary["reportSha256"])
            or type(summary["resultCount"]) is not int or summary["resultCount"] <= 0
            or not isinstance(summary["packageCounts"], dict) or set(summary["packageCounts"]) != {"os-pkgs", "lang-pkgs"}
            or any(type(n) is not int or n < 0 for n in summary["packageCounts"].values())
            or min(summary["packageCounts"].values()) <= 0
            or not isinstance(summary["findingCounts"], dict) or set(summary["findingCounts"]) != set(FINDINGS)
            or any(type(n) is not int or n != 0 for n in summary["findingCounts"].values())
            or not isinstance(summary["configurationChecks"], dict)
            or set(summary["configurationChecks"]) != {"passed", "failed"}
            or any(type(n) is not int or n != 0 for n in summary["configurationChecks"].values())):
        raise ValueError("Database scan did not pass the unchanged full image gate")


def require(receipt, expected_recipe, inspect=docker):
    if (not isinstance(receipt, dict) or set(receipt) != {"schemaVersion", "recipeSHA256", "scannerVersion", "image", "scan"}
            or type(receipt["schemaVersion"]) is not int or receipt["schemaVersion"] != 1
            or receipt["recipeSHA256"] != expected_recipe or receipt["scannerVersion"] != SCANNER_VERSION):
        raise ValueError("Database receipt does not describe this recipe and scanner")
    check_scan(receipt["scan"])
    image = receipt["image"]
    if not isinstance(image, dict) or set(image) != {"ref", "id", "orderedDiffIds"} or image["ref"] != verified_ref(image["id"]):
        raise ValueError("Database receipt image reference is not its scoped content tag")
    if identity(image["ref"], inspect) != image:
        raise ValueError("Verified database local tag no longer selects the scanned image")
    return image


def raw_report_path(receipt):
    return receipt.with_name(receipt.name + ".trivy.json")


def verify_raw(path, summary):
    if path.is_symlink() or not path.is_file():
        raise ValueError("Missing original database scan")
    with path.open("rb") as stream:
        if hashlib.file_digest(stream, "sha256").hexdigest() != summary["reportSha256"]:
            raise ValueError("Original database scan digest mismatch")


def prepare(scanner, output):
    source = recipe_digest()
    raw_path = raw_report_path(output)
    if any(p.exists() or p.is_symlink() for p in (output, raw_path)):
        raise ValueError("Choose a new private database receipt path")
    # No alternate pulls or old tags: capture the actual build result and scan that exact local image.
    built = docker("build", "--quiet", "--platform", "linux/amd64", str(RECIPE))
    ref = verified_ref(built)
    docker("tag", built, ref)
    selected = identity(ref)
    if selected["id"] != built:
        raise ValueError("Actual database build identity changed")
    # Keep the actual raw report beside the private receipt, including failed/findings scans.
    summary = scan(scanner, "image", ref, raw_path, selected, stage="db")
    check_scan(summary)
    verify_raw(raw_path, summary)
    if source != recipe_digest() or identity(ref) != selected:
        raise ValueError("Database recipe or image changed during scan")
    receipt = {"schemaVersion": 1, "recipeSHA256": source, "scannerVersion": SCANNER_VERSION,
               "image": selected, "scan": summary}
    with output.open("x", encoding="utf-8") as stream:
        json.dump(receipt, stream, indent=2)
        stream.write("\n")
    print("Verified local database scan and identity; private receipt written")


def load_required(path, inspect=docker):
    receipt = Path(path)
    data = json.loads(receipt.read_text(encoding="utf-8"))
    selected = require(data, recipe_digest(), inspect)
    verify_raw(raw_report_path(receipt), data["scan"])
    return selected


def main(argv):
    if len(argv) == 3 and argv[0] == "prepare":
        prepare(argv[1], Path(argv[2]))
    elif argv and argv[0] in ("ref", "id") and len(argv) == 1:
        image = load_required(os.environ["TW_DB_VERIFICATION"])
        print(image[argv[0]])
    elif len(argv) >= 2 and argv[0] == "containers":
        image = load_required(os.environ["TW_DB_VERIFICATION"])
        for container in argv[1:]:
            if not re.fullmatch(r"[0-9a-f]{12,64}", container) or docker("inspect", "--format", "{{.Image}}", container) != image["id"]:
                raise ValueError("Actual DB test container is not the scanned image")
        print("Verified actual database test container identities")
    else:
        raise ValueError("Prepare an isolated DB receipt before tests")


if __name__ == "__main__":
    try:
        main(sys.argv[1:])
    except (KeyError, ValueError, OSError, TypeError, subprocess.CalledProcessError):
        sys.exit("Database verification missing or failed; no database test may proceed. See CONTRIBUTING.md.")
