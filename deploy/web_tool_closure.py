"""Reconcile the actual Linux build tools from the immutable candidate stages.

Raw official advisories are retained, including for resolver-only crate archives.
This report distinguishes raw matches from later independent applicability review.
"""
import hashlib
import json
import re
import tomllib
from collections import defaultdict
from deploy.stage_edges import inert, from_container
from deploy.rolldown_source import binding as bundler_binding
from pathlib import Path
import urllib.request


def digest(path):
    with path.open("rb") as f:
        return hashlib.file_digest(f,"sha256").hexdigest()


def dump(path,value):
    with path.open("x",encoding="utf8") as f:
        json.dump(value,f,sort_keys=True,indent=2);f.write("\n")


def reconstruct_compiled(log, workspace_metadata):
    workspace={row["id"]:(row["name"],row["version"],row["manifest_path"]) for row in workspace_metadata["packages"]}
    observed=defaultdict(list);cdylib=[]
    for n,line in enumerate(log.splitlines()):
        row=json.loads(line)
        if row["reason"]!="compiler-artifact":continue
        ident=row["package_id"]; manifest=row["manifest_path"]
        if ident in workspace:
            name,version,path=workspace[ident]
            if manifest!=path:raise ValueError("Compiler workspace path differs from metadata")
        else:
            parsed=re.fullmatch(r"registry\+https://github\.com/rust-lang/crates\.io-index#([a-zA-Z0-9_+-]+)@([0-9][0-9A-Za-z.+-]*)",ident)
            if not parsed:raise ValueError("Unexpected actual Cargo package identity")
            name,version=parsed.groups()
            if not re.fullmatch(r"/build/cargo/registry/src/[^/]+/"+re.escape(name+"-"+version)+r"/Cargo\.toml",manifest):
                raise ValueError("Registry manifest differs from compiler package identity")
        features=row["features"]
        if not isinstance(features,list) or any(not isinstance(x,str) for x in features):
            raise ValueError("Incomplete compiler feature row")
        observed[name,version].append(sorted(features))
        if name=="lightningcss_node" and "cdylib" in row["target"]["crate_types"]:
            cdylib.extend([p for p in row["filenames"] if p.startswith("/build/target/") and p.endswith(".so")])
    if len(cdylib)!=1: raise ValueError("Actual compiled output identity missing or ambiguous")
    return [[n,v,fs] for (n,v),fs in sorted(observed.items())]


def verify_compiled_inputs(selected, emitted, declared, fetched):
    """Recheck feature variants and registry material using the raw compiler output."""
    def normalize(items):
        return {tuple(sorted(item)) for item in items}
    wanted={(n,v):normalize(x.split(",") if x else () for x in variants) for n,v,variants in selected}
    built={(n,v):normalize(variants) for n,v,variants in emitted}
    if len(wanted)!=len(selected) or len(built)!=len(emitted) or wanted!=built:
        raise ValueError("Actual compiler package or host/target feature variants differ")
    material={(r["name"],r["version"]) for r in fetched.values()}
    if not (set(built) & set(declared)) <= material:
        raise ValueError("Missing actual compiled registry archive")


def checked(proof, config, expected_abi, source):
    recipe=json.loads((source/"web/native-css/materials.json").read_bytes())
    record=json.loads((proof/"receipt.json").read_bytes())
    expected={"sourceArchive":recipe["sourceSHA256"],"originalLock":recipe["lockBefore"],"maintainedLock":recipe["lockAfter"],
              "target":recipe["abiTargets"][expected_abi],"sourceRev":recipe["revision"],"compiler":recipe["compiler"],"sourceLicense":recipe["sourceLicenseSHA256"]}
    if any(record.get(k)!=v for k,v in expected.items()):
        raise ValueError("Native compiler scope differs")
    material=record["materials"]
    names={"rustc.txt","cargo.txt","normal-build-tree.txt","selected-public.json","physical-crates.json","compiler.jsonl","cargo-metadata.json","Cargo.lock","LICENSE"}
    if set(material)!=names or any(digest(proof/k)!=v for k,v in material.items()):
        raise ValueError("Missing or mismatched actual compiler evidence")
    own=json.loads((proof/"physical-crates.json").read_bytes())
    selected=json.loads((proof/"selected-public.json").read_bytes())
    graphhash=hashlib.sha256(json.dumps(selected,separators=(",",":")).encode()).hexdigest()
    if graphhash!=recipe["normalBuildGraphSHA256"] or len(selected)!=recipe["normalBuildSelected"]:
        raise ValueError("Wrong compiler resolver graph")
    emitted=reconstruct_compiled((proof/"compiler.jsonl").read_bytes(),json.loads((proof/"cargo-metadata.json").read_bytes()))
    if record["actualCompiled"]!=emitted:raise ValueError("Original compiler output differs from declared record")
    output={(n,v) for n,v,_ in emitted}
    if output!={(n,v) for n,v,_ in selected} or not own:
        raise ValueError("Actual compiled/selected differ")
    if any(r["compiled"]!=((r["name"],r["version"]) in output) or len(r["sha256"])!=64 or name!=f"{r['name']}-{r['version']}.crate" for name,r in own.items()):
        raise ValueError("Physical compiler source role differs")
    declared={(r["name"],r["version"]):r["checksum"] for r in tomllib.loads((proof/"Cargo.lock").read_text(encoding="utf8"))["package"] if "checksum" in r}
    verify_compiled_inputs(selected,emitted,declared,own)
    if digest(proof/"Cargo.lock")!=recipe["lockAfter"] or any(declared.get((r["name"],r["version"]))!=r["sha256"] for r in own.values()):
        raise ValueError("Physical archives differ from the complete maintained registry lock")
    for n,v,fs in emitted:
        if n=="rkyv" and any(row!=recipe["unchangedRkyvFeatures"] for row in fs):
            raise ValueError("Original compiler reports different rkyv features")
    return {"config":config,"abi":expected_abi,"declared":sorted([n,v] for n,v in declared),
            "compiledRegistry":sorted([n,v] for n,v in output if (n,v) in declared),"nativeSHA256":record["nativeSha256"],"receiptSHA256":digest(proof/"receipt.json"),
            "actualFetched":len(own),"actualCompiled":len(output),"packages":sorted([r["name"],r["version"]] for r in own.values())}


def fetch_batch(queries):
    body=json.dumps({"queries":queries},separators=(",",":")).encode()
    req=urllib.request.Request("https://api.osv.dev/v1/querybatch",body,{"Content-Type":"application/json"},method="POST")
    with urllib.request.urlopen(req,timeout=60) as stream:
        if stream.geturl()!="https://api.osv.dev/v1/querybatch":
            raise ValueError("Unexpected official advisory endpoint")
        return stream.read()


def audit(coordinates,out,request=fetch_batch):
    out.mkdir()
    results={}; batch=0
    for start in range(0,len(coordinates),75):
        active=coordinates[start:start+75]; tokens={}; seen=set()
        while active:
            queries=[{"package":{"name":n,"ecosystem":ecosystem},"version":v,**({"page_token":tokens[(ecosystem,n,v)]} if (ecosystem,n,v) in tokens else {})} for ecosystem,n,v in active]
            dump(out/f"{batch:03}-request.json",{"queries":queries})
            raw=request(queries)
            with (out/f"{batch:03}-response.json").open("xb") as f:f.write(raw)
            rows=json.loads(raw)["results"]
            if len(rows)!=len(active):raise ValueError("Incomplete official batch")
            more=[]
            for (eco,n,v),entry in zip(active,rows):
                if set(entry)-{"vulns","next_page_token"}:raise ValueError("Unknown advisory response fields")
                key=(eco,n,v);ids=results.setdefault(key,[])
                for item in entry.get("vulns",[]):
                    ident=item.get("id")
                    if not isinstance(ident,str) or not ident:raise ValueError("Missing advisory identity")
                    if ident not in ids:ids.append(ident)
                if entry.get("next_page_token"):
                    token=entry["next_page_token"]
                    if not isinstance(token,str) or (key,token) in seen:raise ValueError("Invalid advisory pagination")
                    seen.add((key,token));tokens[key]=token;more.append(key)
            active=more;batch+=1
    if set(results)!=set(coordinates):raise ValueError("Missing coordinate response")
    return {"coordinateCount":len(results),"originalResponses":batch,
            "rawFindings":[[eco,n,v,s] for (eco,n,v),s in sorted(results.items()) if s]}


def advisory_commit(commit, out, request=fetch_batch):
    if not re.fullmatch("[0-9a-f]{40}",commit):raise ValueError("Exact source revision required")
    seen=set();ids=set();token=None
    for page in range(100):
        query={"commit":commit,**({"page_token":token} if token else {})}
        dump(out/f"bundler-fork-{page:03}-request.json",{"queries":[query]})
        raw=request([query])
        with (out/f"bundler-fork-{page:03}-response.json").open("xb") as f:f.write(raw)
        rows=json.loads(raw)["results"]
        if len(rows)!=1 or set(rows[0])-{"vulns","next_page_token"}:raise ValueError("Incomplete source advisory response")
        for r in rows[0].get("vulns",[]):
            if not isinstance(r.get("id"),str) or not r["id"]:raise ValueError("Missing source advisory ID")
            ids.add(r["id"])
        token=rows[0].get("next_page_token")
        if not token:return sorted(ids)
        if not isinstance(token,str) or token in seen:raise ValueError("Invalid source advisory pagination")
        seen.add(token)
    raise ValueError("Incomplete source advisory pagination")


def collect(root, out, images, copy):
    provenance={};coords=set()
    for abi in ["gnu","musl"]:
        key="web-css-"+abi; dest=out/(key+"-compiler-inputs");config=images[key]["id"]
        copy(config,"/out/proof",dest)
        data=checked(dest,config,abi,root);provenance[abi]=data
        with inert(config) as ident:
            physical=from_container(ident,"/out/lightningcss.node")
        if set(physical)!={"."} or physical["."][1]!=data["nativeSHA256"]:
            raise ValueError("Actual compiled ELF differs in exported candidate image")
        coords.update(("crates.io",n,v) for n,v in data["declared"])
    web=out/"web-actual-locked-inputs";copy(images["web-build"]["id"],"/proof",web)
    original=json.loads((web/"upstream.json").read_bytes());modified=json.loads((web/"modified.json").read_bytes())
    if original["lockSha256"]!=digest(root/"web/package-lock.json") or modified["fullOriginalInventorySha256"]!=digest(web/"upstream.json") or modified["modifiedNativeSha256"]!=provenance["musl"]["nativeSHA256"] or modified["compiledReceiptSha256"]!=provenance["musl"]["receiptSHA256"]:
        raise ValueError("Actual original npm inventory or modified build tool is unbound")
    # All declared coordinates, including other platforms; never use npm-only results
    # as the compiled native or OS package scan.
    for path,package in json.loads((root/"web/package-lock.json").read_bytes())["packages"].items():
        if path:
            name=path.rsplit("node_modules/",1)[-1]
            coords.add(("npm",name,package["version"]))
    tool_path="/app/node_modules/@rolldown/binding-linux-x64-musl/rolldown-binding.linux-x64-musl.node"
    with inert(images["web-build"]["id"]) as ident:
        tool=from_container(ident,tool_path)
    if set(tool)!={"."}:raise ValueError("Missing actual native bundler in stage")
    bundler,declared_bundler=bundler_binding("musl",json.loads((root/"web/package-lock.json").read_bytes()),original,tool["."],web)
    coords.update(("crates.io",n,v) for n,v in declared_bundler)
    dependency=bundler["declaredGitSource"]
    coords.add(("crates.io",dependency["name"],dependency["version"]))
    findings=audit(sorted(coords),out/"web-actual-tool-osv")
    # A fork's declared version is not an authenticated crates.io artifact. Retain
    # both conservative version results and a distinct query of the exact fork.
    source_hits=advisory_commit(dependency["commit"],out/"web-actual-tool-osv")
    findings["bundlerGitSourceFindings"]=source_hits
    # Keep every raw match. The independent review can now distinguish an actually
    # compiled crate from a downloaded archive or an unselected lock entry.
    roles={}
    for eco,n,v,_ in findings["rawFindings"]:
        nv=[n,v]
        if eco=="crates.io":
            roles[n+"@"+v]={abi:{"declared":nv in r["declared"],"fetched":nv in r["packages"],"compiled":nv in r["compiledRegistry"]} for abi,r in provenance.items()}
            roles[n+"@"+v]["upstreamBundlerDeclared"]=(n,v) in declared_bundler
            roles[n+"@"+v]["upstreamBundlerForkVersionOnly"]=(n,v)==(dependency["name"],dependency["version"])
        else:
            roles["npm:"+n+"@"+v]={"declared":True,"actuallyInstalledInMuslBuild":any((r["name"],r["version"])==(n,v) for r in original["packages"])}
    findings["inputRoles"]=roles
    result={"sourceInputs":provenance,"nativeBundler":bundler,"originalWebInventorySHA256":digest(web/"upstream.json"),
            "modifiedBindingReceiptSHA256":digest(web/"modified.json"),"knownAdvisories":findings}
    public=out/"web-actual-tool-closure.json";dump(public,result)
    return {"scan":{"status":"findings" if findings["rawFindings"] or source_hits else "clear","reportSha256":digest(public),
                    "rawMatches":len(findings["rawFindings"])+len(source_hits)},"inventorySha256":digest(public)}
