"""Reconcile the actual Linux build tools from the immutable candidate stages.

Raw official advisories are retained, including for resolver-only crate archives.
This report distinguishes raw matches from later independent applicability review.
"""
import hashlib
import json
from pathlib import Path
import urllib.request


def digest(path):
    with path.open("rb") as f:
        return hashlib.file_digest(f,"sha256").hexdigest()


def dump(path,value):
    with path.open("x",encoding="utf8") as f:
        json.dump(value,f,sort_keys=True,indent=2);f.write("\n")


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
    output={(n,v) for n,v,_ in record["actualCompiled"]}
    if output!={(n,v) for n,v,_ in selected} or not own:
        raise ValueError("Actual compiled/selected differ")
    if any(r["compiled"]!=((r["name"],r["version"]) in output) or len(r["sha256"])!=64 or name!=f"{r['name']}-{r['version']}.crate" for name,r in own.items()):
        raise ValueError("Physical compiler source role differs")
    return {"config":config,"abi":expected_abi,"nativeSHA256":record["nativeSha256"],"receiptSHA256":digest(proof/"receipt.json"),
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


def collect(root, out, images, copy):
    provenance={};coords=set()
    for abi in ["gnu","musl"]:
        key="web-css-"+abi; dest=out/(key+"-compiler-inputs");config=images[key]["id"]
        copy(config,"/out/proof",dest)
        data=checked(dest,config,abi,root);provenance[abi]=data
        coords.update(("crates.io",n,v) for n,v in data["packages"])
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
    findings=audit(sorted(coords),out/"web-actual-tool-osv")
    result={"sourceInputs":provenance,"originalWebInventorySHA256":digest(web/"upstream.json"),
            "modifiedBindingReceiptSHA256":digest(web/"modified.json"),"knownAdvisories":findings}
    public=out/"web-actual-tool-closure.json";dump(public,result)
    return {"scan":{"status":"findings" if findings["rawFindings"] else "clear","reportSha256":digest(public),
                    "rawMatches":len(findings["rawFindings"])},"inventorySha256":digest(public)}
