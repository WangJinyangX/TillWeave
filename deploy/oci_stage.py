"""Verify the loaded Linux/amd64 image against its actual OCI bytes and Buildx output."""
import hashlib
import json
import re
import subprocess
import tarfile

DIGEST = re.compile(r"sha256:[a-f0-9]{64}")
BLOB = re.compile(r"blobs/sha256/([a-f0-9]{64})")


def digest(raw):
    return "sha256:" + hashlib.sha256(raw).hexdigest()


def archive(stream):
    """Read only; keep bounded metadata, never unpack layers or persist the image twice."""
    sizes, documents, names, index = {}, {}, set(), None
    with tarfile.open(fileobj=stream, mode="r|*") as tf:
        for item in tf:
            name = item.name.removeprefix("./")
            if name in names:
                raise ValueError("duplicate archive member")
            names.add(name)
            if not item.isfile():
                if name == "index.json" or BLOB.fullmatch(name):
                    raise ValueError("nonregular OCI member")
                continue
            match = BLOB.fullmatch(name)
            if name != "index.json" and not match:
                continue
            f = tf.extractfile(item)
            h = hashlib.sha256()
            first = f.read(min(item.size, 65536))
            h.update(first)
            keep = item.size <= 16 * 1024 * 1024 and first.lstrip().startswith(b"{")
            data = bytearray(first) if keep else None
            count = len(first)
            while chunk := f.read(1024 * 1024):
                h.update(chunk)
                count += len(chunk)
                if keep: data.extend(chunk)
            if count != item.size: raise ValueError("truncated OCI blob")
            raw_hash = "sha256:" + h.hexdigest()
            if match and raw_hash != "sha256:" + match[1]:
                raise ValueError("OCI content digest does not match archive path")
            obj = None
            if keep:
                try: obj = json.loads(data)
                except (ValueError, UnicodeError): pass
            if name == "index.json":
                if not isinstance(obj, dict): raise ValueError("invalid archive index")
                index = (raw_hash, obj)
                sizes[raw_hash] = count
            else:
                sizes[raw_hash] = count
                if isinstance(obj, dict) and any(k in obj for k in ("manifests","config","rootfs")):
                    documents[raw_hash] = obj
    if not index: raise ValueError("OCI archive index missing")
    return index, sizes, documents


def bind(stream, loaded, layers, metadata, *, built=True):
    index, sizes, docs = archive(stream)
    root = metadata.get("containerimage.digest")
    desc = metadata.get("containerimage.descriptor", {})
    config = metadata.get("containerimage.config.digest")
    if (not isinstance(root, str) or not DIGEST.fullmatch(root) or
        not isinstance(desc, dict) or desc and desc.get("digest") != root or
        config is not None and not DIGEST.fullmatch(config)):
        raise ValueError("invalid or inconsistent Buildx metadata")
    selected = []
    def need(ref):
        d = ref.get("digest")
        if (not isinstance(d,str) or not DIGEST.fullmatch(d) or type(ref.get("size")) is not int
                or d not in sizes or sizes[d] != ref["size"]):
            raise ValueError("required OCI descriptor size or bytes missing")
        return d
    def walk(item, chain):
        if "manifests" in item:
            for ref in item["manifests"]:
                if not isinstance(ref,dict):raise ValueError("malformed archive descriptor")
                p = ref.get("platform",{})
                if ref.get("annotations",{}).get("vnd.docker.reference.type") == "attestation-manifest":
                    continue
                if p.get("os") and p.get("architecture") and (p["os"],p["architecture"]) != ("linux","amd64"):
                    continue
                d=need(ref)
                if d in chain or len(chain)>=16:raise ValueError("invalid descriptor ancestry")
                if d not in docs:raise ValueError("required manifest bytes missing")
                walk(docs[d],chain+[d])
        elif "config" in item:
            if root not in chain:return
            c=need(item["config"]); cfg=docs.get(c,{})
            if (cfg.get("os"),cfg.get("architecture")) != ("linux","amd64"):
                return
            ordered=[need(v) for v in item.get("layers",[])]
            diff=cfg.get("rootfs",{}).get("diff_ids")
            if not ordered or len(ordered)!=len(layers) or diff!=layers:
                raise ValueError("selected image config or ordered layer inventory differs")
            if config is not None and c!=config:raise ValueError("Buildx config differs from selected bytes")
            selected.append({"platformManifest":chain[-1],"config":c,"ancestry":chain,
                             "compressedLayerDigests":ordered,"orderedDiffIds":diff})
        else: raise ValueError("unexpected non-image archive descriptor")
    walk(index[1],[index[0]])
    if len(selected)!=1:raise ValueError("need precisely one platform manifest below the Buildx output")
    proof=selected[0]
    if (built and config is None and loaded != root) or loaded not in {root,proof["platformManifest"],proof["config"]}:raise ValueError("loaded image identity differs from immutable bytes")
    if desc and ("size" in desc and desc["size"]!=sizes.get(root)):
        raise ValueError("Buildx root descriptor size differs")
    return {**proof,"buildOutput":root,"loadedId":loaded,"platform":"linux/amd64"}


def streamed(ref,loaded,layers,metadata, *, built=True):
    # Omitting --platform preserves the original index. Other architectures need not be installed.
    with subprocess.Popen(["docker","image","save",ref],stdout=subprocess.PIPE) as proc:
        try:
            proof=bind(proc.stdout,loaded,layers,metadata,built=built)
            while proc.stdout.read(1024*1024): pass  # consume tar end padding
        finally: proc.stdout.close()
        if proc.wait()!=0:raise ValueError("docker save failed")
    return proof

