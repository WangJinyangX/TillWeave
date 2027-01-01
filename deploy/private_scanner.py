"""Consume an independently reviewed, private Trivy container without a Docker socket.

The manifest is a local maintenance input, never a publication claim. The existing
host scanner path is unchanged. Adapted to the reviewed /trivy-cache and raw→CDX
contract in ShopMate-AI:10bf1e16e3d9a18b94ed96c097063d20abbca0d6.
"""
from collections import Counter
from datetime import datetime, timezone
import hashlib
import json
import os
from pathlib import Path
import re
import stat
import subprocess
import tempfile
import uuid

from deploy import inspect_candidate as inspect
from deploy.oci_stage import bind, streamed

CACHE = "/trivy-cache"
SHA = re.compile(r"[0-9a-f]{64}")
DIGEST = re.compile(r"sha256:[0-9a-f]{64}")
DB_FILES = {"db": (2, "trivy.db"), "java-db": (1, "trivy-java.db")}
SEVERITIES = "UNKNOWN,LOW,MEDIUM,HIGH,CRITICAL"


def file_identity(st):
    # Windows path lstat and handle fstat may report creation time at different precision;
    # identity, size, modification time and link count suffice with same-handle byte hashing.
    return (st.st_dev, st.st_ino, st.st_mode, st.st_nlink, st.st_size, st.st_mtime_ns)


def regular(st, *, exclusive=False):
    if (not stat.S_ISREG(st.st_mode) or getattr(st, "st_file_attributes", 0) & 0x400
            or exclusive and st.st_nlink != 1):
        raise ValueError("unexpected linked or nonregular scanner input")


def stable_file(path, *, data=False, exclusive=False):
    """Hash and optionally parse these very bytes, never an independently reopened file."""
    before = path.lstat()
    regular(before, exclusive=exclusive)
    with path.open("rb") as f:
        opened = os.fstat(f.fileno())
        regular(opened, exclusive=exclusive)
        if file_identity(before) != file_identity(opened):
            raise ValueError("scanner file changed while opening")
        raw = f.read() if data else None
        digest = hashlib.sha256(raw).hexdigest() if data else hashlib.file_digest(f, "sha256").hexdigest()
        if data and len(raw) != opened.st_size:
            raise ValueError("scanner input is truncated")
        if file_identity(opened) != file_identity(os.fstat(f.fileno())):
            raise ValueError("scanner file changed during read")
    if file_identity(opened) != file_identity(path.lstat()):
        raise ValueError("scanner file changed after read")
    return raw, digest, opened.st_size


def sha(path):
    return stable_file(path)[1]


class DigestReader:
    def __init__(self, source):
        self.source, self.digest, self.count = source, hashlib.sha256(), 0

    def read(self, size=-1):
        raw = self.source.read(size)
        self.digest.update(raw)
        self.count += len(raw)
        return raw


def bind_saved_archive(path, loaded, layers, metadata, *, built):
    """Bind and hash the entire same open archive, including trailing tar bytes, in one pass."""
    before = path.lstat()
    regular(before)
    with path.open("rb") as f:
        opened = os.fstat(f.fileno())
        if file_identity(before) != file_identity(opened):
            raise ValueError("scan archive changed while opening")
        reader = DigestReader(f)
        proof = bind(reader, loaded, layers, metadata, built=built)
        while reader.read(1024*1024):
            pass
        if reader.count != opened.st_size or file_identity(opened) != file_identity(os.fstat(f.fileno())):
            raise ValueError("scan archive changed while reading")
    if file_identity(opened) != file_identity(path.lstat()):
        raise ValueError("scan archive changed after reading")
    return proof, reader.digest.hexdigest(), reader.count


def plain(root, path, *, directory=False):
    """An existing regular file/directory inside the exact private root; reject links before reading."""
    root, path = root.absolute(), path.absolute()
    try:
        rel = path.relative_to(root)
    except ValueError as error:
        raise ValueError("private scanner path outside its root") from error
    current = root
    for part in (None, *rel.parts):
        if part is not None:
            current = current / part
        st = current.lstat()
        if stat.S_ISLNK(st.st_mode) or getattr(st, "st_file_attributes", 0) & 0x400:
            raise ValueError("private scanner path is a link or reparse point")
    if path.resolve(strict=True) != path or not (path.is_dir() if directory else path.is_file()):
        raise ValueError("private scanner path type differs")
    return path


def time_value(value):
    result = datetime.fromisoformat(value.replace("Z", "+00:00"))
    if result.utcoffset() is None:
        raise ValueError("advisory database time has no timezone")
    return result


def parse_manifest(raw):
    data = json.loads(raw)
    if set(data) != {"schemaVersion", "privateUseOnly", "reviewReceiptSha256", "runtime", "databases"}:
        raise ValueError("unexpected private scanner manifest fields")
    if (type(data["schemaVersion"]) is not int or data["schemaVersion"] != 1
            or data["privateUseOnly"] is not True
            or not SHA.fullmatch(data["reviewReceiptSha256"])):
        raise ValueError("missing independently reviewed private-tool identity")
    rt = data["runtime"]
    if (set(rt) != {"root", "config", "orderedDiffIds", "binarySha256", "version"}
            or any(not DIGEST.fullmatch(rt[k]) for k in ("root", "config"))
            or not SHA.fullmatch(rt["binarySha256"]) or rt["version"] != inspect.SCANNER_VERSION
            or not isinstance(rt["orderedDiffIds"], list) or not rt["orderedDiffIds"]
            or not all(DIGEST.fullmatch(x) for x in rt["orderedDiffIds"])):
        raise ValueError("invalid immutable scanner runtime identity")
    databases = data["databases"]
    if set(databases) != set(DB_FILES):
        raise ValueError("expected both actual scanner databases")
    for name, (version, filename) in DB_FILES.items():
        db = databases[name]
        if (set(db) != {"schema", "updatedAt", "nextUpdate", "officialManifestSha256",
                       "officialLayerSha256", "files"} or type(db["schema"]) is not int
                or db["schema"] != version or set(db["files"]) != {"metadata.json", filename}
                or not all(SHA.fullmatch(db[k]) for k in ("officialManifestSha256", "officialLayerSha256"))
                or not time_value(db["updatedAt"]) < time_value(db["nextUpdate"])):
            raise ValueError("invalid database receipt")
        for f in db["files"].values():
            if (set(f) != {"bytes", "sha256"} or type(f["bytes"]) is not int
                    or f["bytes"] <= 0 or not SHA.fullmatch(f["sha256"])):
                raise ValueError("invalid database file receipt")
    return data


def database_state(cache, databases, *, now=None):
    now = datetime.now(timezone.utc) if now is None else now
    state = {}
    for name, (version, filename) in DB_FILES.items():
        expected = databases[name]
        result = {}
        for member in ("metadata.json", filename):
            p = plain(cache, cache / name / member)
            raw, digest, length = stable_file(p, data=member == "metadata.json", exclusive=True)
            item = {"bytes": length, "sha256": digest}
            if item != expected["files"][member]:
                raise ValueError("actual advisory database bytes differ")
            result[member] = item
            if member == "metadata.json":
                m = json.loads(raw)
        if (type(m.get("Version")) is not int or m["Version"] != version
                or m.get("UpdatedAt") != expected["updatedAt"] or m.get("NextUpdate") != expected["nextUpdate"]
                or not time_value(m["UpdatedAt"]) <= now < time_value(m["NextUpdate"])):
            raise ValueError("advisory database expired, future-dated or wrong schema")
        state[name] = {"files": result, "schema": version, "updatedAt": m["UpdatedAt"],
                       "nextUpdate": m["NextUpdate"], "officialManifestSha256": expected["officialManifestSha256"],
                       "officialLayerSha256": expected["officialLayerSha256"]}
    return state


def mount(path, target, *, readonly=False):
    value = str(path)
    if not path.is_absolute() or any(x in value for x in (",", "\r", "\n", '"', "\0")):
        raise ValueError("unsupported scanner bind path")
    return f"type=bind,source={value},target={target}" + (",readonly" if readonly else "")


def command(runtime, cache, label, *mounts):
    if not DIGEST.fullmatch(runtime) or not re.fullmatch(r"[0-9a-f]{32}", label):
        raise ValueError("unexpected scanner runtime/run identity")
    return ["docker", "run", "--rm", "--pull", "never", "--network", "none",
            "--read-only", "--cap-drop", "ALL", "--security-opt", "no-new-privileges",
            "--user", "10001:10001", "--tmpfs", "/tmp:rw,nosuid,nodev",
            "--label", "io.tillweave.scan-run=" + label, "--mount", mount(cache, CACHE),
            *sum((["--mount", v] for v in mounts), []),
            runtime, "--cache-dir", CACHE]


def verify_sbom(raw, cdx, proof):
    metadata = raw.get("Metadata", {})
    if (metadata.get("ImageID") != proof["config"] or metadata.get("DiffIDs") != proof["orderedDiffIds"]
            or not metadata.get("OS", {}).get("Family") or not metadata.get("OS", {}).get("Name")):
        raise ValueError("raw report not bound to actual platform image")
    props = cdx.get("metadata", {}).get("component", {}).get("properties", [])
    image = [x["value"] for x in props if x.get("name") == "aquasecurity:trivy:ImageID"]
    layers = [x["value"] for x in props if x.get("name") == "aquasecurity:trivy:DiffID"]
    if (image != [proof["config"]] or Counter(layers) != Counter(proof["orderedDiffIds"])):
        raise ValueError("converted SBOM image identity differs")
    expected = {(p["Name"], p["Version"]) for row in raw["Results"]
                if row.get("Class") in ("os-pkgs", "lang-pkgs") for p in row.get("Packages", [])}
    actual = {(p.get("name"), p.get("version")) for p in cdx.get("components", [])}
    if not expected or not expected <= actual:
        raise ValueError("converted SBOM actual package coverage differs")


class Scanner:
    def __init__(self, local, manifest, manifest_sha, cache, out):
        self.local = local
        self.manifest = plain(local, manifest)
        self.cache = plain(local, cache, directory=True)
        self.out = plain(local, out, directory=True)
        manifest_raw, actual_sha, _ = stable_file(self.manifest, data=True)
        if (self.cache == self.out or self.cache in self.out.parents or self.out in self.cache.parents
                or not SHA.fullmatch(manifest_sha) or actual_sha != manifest_sha):
            raise ValueError("private scanner manifest/cache identity differs")
        self.data = parse_manifest(manifest_raw)
        self.manifest_sha = manifest_sha
        self.runtime = self.data["runtime"]
        self.label = uuid.uuid4().hex
        self.before = None

    def runtime_identity(self):
        raw = json.loads(subprocess.check_output(["docker", "image", "inspect", self.runtime["root"]]))
        if len(raw) != 1:
            raise ValueError("missing unique private scanner image")
        item = raw[0]
        config = item.get("Config", {})
        if ((item.get("Os"), item.get("Architecture")) != ("linux", "amd64")
                or item.get("RootFS", {}).get("Layers") != self.runtime["orderedDiffIds"]
                or config.get("User") != "10001:10001"
                or config.get("Entrypoint") != ["/usr/local/bin/trivy"]):
            raise ValueError("actual private scanner runtime differs")
        # Desktop may return index/root or config for an image ID; prove actual selected bytes.
        proof = streamed(self.runtime["root"], item["Id"], self.runtime["orderedDiffIds"],
                         {"containerimage.digest": self.runtime["root"],
                          "containerimage.config.digest": self.runtime["config"]}, built=False)
        if proof["config"] != self.runtime["config"]:
            raise ValueError("actual scanner config differs")
        return proof

    def base(self, *mounts):
        return command(self.runtime["root"], self.cache, self.label, *mounts)

    def start(self):
        self.before = database_state(self.cache, self.data["databases"])
        self.proof = self.runtime_identity()
        self.version = json.loads(subprocess.check_output(self.base() + ["version", "--format", "json"]))
        if self.version.get("Version") != self.runtime["version"]:
            raise ValueError("private scanner executable version differs")
        return {"manifestSha256": self.manifest_sha, "reviewReceiptSha256": self.data["reviewReceiptSha256"],
                "runtime": self.runtime, "actualRuntime": self.proof, "version": self.version,
                "dbBefore": self.before, "runLabel": self.label}

    def finish(self):
        if self.before is None:
            raise ValueError("private scanner startup lacked complete database evidence")
        after = database_state(self.cache, self.data["databases"])
        actual = self.runtime_identity()
        stable = ("platformManifest", "config", "compressedLayerDigests", "orderedDiffIds",
                  "buildOutput", "loadedId", "platform")
        if (sha(plain(self.local, self.manifest)) != self.manifest_sha or after != self.before
                or any(actual[k] != self.proof[k] for k in stable)):
            raise ValueError("private scanner/runtime dataset changed during collection")
        return {"manifestSha256": self.manifest_sha, "reviewReceiptSha256": self.data["reviewReceiptSha256"],
                "runtime": self.runtime, "actualRuntime": self.proof, "dbBeforeAfterEqual": True,
                "dbAfter": after, "runLabel": self.label}

    def _scan(self, source, raw_path, *, image=False, source_scan=False, maven_material=False, cdx_path=None):
        # Each container reads only that isolated input and writes only a fresh report folder.
        source = plain(self.out, source, directory=not image)
        if (raw_path.parent != self.out or raw_path.exists() or cdx_path is not None
                and (cdx_path.parent != self.out or cdx_path.exists())):
            raise ValueError("scanner output is not a fresh file in this evidence directory")
        if image:
            if list(source.parent.iterdir()) != [source]:
                raise ValueError("image archive mount must contain only the exact image")
            input_mount, target = mount(source.parent, "/input", readonly=True), "/input/" + source.name
            base = ["image", "--input", target]
        else:
            input_mount, target, base = mount(source, "/input", readonly=True), "/input", ["rootfs" if maven_material else "fs"]
        flags = ["--offline-scan", "--skip-db-update", "--skip-java-db-update", "--no-progress",
                 "--severity", SEVERITIES, "--ignorefile", "/dev/null", "--list-all-pkgs", "--exit-code", "1",
                 "--scanners", "vuln,secret" if image else ("vuln,secret,misconfig" if source_scan else "vuln")]
        if source_scan:
            flags += ["--include-non-failures"]
        with tempfile.TemporaryDirectory(prefix="private-scanner-reports-", dir=self.out) as temp:
            folder = Path(temp)
            cmd = self.base(input_mount, mount(folder, "/reports"))
            args = cmd + base + flags + ["--format", "json", "--output", "/reports/original.json"]
            if not image:
                args.append(target)
            exit_code, _ = inspect.run_scanner(args)
            actual = folder / "original.json"
            # Always retain an actual report (even a failing one) before any parsing or gate result.
            if actual.exists():
                plain(folder, actual).rename(raw_path)
            if not raw_path.is_file() or exit_code not in (0, 1):
                raise ValueError("private scanner execution failed or produced no raw report")
            raw_bytes, raw_sha, _ = stable_file(plain(self.out, raw_path), data=True)
            raw = json.loads(raw_bytes)
            if cdx_path is not None:
                # The exact same JSON supplies the inventory; no second independent image scan.
                raw_copy = folder / "original.json"
                with raw_copy.open("xb") as w:
                    w.write(raw_bytes)
                if sha(plain(folder, raw_copy)) != raw_sha or sha(plain(self.out, raw_path)) != raw_sha:
                    raise ValueError("private scanner raw report changed before conversion")
                result, _ = inspect.run_scanner(cmd + ["convert", "--format", "cyclonedx",
                                                        "--output", "/reports/inventory.json", "/reports/original.json"])
                output = folder / "inventory.json"
                if output.exists():
                    plain(folder, output).rename(cdx_path)
                if (result or not cdx_path.is_file() or sha(plain(folder, raw_copy)) != raw_sha
                        or sha(plain(self.out, raw_path)) != raw_sha):
                    raise ValueError("private scanner SBOM conversion failed or raw report changed")
            return raw, exit_code, target, raw_sha

    def source(self, tracked, path):
        raw, code, target, raw_sha = self._scan(tracked, path, source_scan=True)
        if sha(path) != raw_sha:
            raise ValueError("private scanner source report changed")
        return inspect.summarize_report(raw, raw_sha, code, target)

    def maven(self, directory, path):
        raw, code, target, raw_sha = self._scan(directory, path, maven_material=True)
        if (raw.get("SchemaVersion") != 2 or raw.get("ArtifactType") != "filesystem"
                or raw.get("ArtifactName") != target or raw.get("Trivy", {}).get("Version") != inspect.SCANNER_VERSION):
            raise ValueError("private Maven scan identity differs")
        rows = raw.get("Results", [])
        if not isinstance(rows, list) or not any(r.get("Class") == "lang-pkgs" and r.get("Packages") for r in rows):
            raise ValueError("missing private Maven scan inventory")
        count = sum(len(inspect.finding_rows(r, "Vulnerabilities", "VulnerabilityID")) for r in rows)
        if code != (1 if count else 0):
            raise ValueError("private Maven raw findings and exit differ")
        if sha(path) != raw_sha:
            raise ValueError("private scanner Maven report changed")
        return raw, raw_sha

    def image(self, archive, raw_path, cdx_path, proof):
        raw, code, target, raw_sha = self._scan(archive, raw_path, image=True, cdx_path=cdx_path)
        identity = {"id": proof["config"], "orderedDiffIds": proof["orderedDiffIds"]}
        summary = inspect.summarize_report(raw, raw_sha, code, target, identity)
        cdx_bytes, cdx_sha, _ = stable_file(plain(self.out, cdx_path), data=True)
        verify_sbom(raw, json.loads(cdx_bytes), proof)
        if sha(raw_path) != raw_sha or sha(cdx_path) != cdx_sha:
            raise ValueError("private scanner report or SBOM changed")
        return summary, cdx_sha
