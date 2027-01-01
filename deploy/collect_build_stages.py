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
import stat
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
from agent import materials as agent_materials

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


def plan(root, source, version, seed, agent_native, agent_pure):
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
            if component == "agent":
                target["contexts"] = {"tw_consumer":str(agent_native.resolve()),
                                      "tw_public_wheels":str(agent_pure.resolve())}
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


# Spring Boot 4.2.1 repackaging embeds this exact tool from its verified
# loader-tools artifact, rather than resolving a separate runtime JAR.
_BOOT_JARMODE = {
    "runtime": "BOOT-INF/lib/spring-boot-jarmode-tools-4.2.1.jar",
    "coordinate": "org.springframework.boot:spring-boot-jarmode-tools:4.2.1",
    "carrier": "org/springframework/boot/spring-boot-loader-tools/4.2.1/spring-boot-loader-tools-4.2.1.jar",
    "carrier_sha256": "4162c9061c94a1ff3cda7d12ed7cf966c3bed171e5eb4e60bd604602d5fb8c03",
    "member": "META-INF/jarmode/spring-boot-jarmode-tools.jar",
    "member_sha256": "7ebb25da59261abfaa2d5eafe3440f60b45ec74fd1d324fba5bffc5afb08c8a4",
    "member_bytes": 64769,
}


def _packaged_boot_jarmode(repository, artifacts, entry, digest):
    spec = _BOOT_JARMODE
    if (entry.filename != spec["runtime"] or digest != spec["member_sha256"]
            or entry.file_size != spec["member_bytes"]
            or spec["carrier"] not in artifacts.get(spec["carrier_sha256"], [])):
        raise ValueError("packaged JAR has no identical resolved Maven input")
    if entry.is_dir() or entry.flag_bits & 1 or (entry.external_attr >> 16) & 0o170000 not in (0, 0o100000):
        raise ValueError("packaged JAR embedded runtime entry is not an ordinary file")
    carrier = repository / spec["carrier"]
    if carrier.resolve() != repository.resolve() / spec["carrier"]:
        raise ValueError("packaged JAR embedded carrier is not an ordinary reviewed path")
    def identity(st):
        return (st.st_dev, st.st_ino, st.st_mode, st.st_nlink, st.st_size, st.st_mtime_ns, st.st_ctime_ns)
    def cross(st):
        return (st.st_dev, st.st_ino, st.st_nlink, st.st_size, st.st_mtime_ns)
    before = carrier.lstat()
    if not stat.S_ISREG(before.st_mode) or before.st_nlink != 1 or getattr(before, "st_file_attributes", 0) & 0x400:
        raise ValueError("packaged JAR embedded carrier is not an ordinary file")
    with carrier.open("rb") as stream:
        opened = os.fstat(stream.fileno())
        if not stat.S_ISREG(opened.st_mode) or cross(opened) != cross(before):
            raise ValueError("packaged JAR embedded carrier descriptor differs")
        if hashlib.file_digest(stream, "sha256").hexdigest() != spec["carrier_sha256"]:
            raise ValueError("packaged JAR embedded carrier differs from the reviewed Maven input")
        stream.seek(0)
        with zipfile.ZipFile(stream) as archive:
            matches = [item for item in archive.infolist() if item.filename == spec["member"]]
            if len(matches) != 1 or matches[0].is_dir() or matches[0].flag_bits & 1:
                raise ValueError("packaged JAR embedded member is missing or ambiguous")
            member = matches[0]
            if (member.file_size != spec["member_bytes"]
                    or (member.external_attr >> 16) & 0o170000 not in (0, 0o100000)):
                raise ValueError("packaged JAR embedded member differs from reviewed role")
            with archive.open(member) as embedded:
                actual = hashlib.file_digest(embedded, "sha256").hexdigest()
            if actual != digest:
                raise ValueError("packaged JAR embedded member bytes differ")
        after_fd = os.fstat(stream.fileno())
        after_path = carrier.lstat()
        if (identity(opened) != identity(after_fd) or identity(before) != identity(after_path)
                or cross(after_fd) != cross(after_path)
                or getattr(after_path, "st_file_attributes", 0) & 0x400):
            raise ValueError("packaged JAR embedded carrier changed during verification")
    return {"coordinate": spec["coordinate"], "carrierInput": spec["carrier"],
            "carrierSha256": spec["carrier_sha256"], "memberPath": spec["member"],
            "memberSha256": actual, "memberBytes": member.file_size}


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
            if h in artifacts:
                found[x.filename] = {"sha256":h,"matchingInputs":sorted(artifacts[h])}
            else:
                embedded = _packaged_boot_jarmode(repository, artifacts, x, h)
                found[x.filename] = {"sha256":h,"matchingInputs":[],"embeddedInput":embedded}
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
        subprocess.run([scanner,"rootfs","--no-progress","--scanners","vuln","--severity",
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


def agent_material_inputs(root):
    lock=agent_materials.locked_manifest()
    native=agent_materials.context_path("native",root)
    pure=agent_materials.context_path("pure",root)
    rows=[r for r,_ in agent_materials.ROWS]
    agent_materials.exact_context(native,rows,check_files=False)
    agent_materials.identity(native/rows[1]["filename"],rows[1])
    agent_materials.exact_context(pure,lock["pureWheelOfficialRoster"])
    expected=agent_materials.notice_roster(agent_materials.companion_notices(native/rows[0]["filename"],lock))
    if len(expected)!=68:
        raise ValueError("Agent maintained notice roster")
    proof={"schema":"tillweave-agent-maintained-source-input-v1",
           "materialLockSha256":agent_materials.LOCK_SHA256,
           "nativeMaterials":rows,
           "pureOfficialWheels":lock["pureWheelOfficialRoster"],
           "expectedNoticeRoster":expected,
           "promotionAllowed":False}
    return native,pure,proof


def agent_physical(out,tracked,image_id,ordered_layers,expected):
    if not inspect.DIGEST.fullmatch(image_id):
        raise ValueError("Agent actual image ID")
    notice_dir=out/"agent-maintained-notices"
    evidence_dir=out/"agent-maintained-build-proof"
    docker_cp(image_id,"/usr/share/licenses/tillweave/maintained-pydantic-core",notice_dir)
    agent_materials.verify_notice_tree(notice_dir,expected["expectedNoticeRoster"])
    docker_cp(image_id,"/opt/tillweave-build-proof",evidence_dir)
    names={"materials.py","materials-lock.json","qualify_consumer.py","maintained-notices.json","consumer.json"}
    if {p.name for p in evidence_dir.iterdir()}!=names:
        raise ValueError("Agent unexpected build proof files")
    for n in sorted(names):
        agent_materials.ordinary(evidence_dir/n)
    for n in ("materials.py","materials-lock.json","qualify_consumer.py"):
        original=tracked/"agent"/n
        agent_materials.identity(evidence_dir/n,{"size":original.stat().st_size,"sha256":file_sha(original)})
    proof_bytes={n:agent_materials.same_fd_bytes(evidence_dir/n,256*1024) for n in names}
    proof_sha={n:hashlib.sha256(b).hexdigest() for n,b in proof_bytes.items()}
    notice=json.loads(proof_bytes["maintained-notices.json"],object_pairs_hook=agent_materials.no_duplicates)
    consumer=json.loads(proof_bytes["consumer.json"],object_pairs_hook=agent_materials.no_duplicates)
    source,wheel=expected["nativeMaterials"]
    expected_notice={"schema":"tillweave-agent-maintained-build-notice-observation-v1",
                     "materialLockSha256":expected["materialLockSha256"],
                     "sourceCompanionSha256":source["sha256"],"wheelSha256":wheel["sha256"],
                     "actualNoticeRoles":157,"actualNoticeBodyFiles":59,"actualNoticeFileCount":68,
                     "actualNoticeRoster":expected["expectedNoticeRoster"],"actualPureWheelCount":15,
                     "promotionAllowed":False}
    if notice!=expected_notice:
        raise ValueError("Agent actual build notice proof does not match prepared companion")
    versions={r["name"]:r["version"] for r in expected["pureOfficialWheels"]}
    versions["pydantic-core"]="2.50.5+jy10.1"
    edges=consumer.get("actualActiveDependencyEdges")
    if (consumer.get("schema")!="tillweave-maintained-native-build-consumer-actual-v1"
        or consumer.get("platform")!="cp313-cp313-musllinux_1_2_x86_64"
        or not consumer.get("actualAlpineRelease","").startswith("3.25.")
        or consumer.get("actualDistributionVersions")!=versions
        or type(edges) is not list or len(edges)!=22
        or len({(e["from"],e["to"],e["specifier"],e["marker"]) for e in edges})!=22
        or not all(e["from"] in versions and e["to"] in versions for e in edges)
        or consumer.get("actualMaintainedWheel")!={"bytes":wheel["size"],"sha256":wheel["sha256"]}
        or consumer.get("actualDirectWheelURIForm") not in ("literal-plus","percent-encoded-plus")
        or consumer.get("actualWheelPayloadRegularFilesVerified")!=11
        or consumer.get("actualMinimalNativeValidation") is not True
        or consumer.get("actualProjectTestsStillRequired") is not True
        or consumer.get("actualFullStageScanStillRequired") is not True):
        raise ValueError("Agent actual installed graph/ABI proof")
    native_members={
        "pydantic_core/_pydantic_core.cpython-313-x86_64-linux-musl.so":{"bytes":5419225,"sha256":"ad0b0c92cb1cab5a16967ef42a07b93337ef769890c9bdc2c90ecf6c171f6e5e"},
        "pydantic_core.libs/libgcc_s-5ea51dd8.so.1":{"bytes":181737,"sha256":"e8cafa985a8a31eab3f00569bfe3dbd52b4d02127e4f04792e8f80d6d98117aa"}}
    if consumer.get("actualNativeMembers")!=native_members:
        raise ValueError("Agent actual build native identity")
    for folder in ("pydantic_core","pydantic_core.libs"):
        dst=out/("agent-native-"+folder)
        docker_cp(image_id,"/usr/local/lib/python3.13/site-packages/"+folder,dst)
        for filename,row in native_members.items():
            if filename.split("/")[0]==folder:
                agent_materials.identity(dst/filename.split("/")[1],{"size":row["bytes"],"sha256":row["sha256"]})
    image_after=image_info(image_id)
    if image_after["id"]!=image_id or image_after["layers"]!=ordered_layers:
        raise ValueError("Agent final physical identity changed")
    return {"schema":"tillweave-agent-maintained-final-physical-v1","imageId":image_id,
            "orderedDiffIds":ordered_layers,"sourceCompanionSha256":source["sha256"],
            "wheelSha256":wheel["sha256"],"actualNoticeRoster":expected["expectedNoticeRoster"],
            "buildProofSHA256":proof_sha,
            "actualNativeMembers":native_members,"actualBuildConsumerProof":consumer,
            "promotionAllowed":False,"applicationTestsAndFullScanStillSeparate":True}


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
    agent_native,agent_pure,agent_input=agent_material_inputs(root)
    targets,bases=plan(root,source,version,seed,agent_native,agent_pure)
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
    agent_input_manifest=out/"agent-maintained-input.json"
    save(agent_input_manifest,agent_input)
    if file_sha(tracked/"agent/materials-lock.json")!=agent_input["materialLockSha256"]:
        raise ValueError("Agent tracked material manifest identity")
    targets,bases=plan(tracked,source,version,sealed,agent_native,agent_pure)
    save(out/"input.json",{"source":source,"version":version,"platform":"linux/amd64",
        "startedAt":stamp0,"sourceArchiveSha256":file_sha(files),"mavenInputSha256":file_sha(seed_manifest),
        "mavenInputFiles":len(seed_input),"agentMaintainedInputSHA256":file_sha(agent_input_manifest),
        "targets":targets,"bases":bases})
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
        # Independently verify the exact maintained inputs again and bind the copied
        # actual Agent notice and native files to this same final image.
        _,_,agent_after=agent_material_inputs(root)
        if agent_after!=agent_input:
            raise ValueError("Agent maintained input identity changed")
        agent_receipt=out/"agent-maintained-physical.json"
        save(agent_receipt,agent_physical(out,tracked,results["agent"]["id"],results["agent"]["orderedDiffIds"],agent_input))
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
             "agentMaintainedPhysicalSHA256":file_sha(agent_receipt),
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
