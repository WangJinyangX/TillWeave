"""Compare inert same-Bake containers' actual deliverable files without exporting to the host."""
from contextlib import contextmanager
import hashlib
import json
from pathlib import PurePosixPath
import re
import subprocess
import tarfile


def file_inventory(stream):
    """Ignore the single differently named tar root, never unwrap links or extract members."""
    root=None
    paths=set()
    result={}
    with tarfile.open(fileobj=stream,mode="r|*") as archive:
        for member in archive:
            path=PurePosixPath(member.name)
            if path.is_absolute() or not path.parts or ".." in path.parts:
                raise ValueError("unexpected archive path")
            if root is None:
                root=path.parts[0]
            if root!=path.parts[0] or path in paths:
                raise ValueError("ambiguous or duplicate archive path")
            paths.add(path)
            if member.isdir():
                continue
            if not member.isfile():
                raise ValueError("copied application files cannot be links or devices")
            with archive.extractfile(member) as entry:
                digest=hashlib.file_digest(entry,"sha256").hexdigest()
            result["/".join(path.parts[1:]) or "."]=[member.size,digest]
    if not result:
        raise ValueError("no regular files in expected COPY")
    return result


def compare(before,after):
    if not before or before!=after:
        raise ValueError("copied build-stage files differ from final runtime")
    return {"files":len(before),"bytes":sum(x[0] for x in before.values()),
            "sha256":hashlib.sha256(json.dumps(before,sort_keys=True,separators=(",",":")).encode()).hexdigest()}


@contextmanager
def inert(config):
    if not re.fullmatch(r"sha256:[0-9a-f]{64}",config):
        raise ValueError("missing immutable image config")
    ident=subprocess.check_output(["docker","create","--network","none","--read-only","--label",
        "io.tillweave.purpose=release-edge-inspection","--entrypoint","/bin/true",config],text=True).strip()
    if not re.fullmatch(r"[0-9a-f]{64}",ident):
        raise ValueError("missing actually created container ID")
    try:
        yield ident
    finally:
        subprocess.run(["docker","rm","-v",ident],check=True,stdout=subprocess.DEVNULL)


def from_container(ident,path):
    with subprocess.Popen(["docker","cp",ident+":"+path,"-"],stdout=subprocess.PIPE) as proc:
        try:
            records=file_inventory(proc.stdout)
            while proc.stdout.read(1<<20):
                pass  # consume tar end padding before checking the client exit
        finally:
            proc.stdout.close()
        if proc.wait():
            raise ValueError("could not read actual COPY from the stopped inspection container")
        return records


def verify_copies(results,version):
    if not re.fullmatch(r"v[0-9]+\.[0-9]+\.[0-9]+",version):
        raise ValueError("invalid version")
    checks=[("api-build","/app/target/api-"+version[1:]+".jar","api","/app/api.jar"),
            ("web-build","/app/dist","web","/srv"),
            ("web-css-musl","/out/lightningcss.node","web-build","/app/node_modules/lightningcss-linux-x64-musl/lightningcss.linux-x64-musl.node"),
            ("db-compiler","/out/gosu","db","/usr/local/bin/gosu")]
    rows=[]
    for source,left,target,right in checks:
        a,b=results[source]["id"],results[target]["id"]
        with inert(a) as src, inert(b) as dst:
            records=compare(from_container(src,left),from_container(dst,right))
        rows.append({"from":source,"sourceConfig":a,"sourcePath":left,"to":target,"targetConfig":b,
                     "destinationPath":right,**records})
    return rows
