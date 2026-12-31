"""Build the reviewed Lightning CSS Node binding from its actual release sources.

The original archive and its unmodified feature selection are part of the proof;
the six Cargo entries are the only source change. No native download is relabelled.
"""
import argparse
from collections import defaultdict
import hashlib
import json
import os
from pathlib import Path, PurePosixPath
import re
import shutil
import stat
import subprocess
import sys
import tomllib
import zipfile

BASE = Path(__file__).resolve().parent
RECIPE = json.loads((BASE / "materials.json").read_bytes())


def require(value, note):
    if not value:
        raise ValueError(note)


def sha(path):
    with Path(path).open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def apply_updates(original, recipe):
    require(hashlib.sha256(original).hexdigest() == recipe["lockBefore"], "Original public Cargo.lock differs")
    text = original.decode("utf8")
    packages = tomllib.loads(text)["package"]
    for row in recipe["updates"]:
        old = [p for p in packages if p["name"] == row["name"] and p["version"] == row["from"]]
        require(len(old) == 1 and old[0].get("checksum") == row["fromSHA256"], "Original package identity differs")
        def block(version, digest):
            return '\n'.join([f'name = "{row["name"]}"', f'version = "{version}"',
                              'source = "registry+https://github.com/rust-lang/crates.io-index"', f'checksum = "{digest}"'])
        source = block(row["from"], row["fromSHA256"])
        require(text.count(source) == 1, "Expected one unchanged registry record")
        text = text.replace(source, block(row["to"], row["toSHA256"]))
    result = text.encode("utf8")
    require(hashlib.sha256(result).hexdigest() == recipe["lockAfter"], "Computed lock differs from measured resolution")
    return result


def prepare(archive, source):
    require(archive.stat().st_size == RECIPE["sourceBytes"] and sha(archive) == RECIPE["sourceSHA256"], "Source archive differs")
    source.mkdir(parents=True, exist_ok=False)
    prefix = "lightningcss-" + RECIPE["revision"]
    with zipfile.ZipFile(archive) as z:
        require(z.testzip() is None, "Public source CRC differs")
        seen = set()
        for member in z.infolist():
            raw = member.filename
            p = PurePosixPath(raw)
            require(not p.is_absolute() and p.parts[0] == prefix and not any(v in {".", ".."} or ":" in v for v in p.parts) and "\\" not in raw and not stat.S_ISLNK(member.external_attr >> 16), "Unexpected entry in pinned source archive")
            if member.is_dir():
                continue
            require(len(p.parts) > 1 and raw not in seen, "Duplicate public source file")
            seen.add(raw)
            out = source.joinpath(*p.parts[1:])
            require(out.resolve().is_relative_to(source.resolve()), "Source path outside work directory")
            out.parent.mkdir(parents=True, exist_ok=True)
            with z.open(member) as a, out.open("xb") as b:
                shutil.copyfileobj(a, b)
    require(sha(source / "LICENSE") == RECIPE["sourceLicenseSHA256"], "Source licence differs")
    lock = source / "Cargo.lock"
    lock.write_bytes(apply_updates(lock.read_bytes(), RECIPE))


def graph(raw):
    result = {}
    for line in raw.decode("utf8").splitlines():
        # Cargo's {p} contains paths only for workspace members; {f} is the feature list.
        m = re.fullmatch(r"([a-zA-Z0-9_+-]+) v([0-9][0-9A-Za-z.+-]*)(?: \(.*?\))?\|([^ ]*)(?: \(\*\))?", line)
        require(m, "Unexpected Cargo resolver output")
        key = (m[1], m[2])
        # Cargo may resolve the same crate separately as a host build dependency and a target library.
        result.setdefault(key, set()).add(m[3])
    return [[n, v, sorted(variants)] for (n, v), variants in sorted(result.items())]


def build(source, evidence, abi, output):
    target = RECIPE["abiTargets"][abi]
    require(sys.platform == "linux" and not output.exists() and sha(source/"Cargo.lock") == RECIPE["lockAfter"], "Use fresh Linux output and verified patched source")
    require(os.environ.get("CARGO_HOME") and os.environ.get("CARGO_TARGET_DIR"), "Set isolated Cargo source/target directories")
    evidence.mkdir(parents=True, exist_ok=False)
    def cmd(*argv):
        return subprocess.check_output(argv, cwd=source)
    rustc, cargo = cmd("rustc", "-vV"), cmd("cargo", "-Vv")
    require(cargo.splitlines()[0].startswith(("cargo " + RECIPE["compiler"] + " ").encode()), "Unreviewed Cargo tool")
    require(rustc.splitlines()[0].startswith(("rustc " + RECIPE["compiler"] + " ").encode()), "Unreviewed Rust compiler")
    (evidence/"rustc.txt").write_bytes(rustc); (evidence/"cargo.txt").write_bytes(cargo)
    raw = cmd("cargo","tree","--locked","--target",target,"-p","lightningcss_node",
              "-e","normal,build","--prefix","none","--format","{p}|{f}")
    actual = graph(raw)
    require(len(actual) == RECIPE["normalBuildSelected"] and hashlib.sha256(json.dumps(actual,separators=(",",":")).encode()).hexdigest() == RECIPE["normalBuildGraphSHA256"], "Actual normal/build graph or preserved features differ")
    (evidence/"normal-build-tree.txt").write_bytes(raw)
    (evidence/"selected-public.json").write_text(json.dumps(actual,indent=2)+"\n",encoding="utf8")
    # Request workspace identity only: unrelated development crates must not be
    # downloaded merely to label the compiler's actual input inventory.
    metadata = cmd("cargo","metadata","--locked","--no-deps","--format-version","1")
    (evidence/"cargo-metadata.json").write_bytes(metadata)
    packages = {p["id"]:(p["name"],p["version"]) for p in json.loads(metadata)["packages"]}
    log = evidence/"compiler.jsonl"
    with log.open("xb") as file:
        result=subprocess.run(["cargo","build","--locked","--release","--target",target,"-p","lightningcss_node","-j","2","--message-format=json-render-diagnostics"],stdout=file,cwd=source)
    if result.returncode:
        # The runner keeps BuildKit diagnostics in its controlled encrypted evidence.
        with log.open(encoding="utf8") as raw:
            for line in raw:
                row=json.loads(line)
                if row.get("reason")=="compiler-message" and row.get("message",{}).get("level")=="error":
                    print(row["message"].get("rendered") or row["message"].get("message"),file=sys.stderr)
        raise ValueError(f"Cargo failed (exit {result.returncode}); no package was installed")
    compiled=defaultdict(list); binaries=[]
    for line in log.read_bytes().splitlines():
        row=json.loads(line)
        if row.get("reason")!="compiler-artifact":
            continue
        if row["package_id"] in packages:
            name,version=packages[row["package_id"]]
        else:
            path=Path(row["manifest_path"]).resolve()
            require(path.name=="Cargo.toml" and path.is_relative_to((Path(os.environ["CARGO_HOME"])/"registry"/"src").resolve()), "Unknown compiler source manifest")
            package=tomllib.loads(path.read_text(encoding="utf8"))["package"]
            name,version=package["name"],package["version"]
            require(isinstance(name,str) and isinstance(version,str), "Incomplete resolved crate manifest")
        compiled[(name,version)].append(sorted(row["features"]))
        if name=="lightningcss_node" and "cdylib" in row["target"]["crate_types"]:
            binaries.extend(Path(f) for f in row["filenames"] if f.endswith(".so"))
    require({(n,v) for n,v,_ in actual} == set(compiled), "Compiled packages differ from selected resolver graph")
    for name,version,expected in actual:
        # A host proc macro can use a different enabled feature set than the same
        # crate in the target. Compare variants, not the union of both.
        actual_features = {",".join(sorted(fs)) for fs in compiled[name,version]}
        expected_features = {",".join(sorted(fs.split(","))) for fs in expected}
        require(actual_features == expected_features, f"Compiled feature set differs: {name} {version}")
        if name=="rkyv":
            require(all(f==RECIPE["unchangedRkyvFeatures"] for f in compiled[name,version]),"Actual rkyv compilation features changed")
    require(len(binaries)==1 and binaries[0].is_file(), "Actual cdylib missing")
    output.parent.mkdir(parents=True,exist_ok=True);shutil.copyfile(binaries[0],output)
    with output.open("rb") as f:
        require(f.read(4)==b"\x7fELF", "Actual ELF binding required")
    shutil.copyfile(source/"Cargo.lock",evidence/"Cargo.lock");shutil.copyfile(source/"LICENSE",evidence/"LICENSE")
    registries={(p["name"],p["version"]):p["checksum"] for p in tomllib.loads((source/"Cargo.lock").read_text(encoding="utf8"))["package"] if "checksum" in p}
    by_name={f"{n}-{v}.crate":(n,v,h) for (n,v),h in registries.items()}
    fetched={}
    for archive in (Path(os.environ["CARGO_HOME"])/"registry"/"cache").glob("*/*.crate"):
        require(archive.name in by_name and archive.name not in fetched, "Unbound registry material")
        n,v,expected=by_name[archive.name];digest=sha(archive)
        require(digest==expected, "Registry bytes differ from reviewed Cargo.lock")
        fetched[archive.name]={"name":n,"version":v,"sha256":digest,"compiled":(n,v) in compiled}
    require({(n,v) for n,v in compiled if (n,v) in registries} <= {(r["name"],r["version"]) for r in fetched.values()}, "Missing actual compiler inputs")
    (evidence/"physical-crates.json").write_text(json.dumps(fetched,indent=2,sort_keys=True)+"\n",encoding="utf8")
    record={"sourceArchive":RECIPE["sourceSHA256"],"sourceRev":RECIPE["revision"],"sourceLicense":RECIPE["sourceLicenseSHA256"],
            "originalLock":RECIPE["lockBefore"],"maintainedLock":sha(source/"Cargo.lock"),"target":target,"compiler":RECIPE["compiler"],
            "actualCompiled":[[n,v,rows] for (n,v),rows in sorted(compiled.items())],"nativeSha256":sha(output),"nativeBytes":output.stat().st_size,
            "materials":{p.name:sha(p) for p in sorted(evidence.iterdir())}}
    (evidence/"receipt.json").write_text(json.dumps(record,indent=2)+"\n",encoding="utf8")


if __name__=="__main__":
    p=argparse.ArgumentParser(description=__doc__);p.add_argument("archive",type=Path);p.add_argument("source",type=Path)
    p.add_argument("--abi",choices=tuple(RECIPE["abiTargets"]));p.add_argument("--evidence",type=Path);p.add_argument("--output",type=Path)
    args=p.parse_args();source=args.source.resolve();prepare(args.archive.resolve(),source)
    if args.abi:
        if not (args.evidence and args.output):
            p.error("--abi requires --evidence and --output")
        build(source,args.evidence.resolve(),args.abi,args.output.resolve())
