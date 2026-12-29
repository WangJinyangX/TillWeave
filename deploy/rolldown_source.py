"""Relate the native Rolldown tool actually installed to its upstream build declaration.

The pinned npm provenance response is an observed registry statement, not an
independent signature/reproducibility verification.  Cargo.lock describes the
upstream source; it cannot establish which crates are in a prebuilt binary.
"""
import base64
import hashlib
import json
from pathlib import Path
import tomllib
import urllib.request

VERSION = "1.6.0"
REPO = "https://github.com/rolldown/rolldown"
REV = "b085a16fbd5c8a9a22c52b11fb94981088dc19a6"
SOURCE = "https://raw.githubusercontent.com/rolldown/rolldown/"+REV+"/Cargo.lock"
LOCK_HASH = "ad865992d9480a08b4522f3880f166cc034cd40b046d6e0cb9179487961348d4"
PINS = {
    "gnu": ("b000be256c0464be2f724b2f4710778689215fd3349b88b06ba46d3405631fd1","9dc10e1101f3814949314e0e9f052f8a046ecdc0b29ebfdbb0a9e6687d8c8232"),
    "musl": ("c4ef214e323b66d85b84e5c89f1fe8c3e50fa35adf7220dbda06f147ab0109b9","3bbc49e9f6e03f8b10a43c1aef0c113a732842deb699c131946c1ad924e239e7"),
}


class Direct(urllib.request.HTTPRedirectHandler):
    def redirect_request(self,*args):
        raise ValueError("Do not follow redirects for pinned public originals")


def fetch(url):
    with urllib.request.build_opener(Direct).open(url,timeout=40) as r:
        data=r.read(2**20+1)
    if not data or len(data)>2**20:raise ValueError("Unexpected public original size")
    return data


def binding(abi, lock, inventory, binary, directory, acquire=fetch):
    name="@rolldown/binding-linux-x64-"+abi
    path="node_modules/"+name
    filename="rolldown-binding.linux-x64-"+abi+".node"
    archive_hash,native_hash=PINS[abi]
    lockrow=lock["packages"][path]
    rows=[r for r in inventory["packages"] if r["path"]==path]
    if inventory["platform"]["libc"]!={"gnu":"glibc","musl":"musl"}[abi] or len(rows)!=1:
        raise ValueError("Wrong platform or physical package inventory")
    pkg=rows[0];published=lockrow["integrity"];tar=pkg["artifact"]
    expected_tar="https://registry.npmjs.org/"+name+"/-/binding-linux-x64-"+abi+"-"+VERSION+".tgz"
    if (pkg["name"],pkg["version"],lockrow["version"],tar["url"],lockrow["resolved"],tar["integrity"])!=(name,VERSION,VERSION,expected_tar,expected_tar,published):
        raise ValueError("Installed package is not the locked official archive")
    nodes=[(f["bytes"],f["sha256"]) for f in pkg["files"] if f["path"]==filename]
    if nodes!=[tuple(binary)] or binary[1]!=native_hash or binary[0]<=0:
        raise ValueError("Actual native tool differs from the verified package member")
    atturl="https://registry.npmjs.org/-/npm/v1/attestations/@rolldown%2fbinding-linux-x64-"+abi+"@"+VERSION
    att=acquire(atturl);cargo=acquire(SOURCE)
    sha=lambda data:hashlib.sha256(data).hexdigest()
    if sha(att)!=archive_hash or sha(cargo)!=LOCK_HASH:raise ValueError("Upstream public original differs from reviewed inputs")
    predicate="https://slsa.dev/provenance/v1"
    bundles=[r["bundle"]["dsseEnvelope"] for r in json.loads(att)["attestations"] if r["predicateType"]==predicate]
    if len(bundles)!=1:raise ValueError("Expected a single upstream build statement")
    statement=json.loads(base64.b64decode(bundles[0]["payload"],validate=True))
    if not published.startswith("sha512-"):raise ValueError("Missing archive SHA512")
    subject=base64.b64decode(published[7:],validate=True)
    definition=statement["predicate"]["buildDefinition"]
    deps=definition["resolvedDependencies"]
    if (len(subject)!=64 or statement["predicateType"]!=predicate or
        statement["subject"]!=[{"name":"pkg:npm/%40rolldown/binding-linux-x64-"+abi+"@"+VERSION,"digest":{"sha512":subject.hex()}}] or
        definition["externalParameters"]["workflow"]["repository"]!=REPO or
        not any(r["uri"].startswith("git+"+REPO+"@") and r["digest"].get("gitCommit")==REV for r in deps)):
        raise ValueError("Published archive subject or upstream source revision differs")
    packages=tomllib.loads(cargo.decode("utf8"))["package"]
    git_inputs=[(r["name"],r["version"],r["source"]) for r in packages if r.get("source","").startswith("git+")]
    git_sha="eb33ab62f79d27d1c7880b60e06187be1cbd21f4"
    if git_inputs!=[("parking_lot_core","0.9.12","git+https://github.com/napi-rs/parking_lot?rev="+git_sha+"#"+git_sha)] or any(
        r.get("source") and not (r.get("source","").startswith("git+") or r.get("source")=="registry+https://github.com/rust-lang/crates.io-index" and r.get("checksum")) for r in packages):
        raise ValueError("Unaccounted upstream git or registry source")
    selected={ (r["name"],r["version"]) for r in packages
        if r.get("source")=="registry+https://github.com/rust-lang/crates.io-index" and r.get("checksum") }
    if len(selected)!=333:raise ValueError("Incomplete supported source lock")
    for n,b in (("rolldown-attestation.json",att),("rolldown-Cargo.lock",cargo)):
        with (directory/n).open("xb") as f:f.write(b)
    details={"version":VERSION,"sourceRevision":REV,"scope":"upstream source declarations; actual per-crate link membership not established",
             "actualNativePath":path+"/"+filename,"actualNativeBytes":binary[0],"actualNativeSHA256":native_hash,
             "actualArchiveSRI":published,"upstreamCargoLockSHA256":LOCK_HASH,"officialAttestationSHA256":archive_hash,
             "independentSignatureValidation":False,"declaredRegistryCount":len(selected),
             "declaredSourceWorkspaces":sum("source" not in r for r in packages),
             "declaredGitSource":dict(name=git_inputs[0][0],version=git_inputs[0][1],source=git_inputs[0][2],commit=git_sha)}
    with (directory/"rolldown-binding.json").open("x",encoding="utf8") as f:json.dump(details,f,sort_keys=True);f.write("\n")
    return details,selected


if __name__=="__main__":
    import argparse
    cmd=argparse.ArgumentParser()
    for arg in ("project","inventory","evidence"):cmd.add_argument("--"+arg,type=Path,required=True)
    a=cmd.parse_args();root=a.project.resolve();inventory=json.loads(a.inventory.read_bytes())
    abi={"glibc":"gnu","musl":"musl"}[inventory["platform"]["libc"]]
    binary=root/("node_modules/@rolldown/binding-linux-x64-"+abi)/("rolldown-binding.linux-x64-"+abi+".node")
    if binary.resolve()!=binary or binary.is_symlink():raise ValueError("Untrusted physical native path")
    with binary.open("rb") as f:actual=(binary.stat().st_size,hashlib.file_digest(f,"sha256").hexdigest())
    binding(abi,json.loads((root/"package-lock.json").read_bytes()),inventory,actual,a.evidence)
