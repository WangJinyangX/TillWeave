"""Build and inspect one local release graph; private raw evidence never becomes a public asset.

Run from the primary, clean, reviewed checkout. Outputs remain in an ignored local directory.
An evidence receipt cannot authorize publication; licenses, alerts and business gates are separate.
"""
import argparse
import hashlib
import json
import os
from pathlib import Path
import re
import subprocess
import tarfile
import tempfile
import zipfile
from datetime import datetime, timezone

from deploy import inspect_candidate as inspect
from deploy.seal_maven_inputs import sealed_seed
from deploy.oci_stage import streamed as verified_archive
from deploy.private_scanner import Scanner as PrivateScanner, bind_saved_archive, sha as stable_sha
from deploy.stage_edges import verify_copies
from deploy import maven_launcher, web_tool_closure

RECIPES = {
    "api": ("api", "Dockerfile", ("build", None)),
    "api-test": ("api", "Dockerfile.test", (None,)),
    "web": ("web", "Dockerfile", ("css-gnu", "css-musl", "build", None)),
    "worker": ("worker", "Dockerfile", (None,)),
    "worker-test": ("worker", "Dockerfile.test", (None,)),
    "agent": ("agent", "Dockerfile", (None,)),
    "db": ("deploy/docker/postgres", "Dockerfile", ("fetch", "compiler", None))
}
FROM = re.compile(r"^FROM\s+([^\s]+@sha256:[0-9a-f]{64})(?:\s+AS\s+([A-Za-z0-9_-]+))?\s*$", re.I)
SHA = re.compile(r"^[0-9a-f]{40}$")
RUNTIME = {"api", "web", "worker", "agent", "db"}


def save(path, data):
    with path.open("x", encoding="utf-8", newline="\n") as stream:
        json.dump(data, stream, indent=2, ensure_ascii=False, sort_keys=True)
        stream.write("\n")


def file_sha(path):
    with path.open("rb") as f:
        return hashlib.file_digest(f, "sha256").hexdigest()


def capture(args, **kwargs):
    return subprocess.run(args, check=True, stdout=subprocess.PIPE, **kwargs).stdout


def stamp():
    return datetime.now(timezone.utc).isoformat()


def plan(root, source, version, seed):
    if not SHA.fullmatch(source) or not re.fullmatch(r'v[0-9]+\.[0-9]+\.[0-9]+', version):
        raise ValueError("invalid candidate identity")
    targets, bases = {}, {}
    for component, (context, file, expected) in RECIPES.items():
        recipe = root / context / file
        lines = [line for line in recipe.read_text(encoding="utf-8").splitlines()
                 if line.lstrip().upper().startswith("FROM ")]
        parsed = [FROM.fullmatch(line.strip()) for line in lines]
        if not all(parsed) or tuple(match[2] for match in parsed) != expected:
            raise ValueError(f"{component}: new or unpinned stage needs an explicit coverage decision")
        for match in parsed:
            base, stage = match.groups()
            key = component + ("-"+stage if stage else "")
            bases[base] = base.split("@")[1]
            ref = f"tillweave-stage-{key}:sha-{source}"
            target = {"context": str((root/context).resolve()), "dockerfile": file,
                      "platforms": ["linux/amd64"], "tags": [ref],
                      "labels": {"org.opencontainers.image.source":inspect.SOURCE_URL,
                                 "org.opencontainers.image.revision":source,
                                 "org.opencontainers.image.version":version}}
            if stage:
                target["target"] = stage
            # Override the Dockerfile's named COPY/RUN mount with that very target in this Bake invocation.
            # Merely requesting the stages as sibling builds does not establish this edge.
            edges = {"api":{"build":"target:api-build"},"web":{"build":"target:web-build"},
                     "web-build":{"css-musl":"target:web-css-musl"},
                     "db-compiler":{"fetch":"target:db-fetch"},
                     "db":{"fetch":"target:db-fetch","compiler":"target:db-compiler"}}
            if key in edges:
                target["contexts"] = edges[key]
            if component == "api-test":
                target["contexts"] = {"mavenrepo":str(seed.resolve())}
            targets[key] = {"target":target,"recipe":f"{context}/{file}",
                            "recipeSha256":file_sha(recipe),"base":base}
    return targets, bases


def image_info(ref):
    raw = json.loads(capture(["docker","image","inspect","--format",inspect.FIELDS,ref]))
    if raw["os"] != "linux" or raw["architecture"] != "amd64" or not inspect.DIGEST.fullmatch(raw["id"]):
        raise ValueError("wrong image identity/platform")
    if not raw["layers"] or not all(inspect.DIGEST.fullmatch(v) for v in raw["layers"]):
        raise ValueError("missing ordered layers")
    return raw


def docker_cp(ref, source, dest):
    # Only an inert container created by this invocation; never start or target daily containers.
    cid = capture(["docker","create","--network","none","--read-only","--label","io.tillweave.purpose=release-input-inspection","--entrypoint","/bin/true",ref]).decode().strip()
    if not re.fullmatch("[0-9a-f]{64}",cid):
        raise ValueError("invalid scratch container identity")
    try:
        dest.mkdir()
        subprocess.run(["docker","cp",f"{cid}:{source}/.",str(dest)], check=True)
    finally:
        subprocess.run(["docker","rm","-v",cid], check=True)


def check_packaged_jars(application, repository):
    """Verify exact binary resolution. A build cache is a superset, not the runtime classpath."""
    artifacts = {}
    for jar in repository.rglob("*.jar"):
        if not jar.is_file() or jar.is_symlink():
            raise ValueError("invalid resolver JAR entry")
        artifacts.setdefault(file_sha(jar),[]).append(jar.relative_to(repository).as_posix())
    found = {}
    with zipfile.ZipFile(application) as app:
        for x in app.infolist():
            if not x.filename.startswith("BOOT-INF/lib/") or not x.filename.endswith(".jar"):
                continue
            if x.filename in found:
                raise ValueError("duplicate packaged dependency entry")
            with app.open(x) as content:
                h = hashlib.file_digest(content,"sha256").hexdigest()
            if h not in artifacts:
                raise ValueError("packaged JAR has no identical resolved Maven input")
            found[x.filename] = {"sha256":h,"matchingInputs":sorted(artifacts[h])}
    if not found:
        raise ValueError("no packaged runtime dependencies")
    return found


def scan_maven(scanner, out, name, resolved, private=None):
    jars=sorted(p for p in resolved.rglob("*") if p.is_file() and p.suffix in {".pom",".jar"})
    if not any(p.suffix==".jar" for p in jars) or not any("maven-compiler-plugin" in p.name for p in jars):
        raise ValueError("actual resolver inventory is incomplete")
    if any(p.is_symlink() for p in jars):
        raise ValueError("symbolic reference in resolver inventory")
    inventory=out/(name+"-inventory.json")
    save(inventory,{p.relative_to(resolved).as_posix():file_sha(p) for p in jars})
    report=out/(name+".trivy.json")
    if private is None:
        subprocess.run([scanner,"fs","--no-progress","--scanners","vuln","--severity",
                        "UNKNOWN,LOW,MEDIUM,HIGH,CRITICAL","--ignorefile",os.devnull,"--list-all-pkgs",
                        "--format","json","--output",str(report),str(resolved)],check=True)
        data=json.loads(report.read_text(encoding="utf-8"))
    else:
        data, original_sha=private.maven(resolved,report)
    expected_artifact = str(resolved) if private is None else "/input"
    if data.get("Trivy",{}).get("Version")!=inspect.SCANNER_VERSION or data.get("ArtifactName")!=expected_artifact:
        raise ValueError("actual Maven scan identity mismatch")
    rows=data.get("Results",[])
    if not any(r.get("Class")=="lang-pkgs" and r.get("Packages") for r in rows):
        raise ValueError("no Maven plugin/dependency packages reported")
    count=sum(len(r.get("Vulnerabilities",[])) for r in rows)
    coordinates=maven_launcher.resolver_inputs(resolved,jars)
    coordinate_path=out/(name+"-coordinates.json")
    save(coordinate_path,coordinates)
    advisories=maven_launcher.audit_resolver(coordinates,out/(name+"-known-advisories"))
    advisory_path=out/(name+"-advisories.json"); save(advisory_path,advisories)
    if private is not None and stable_sha(report)!=original_sha:
        raise ValueError("private scanner Maven report changed after advisory query")
    return {"scan":{"status":"findings" if count or advisories["findings"] else "clear",
                    "reportSha256":file_sha(report) if private is None else original_sha,"vulnerabilities":count,
                    "resolverAdvisoryMatches":advisories["findings"]},
            "inventorySha256":file_sha(inventory),"resolverFiles":len(jars),"coordinateCount":len(coordinates),
            "coordinatesSHA256":file_sha(coordinate_path),"advisoriesSHA256":file_sha(advisory_path),"completedAt":stamp()}


def main(scanner, out, version, private_manifest_sha=None, private_cache=None):
    root=Path(capture(["git","rev-parse","--show-toplevel"]).decode().strip()).resolve()
    out=out.resolve()
    if not out.is_relative_to((root/".local").resolve()) or out.exists():
        raise ValueError("choose a new, locally controlled evidence directory inside .local")
    if capture(["git","status","--porcelain","--untracked-files=normal"]).strip():
        raise ValueError("tracked checkout is not clean")
    source=capture(["git","rev-parse","HEAD"]).decode().strip()
    if capture(["git","branch","--show-current"]).decode().strip()!="main":
        raise ValueError("a reviewed local main commit is required")
    remote=capture(["git","ls-remote","--heads","origin","main"]).decode().split()
    if remote!=[source,"refs/heads/main"]:
        raise ValueError("local checkout is not current remote main")
    if (root/"VERSION").read_text().strip() != version.removeprefix("v"):
        raise ValueError("candidate version does not match VERSION")
    seed=root/"api/target/maven-dependencies"
    if not seed.is_dir() or not next(seed.rglob("*.jar"),None) or not next(seed.rglob("*.pom"),None):
        raise ValueError("seed the repository's normal standard-CI Maven cache first")
    targets,bases=plan(root,source,version,seed)
    out.mkdir(parents=True)
    stamp0=stamp()
    files=out/"source.tar"
    subprocess.run(["git","archive","-o",str(files),source],check=True)
    tracked=out/"tracked"; tracked.mkdir()
    with tarfile.open(files) as bundle:
        bundle.extractall(tracked,filter="data")
    # Build from that immutable source snapshot, not from ignored private files in the checkout.
    # Never bind the general Maven cache (which may contain resolver metadata) into BuildKit.
    sealed = out/"maven-input"
    seed_input = sealed_seed(seed,sealed,file_sha(tracked/'api/pom.xml'))
    seed_manifest = out/"maven-input.json"
    save(seed_manifest, seed_input)
    targets,bases=plan(tracked,source,version,sealed)
    save(out/"input.json",{"source":source,"version":version,"platform":"linux/amd64",
        "startedAt":stamp0,"sourceArchiveSha256":file_sha(files),"mavenInputSha256":file_sha(seed_manifest),
        "mavenInputFiles":len(seed_input),"targets":targets,"bases":bases})
    private = None
    if private_manifest_sha is not None or private_cache is not None:
        if private_manifest_sha is None or private_cache is None:
            raise ValueError("private scanner requires both manifest SHA256 and separate cache")
        private = PrivateScanner(root/".local", scanner, private_manifest_sha, private_cache, out)
        save(out/"scanner.json", private.start())
    else:
        scanner=str(scanner.resolve())
        inspect.preflight_databases(scanner)
        save(out/"scanner.json",json.loads(capture([scanner,"version","--format","json"])))
    finish_attempted = False
    try:
        def scan_image(key,ref,expected=None):
            first=image_info(ref)
            public={"id":first["id"],"orderedDiffIds":first["layers"]}
            if key in targets:
                inspect.inspect_fields(first,ref,source,version)
            elif not any(v.endswith("@"+bases[ref]) for v in first["repoDigests"] or []):
                raise ValueError("raw base does not match the declared pinned digest")
            declared = expected if key in targets else {"containerimage.digest":bases[ref]}
            proof_path = out/(key+".oci-identity.json")
            report=out/(key+".trivy.json")
            sbom=out/(key+".cyclonedx.json")
            if private is None:
                proof = verified_archive(ref, first["id"], first["layers"], declared, built=key in targets)
                save(proof_path,proof)
                summary=inspect.scan(scanner,"image",ref,report,public,stage=key)
                subprocess.run([scanner,"image","--image-src","docker","--no-progress","--format","cyclonedx",
                                "--output",str(sbom),ref],check=True)
            else:
                # Save once: the same exact archive binds the selected OCI graph and feeds offline Trivy.
                # The container receives no Docker socket or other image store.
                with tempfile.TemporaryDirectory(prefix="one-stage-archive-",dir=out) as folder:
                    archive=Path(folder)/"image.tar"
                    subprocess.run(["docker","image","save","--output",str(archive),ref],check=True)
                    proof, archive_sha, archive_bytes=bind_saved_archive(
                        archive,first["id"],first["layers"],declared,built=key in targets)
                    proof.update({"scanArchiveSha256":archive_sha,"scanArchiveBytes":archive_bytes})
                    save(proof_path,proof)
                    summary, exact_sbom_sha=private.image(archive,report,sbom,proof)
                    if stable_sha(archive)!=archive_sha or archive.stat().st_size!=archive_bytes:
                        raise ValueError("actual scan archive changed")
            if not json.loads(sbom.read_text(encoding="utf-8")).get("components"):
                raise ValueError("SBOM lacks components")
            if image_info(ref)!=first:
                raise ValueError("image identity changed while collecting evidence")
            if private is not None and (stable_sha(report)!=summary["reportSha256"] or stable_sha(sbom)!=exact_sbom_sha):
                raise ValueError("private scanner report changed after collection")
            return {"ref":ref,"id":first["id"],"orderedDiffIds":first["layers"],"scan":summary,
                    "sbomSha256":file_sha(sbom) if private is None else exact_sbom_sha,
                    "ociIdentitySha256":file_sha(proof_path),"collectedAt":stamp()}
        results={}
        source_raw=out/"source.trivy.json"
        results["source"]={"scan":inspect.scan(scanner,"fs",str(tracked),source_raw,stage="tracked-source")
                           if private is None else private.source(tracked,source_raw)}
        save(out/"source.receipt.json",results["source"])
        for idx,ref in enumerate(sorted(bases)):
            subprocess.run(["docker","pull","--platform","linux/amd64",ref],check=True)
            key=f"base-{idx+1}"
            results[key]=scan_image(key,ref)
            save(out/(key+".receipt.json"),results[key])
        bake=out/"graph.json"
        save(bake,{"group":{"default":{"targets":sorted(targets)}},"target":{k:t["target"] for k,t in targets.items()}})
        meta=out/"buildkit.json"
        subprocess.run(["docker","buildx","bake","-f",str(bake),"--load","--progress=plain",
                        "--metadata-file",str(meta)],check=True)
        built=json.loads(meta.read_text(encoding="utf-8"))
        for key,definition in targets.items():
            if not isinstance(built.get(key),dict):
                raise ValueError(f"missing BuildKit output metadata: {key}")
            results[key]=scan_image(key,definition["target"]["tags"][0],built[key])
            save(out/(key+".receipt.json"),results[key])
        # Same official distribution in both stages; inspect each actual stage, not its recipe label.
        launcher_spec=json.loads((tracked/"deploy/maven-launcher-3.10.3.json").read_bytes())
        launcher_stages={}
        for key in ("api-build","api-test"):
            home=out/(key+"-maven-home");home.mkdir()
            for folder in ("boot","lib"):docker_cp(results[key]["id"],"/usr/share/maven/"+folder,home/folder)
            launcher_stages[key]={"image":results[key]["id"],"inputs":maven_launcher.actual(home,launcher_spec)}
        if launcher_stages["api-build"]["inputs"]!=launcher_stages["api-test"]["inputs"]:
            raise ValueError("Build and test launch Maven with different inputs")
        common=launcher_stages["api-build"]["inputs"]
        flags=maven_launcher.audit(common,out/"maven-launcher-advisories.raw.json")
        launcher_receipt=out/"maven-launcher.json"
        save(launcher_receipt,{"distribution":launcher_spec["distribution"],"stages":launcher_stages,
                               "checkedAt":stamp(),"knownAdvisories":flags})
        results["maven-launcher"]={"scan":{"status":"findings" if flags["findings"] else "clear",
            "reportSha256":flags["responseSha256"]},"inventorySha256":file_sha(launcher_receipt)}
        results["web-actual-tools"]=web_tool_closure.collect(tracked,out,results,docker_cp)
        edge_records = verify_copies(results,version)
        save(out/"copied-build-edges.json",edge_records)
        # Inspect both caches captured by the exact build stages. Their union alone is not the runtime classpath.
        for name,stage,path in (("test-resolver","api-test","/repo"),("build-resolver","api-build","/resolved")):
            resolver=out/name
            docker_cp(results[stage]["id"],path,resolver)
            results[name]=scan_maven(scanner,out,name,resolver,private)
            save(out/(name+".receipt.json"),results[name])
        api_files=out/"api-runtime-files"
        docker_cp(results["api"]["id"],"/app",api_files)
        app=api_files/"api.jar"
        if not app.is_file() or app.is_symlink():
            raise ValueError("missing runtime application archive")
        packages=check_packaged_jars(app,out/"build-resolver")
        save(out/"packaged-runtime-libs.json",{"jarSha256":file_sha(app),"sourceImageId":results["api"]["id"],
            "builderImageId":results["api-build"]["id"],"libraries":packages})
        # Feed the same four application image IDs + independently-built database image to the existing
        # candidate overlay, never a replacement image rebuilt from the same commit.
        images={k:{"ref":results[k]["ref"],"id":results[k]["id"]} for k in sorted(RUNTIME)}
        save(out/"runtime-identities.json",{"source_commit":source,"images":images})
        # Applicability-specific license/source disposition and human review remain separate from scan counts.
        if private is not None:
            finish_attempted = True
            save(out/"private-scanner-completed.json",private.finish())
        private_identity = ({"privateScannerStartSha256":file_sha(out/"scanner.json"),
                             "privateScannerCompletionSha256":file_sha(out/"private-scanner-completed.json")}
                            if private is not None else {})
        save(out/"receipt.json",{"source":source,"version":version,"startedAt":stamp0,"completedAt":stamp(),
             "platform":"linux/amd64","sourceArchiveSha256":file_sha(files),"buildMetadataSha256":file_sha(meta),
             "runtimeIdentitiesSha256":file_sha(out/"runtime-identities.json"),
             "packagedLibrariesSha256":file_sha(out/"packaged-runtime-libs.json"),
             "copiedBuildEdgesSha256":file_sha(out/"copied-build-edges.json"),
             "results":results,"promotionAllowed":False,"licenseAndSourceReviewRequired":True,**private_identity})
        return int(any(entry["scan"]["status"]!="clear" for entry in results.values()))
    finally:
        if private is not None and not finish_attempted:
            save(out/"private-scanner-completed.json",private.finish())


if __name__ == "__main__":
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("scanner",type=Path)
    parser.add_argument("output",type=Path)
    parser.add_argument("version")
    parser.add_argument("--private-scanner-manifest-sha256")
    parser.add_argument("--private-scanner-cache",type=Path)
    args=parser.parse_args()
    raise SystemExit(main(args.scanner,args.output,args.version,
                          args.private_scanner_manifest_sha256,args.private_scanner_cache))
