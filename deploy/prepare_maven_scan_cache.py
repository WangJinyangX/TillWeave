"""Prepare a private Maven POM cache from the exact trusted standard CI cache."""
import hashlib
import os
from pathlib import Path
import re
import stat
import sys
import xml.etree.ElementTree as ET

COMPONENT = re.compile(r"[A-Za-z0-9_+.-]{1,160}")
CACHE_KEY = re.compile(r"maven-Linux-X64-[0-9a-f]{64}")
MAX_ENTRIES = 20000
MAX_POMS = 2000
MAX_POM_BYTES = 2 * 1024 * 1024
MAX_TOTAL_BYTES = 64 * 1024 * 1024
POM_ROOTS = {"project", "{http://maven.apache.org/POM/4.0.0}project"}


def require_exact_cache(hit, primary, matched, expected):
    if (hit != "true" or not CACHE_KEY.fullmatch(expected)
            or primary != expected or matched != expected):
        raise ValueError("Exact standard Maven cache required")


def regular(path, directory=False):
    info = path.lstat()
    if (stat.S_ISLNK(info.st_mode)
            or getattr(info, "st_file_attributes", 0) & getattr(stat, "FILE_ATTRIBUTE_REPARSE_POINT", 0)
            or (directory and not stat.S_ISDIR(info.st_mode))
            or (not directory and (not stat.S_ISREG(info.st_mode) or info.st_nlink != 1))):
        raise ValueError("Unexpected cached file type")
    return info


def valid_component(part):
    return (part not in (".", "..") and COMPONENT.fullmatch(part)
            and not part.endswith(".") and not part.startswith("."))


def verify_pom_coordinates(project, relative):
    namespace = project.tag.removesuffix("project")

    def one(element, name):
        if element is None:
            return None
        matches = element.findall(namespace + name)
        if len(matches) > 1:
            raise ValueError("Ambiguous Maven POM coordinate")
        if not matches:
            return None
        child = matches[0]
        if list(child):
            raise ValueError("Unexpected Maven POM coordinate content")
        return (child.text or "").strip()

    parent_nodes = project.findall(namespace + "parent")
    property_nodes = project.findall(namespace + "properties")
    if len(parent_nodes) > 1 or len(property_nodes) > 1:
        raise ValueError("Ambiguous Maven POM coordinate inheritance")
    parent = parent_nodes[0] if parent_nodes else None
    properties = property_nodes[0] if property_nodes else None

    def resolve(value):
        if value is None:
            raise ValueError("Missing Maven POM coordinate")

        def expand(match):
            literal = one(properties, match.group(1))
            if literal is None or "${" in literal:
                raise ValueError("Unverified Maven POM coordinate expression")
            return literal

        value = re.sub(r"\$\{([A-Za-z0-9_.-]+)\}", expand, value)
        if "${" in value or not value or not COMPONENT.fullmatch(value):
            raise ValueError("Unverified Maven POM coordinate")
        return value

    group = one(project, "groupId")
    version = one(project, "version")
    actual = (
        resolve(group if group is not None else one(parent, "groupId")),
        resolve(one(project, "artifactId")),
        resolve(version if version is not None else one(parent, "version")),
    )
    group_parts = relative.parts[:-3]
    if any("." in part for part in group_parts):
        raise ValueError("Noncanonical Maven group path")
    expected = (".".join(group_parts), relative.parts[-3], relative.parts[-2])
    if actual != expected:
        raise ValueError("Maven POM coordinate does not match cache path")


def checked_pom(path, relative):
    if (len(relative.parts) < 4
            or path.name != relative.parts[-3] + "-" + relative.parts[-2] + ".pom"):
        raise ValueError("Unexpected Maven POM location")
    if not 0 < regular(path).st_size <= MAX_POM_BYTES:
        raise ValueError("Unexpected Maven POM size")
    data = path.read_bytes()
    if not 0 < len(data) <= MAX_POM_BYTES:
        raise ValueError("Unexpected Maven POM size")
    if b"<!DOCTYPE" in data.upper() or b"<!ENTITY" in data.upper():
        raise ValueError("Unexpected Maven POM declaration")
    project = ET.fromstring(data)
    if project.tag not in POM_ROOTS:
        raise ValueError("Unexpected Maven POM root")
    verify_pom_coordinates(project, relative)
    verified = False
    for algorithm in ("sha256", "sha1"):
        sidecar = path.with_name(path.name + "." + algorithm)
        if not sidecar.exists():
            if sidecar.is_symlink():
                raise ValueError("Unexpected cached checksum type")
            continue
        if not 0 < regular(sidecar).st_size <= 256:
            raise ValueError("Unexpected Maven checksum size")
        tokens = sidecar.read_text(encoding="ascii").strip().split()
        if not tokens:
            raise ValueError("Missing Maven checksum value")
        declared = tokens[0]
        if declared.lower() != hashlib.new(algorithm, data).hexdigest():
            raise ValueError("Maven cache checksum mismatch")
        verified = True
    if not verified:
        raise ValueError("Missing Maven POM checksum")
    return data


def prepared_poms(source, home):
    source, home = Path(source), Path(home)
    regular(source, directory=True)
    if home.exists() or home.is_symlink():
        raise ValueError("Private Maven home must be fresh")
    regular(home.parent, directory=True)
    plan = []
    entries = total = 0

    def walk_error(error):
        raise error

    for folder, directories, files in os.walk(source, followlinks=False, onerror=walk_error):
        entries += len(directories) + len(files)
        if entries > MAX_ENTRIES:
            raise ValueError("Maven cache exceeds entry budget")
        for name in directories:
            if not valid_component(name):
                raise ValueError("Unexpected Maven cache directory")
            regular(Path(folder) / name, directory=True)
        for name in files:
            path = Path(folder) / name
            if not valid_component(name):
                raise ValueError("Unexpected Maven cache filename")
            regular(path)
            if name.endswith(".pom"):
                relative = path.relative_to(source)
                data = checked_pom(path, relative)
                total += len(data)
                plan.append((relative, data))
                if len(plan) > MAX_POMS or total > MAX_TOTAL_BYTES:
                    raise ValueError("Maven POM cache exceeds budget")
            elif not (name in ("_remote.repositories", "resolver-status.properties")
                      or name.endswith((".jar", ".sha1", ".sha256", ".sha512", ".md5", ".asc", ".lastUpdated"))
                      or re.fullmatch(r"maven-metadata(?:-[A-Za-z0-9_+.-]+)?\.xml", name)):
                raise ValueError("Unexpected Maven cache file")
    if not plan:
        raise ValueError("Empty Maven POM cache")
    repository = home / ".m2" / "repository"
    repository.mkdir(parents=True, exist_ok=False, mode=0o700)
    manifest = hashlib.sha256()
    for relative, data in sorted(plan, key=lambda row: row[0].as_posix()):
        target = repository / relative
        target.parent.mkdir(parents=True, exist_ok=True)
        with target.open("xb") as stream:
            stream.write(data)
        manifest.update(relative.as_posix().encode("ascii") + b"\0")
        manifest.update(hashlib.sha256(data).digest())
    return manifest.hexdigest()


def main(home):
    require_exact_cache(*(os.environ[name] for name in (
        "MAVEN_CACHE_HIT", "MAVEN_CACHE_PRIMARY", "MAVEN_CACHE_MATCHED", "MAVEN_CACHE_EXPECTED")))
    root = Path(__file__).resolve().parents[1]
    for relative in ("api", "api/target", "api/target/maven-dependencies"):
        regular(root / relative, directory=True)
    print(prepared_poms(root / "api/target/maven-dependencies", home))


if __name__ == "__main__":
    try:
        main(*sys.argv[1:])
    except (ValueError, KeyError, OSError, TypeError, IndexError, ET.ParseError):
        sys.exit("Exact standard Maven POM cache preparation failed")
