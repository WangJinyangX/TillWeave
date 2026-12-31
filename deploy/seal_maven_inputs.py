"""Seal only public-coordinate Maven JAR/POM inputs for a private local build context."""
import hashlib
import os
from pathlib import Path
import zipfile

from deploy.prepare_maven_scan_cache import regular, valid_component, verify_pom_coordinates, POM_ROOTS
from xml.etree import ElementTree as ET


def checked_source_pom_marker(source, expected):
    marker = source / ".tillweave-pom-sha256"
    if regular(marker).st_size != 65 or marker.read_bytes() != (expected+"\n").encode("ascii"):
        raise ValueError("Cached Maven inputs do not match the candidate source POM")
    return marker.read_bytes()


def sealed_seed(source, dest, expected_pom_sha256=None):
    regular(source, directory=True)
    dest.mkdir(exist_ok=False)
    files = {}
    if expected_pom_sha256 is not None:
        marker = checked_source_pom_marker(source, expected_pom_sha256)
        (dest / ".tillweave-pom-sha256").write_bytes(marker)
    def fail(error):
        raise error

    for folder, dirs, names in os.walk(source, followlinks=False, onerror=fail):
        here = Path(folder)
        for name in sorted(dirs):
            regular(here / name, directory=True)
        for name in sorted(names):
            path = here / name
            if path.suffix not in {".jar", ".pom"}:
                continue  # never copy resolver state, settings, credentials, local logs, or signed URLs
            regular(path)
            rel = path.relative_to(source)
            if (len(rel.parts) < 4 or not all(valid_component(part) for part in rel.parts)
                    or any("." in part for part in rel.parts[:-3])):
                raise ValueError("Noncanonical Maven coordinate path")
            artifact, version = rel.parts[-3:-1]
            prefix = f"{artifact}-{version}"
            if path.stem != prefix and not (path.suffix == ".jar" and path.stem.startswith(prefix + "-")):
                raise ValueError("Coordinate does not match Maven file name")
            data = path.read_bytes()
            if path.suffix == ".pom":
                if len(data)>2*1024*1024 or b"<!DOCTYPE" in data.upper() or b"<!ENTITY" in data.upper():
                    raise ValueError("Unexpected Maven descriptor")
                pom = ET.fromstring(data)
                if pom.tag not in POM_ROOTS:
                    raise ValueError("Not a Maven POM")
                verify_pom_coordinates(pom, rel)
            elif not zipfile.is_zipfile(path):
                raise ValueError("Invalid JAR")
            verified = {}
            for algorithm in ("sha512", "sha256", "sha1"):
                side = path.with_name(path.name + "." + algorithm)
                if not side.exists() and not side.is_symlink():
                    continue
                if regular(side).st_size > 256:
                    raise ValueError("Oversized checksum")
                values = side.read_text("ascii").split()
                expected = hashlib.new(algorithm, data).hexdigest()
                if not values or values[0].lower() != expected:
                    raise ValueError("Dependency checksum mismatch")
                verified[algorithm] = expected
            if not verified:
                raise ValueError("Dependency without a verified checksum: " + rel.as_posix())
            out = dest / rel
            out.parent.mkdir(parents=True, exist_ok=True)
            with out.open("xb") as f:
                f.write(data)
            for alg, digest in verified.items():
                with out.with_name(out.name+"."+alg).open("x", encoding="ascii") as f:
                    f.write(digest+"\n")
            files[rel.as_posix()] = {"sha256": hashlib.sha256(data).hexdigest(), "bytes": len(data),
                                      "repositoryChecksums": verified}
    if not any(x.endswith(".jar") for x in files) or not any(x.endswith(".pom") for x in files):
        raise ValueError("Incomplete Maven input")
    return files
