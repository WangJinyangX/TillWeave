"""Check the single TillWeave application release version against build metadata."""

import json
from pathlib import Path
import re
import sys
import xml.etree.ElementTree as ET

VERSION_PATTERN = re.compile(r"(?:0|[1-9][0-9]*)\.(?:0|[1-9][0-9]*)\.(?:0|[1-9][0-9]*)")
POM = "{http://maven.apache.org/POM/4.0.0}"


def verify_versions(version, pom, package, lock, intended=None):
    if not VERSION_PATTERN.fullmatch(version):
        raise ValueError("Invalid application VERSION")
    project = ET.fromstring(pom)
    if project.tag != POM + "project":
        raise ValueError("Unexpected Maven project metadata")
    if project.findtext(POM + "version") != version:
        raise ValueError("API build version does not match VERSION")
    if (package.get("version") != version or lock.get("version") != version
            or lock.get("packages", {}).get("", {}).get("version") != version):
        raise ValueError("Web build and lock versions do not match VERSION")
    if intended is not None and intended != "v" + version:
        raise ValueError("Candidate version does not match VERSION")
    return "v" + version


def repository_version(root, intended=None):
    return verify_versions(
        (root / "VERSION").read_text(encoding="utf-8").strip(),
        (root / "api/pom.xml").read_text(encoding="utf-8"),
        json.loads((root / "web/package.json").read_text(encoding="utf-8")),
        json.loads((root / "web/package-lock.json").read_text(encoding="utf-8")),
        intended,
    )


if __name__ == "__main__":
    if len(sys.argv) != 2:
        sys.exit("Expected one intended release version (vMAJOR.MINOR.PATCH)")
    print(repository_version(Path(__file__).resolve().parents[1], sys.argv[1]))
