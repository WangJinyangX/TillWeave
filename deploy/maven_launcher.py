"""Bind Maven's actual boot/lib JARs separately from application/plugin resolver inputs."""
import hashlib
import json
from pathlib import Path
import re
from urllib.request import Request, urlopen
from deploy.prepare_maven_scan_cache import regular


def actual(root, spec):
    regular(root, directory=True)
    found = {}
    for dir_name in ("boot", "lib"):
        here = root / dir_name
        regular(here, directory=True)
        for p in here.rglob("*"):
            if p.is_dir():
                regular(p, directory=True)
            else:
                regular(p)
                if p.suffix == ".jar":
                    with p.open("rb") as stream:
                        found[p.relative_to(root).as_posix()] = hashlib.file_digest(stream,"sha256").hexdigest()
    expected = spec["files"]
    if not expected or set(found) != set(expected) or any(v != expected[k]["sha256"] for k,v in found.items()):
        raise ValueError("Actual Maven launcher inputs differ from the reviewed official distribution")
    return [{"path":p,**expected[p]} for p in sorted(found)]


def request_coordinates(rows):
    queries = []
    for row in rows:
        parts = row["coordinate"].split(":")
        if len(parts) != 3 or any(not re.fullmatch(r"[A-Za-z0-9_+.-]+",p) for p in parts):
            raise ValueError("Malformed Maven launcher coordinate")
        group,artifact,version = parts
        queries.append({"package":{"ecosystem":"Maven","name":group+":"+artifact},"version":version})
    if not 0 < len(queries) <= 100:raise ValueError("Invalid official Maven launcher input count")
    return {"queries":queries}


def verify_response(rows, original):
    groups = json.loads(original).get("results")
    if not isinstance(groups,list) or len(groups) != len(rows):
        raise ValueError("Incomplete official Maven launch-library query")
    findings = {}
    for row,group in zip(rows,groups,strict=True):
        if not isinstance(group,dict) or set(group) - {"vulns"} or not isinstance(group.get("vulns",[]),list):
            raise ValueError("Unexpected official Maven advisory result")
        ids = []
        for v in group.get("vulns",[]):
            ident = v.get("id") if isinstance(v,dict) else None
            if not isinstance(ident,str) or not ident:raise ValueError("Unidentified Maven advisory")
            ids.append(ident)
        if ids:findings[row["path"]] = ids
    return findings


def audit(rows, raw_path):
    data=json.dumps(request_coordinates(rows),separators=(",",":")).encode("utf8")
    url="https://api.osv.dev/v1/querybatch"
    req=Request(url,data=data,headers={"Content-Type":"application/json","User-Agent":"TillWeave-maintenance"},method="POST")
    with urlopen(req,timeout=60) as resp:
        if resp.geturl()!=url or resp.status!=200: raise ValueError("Unexpected Maven advisory endpoint")
        raw=resp.read(4*1024*1024+1)
    if len(raw)>4*1024*1024:raise ValueError("Maven advisory response too large")
    with raw_path.open("xb") as f:f.write(raw)
    return {"findings":verify_response(rows,raw),"responseSha256":hashlib.sha256(raw).hexdigest(),
            "requestSha256":hashlib.sha256(data).hexdigest(),"endpoint":url}
