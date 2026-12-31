"""Actual TillWeave maintained build consumption identity; Linux-only, no provider/IO outside installed artifacts."""
import base64, csv, hashlib, importlib.metadata as im, io, json, os, pathlib, stat, struct, sys, zipfile
from pip._vendor.packaging.requirements import Requirement
from pip._vendor.packaging.tags import sys_tags
from pip._vendor.packaging.utils import canonicalize_name
from pip._vendor.packaging import __version__ as packaging_version
import pip

VERSIONS={'annotated-doc': '0.0.7', 'annotated-types': '0.8.0', 'anyio': '4.16.0', 'certifi': '2026.11.20', 'click': '8.5.1', 'fastapi': '0.141.1', 'h11': '0.16.0', 'httpcore': '1.0.9', 'httpx': '0.28.1', 'idna': '3.22', 'pydantic': '2.14.4', 'pydantic-core': '2.50.5+jy10.1', 'starlette': '1.10.0', 'typing-extensions': '4.16.0', 'typing-inspection': '0.4.5', 'uvicorn': '0.52.4'}
WHEEL=pathlib.Path("/reviewed-consumer/pydantic_core-2.50.5+jy10.1-cp313-cp313-musllinux_1_2_x86_64.whl")
WHEEL_SHA="900b7c6f3b59766fd2c9920c386d26d93eac8c23815515693c52f9007bac7988"
EXT="pydantic_core/_pydantic_core.cpython-313-x86_64-linux-musl.so"
GRAFT="pydantic_core.libs/libgcc_s-5ea51dd8.so.1"
ELFS={EXT:(5419225,"ad0b0c92cb1cab5a16967ef42a07b93337ef769890c9bdc2c90ecf6c171f6e5e"),GRAFT:(181737,"e8cafa985a8a31eab3f00569bfe3dbd52b4d02127e4f04792e8f80d6d98117aa")}

def need(ok,note):
    if not ok:raise ValueError(note)

def ident(path):
    st=path.lstat();need(stat.S_ISREG(st.st_mode) and not path.is_symlink(),"ordinary actual input")
    with path.open("rb") as f:
        before=os.fstat(f.fileno());digest=hashlib.file_digest(f,"sha256").hexdigest();after=os.fstat(f.fileno())
    need((before.st_dev,before.st_ino,before.st_size,before.st_mtime_ns)==(after.st_dev,after.st_ino,after.st_size,after.st_mtime_ns)==(st.st_dev,st.st_ino,st.st_size,st.st_mtime_ns),"same file digest")
    return {"bytes":st.st_size,"sha256":digest}

def exact_direct_origin(direct):
    # The only admitted local URI spellings differ in the wheel's single '+' byte.
    literal="file://"+WHEEL.as_posix()
    encoded=WHEEL.as_uri()
    url=direct.get("url") if type(direct) is dict else None
    archive=direct.get("archive_info") if type(direct) is dict else None
    hashes=archive.get("hashes") if type(archive) is dict else None
    direct_hash=hashes.get("sha256") if type(hashes) is dict else None
    is_literal=type(url) is str and url==literal
    is_encoded=type(url) is str and url==encoded
    exact_hash=type(direct_hash) is str and direct_hash==WHEEL_SHA
    need((is_literal or is_encoded) and exact_hash,
         "actual installed local artifact origin: literalPlus=%s encodedPlus=%s modernShaPresent=%s exactSha=%s"
         %(is_literal,is_encoded,direct_hash is not None,exact_hash))
    return "literal-plus" if is_literal else "percent-encoded-plus"

def verify():
    need(sys.platform=="linux" and sys.implementation.name=="cpython" and sys.version_info[:2]==(3,13) and os.uname().machine=="x86_64","actual consumer platform")
    tag="cp313-cp313-musllinux_1_2_x86_64"
    need(tag in {str(t) for t in sys_tags()},"actual installer musl compatibility")
    actual={name:im.distribution(name) for name in VERSIONS}
    need(all(canonicalize_name(d.metadata["Name"])==name and d.version==VERSIONS[name] for name,d in actual.items()),"exact effective package versions")
    edges=[]
    for name,d in actual.items():
        for raw in d.requires or ():
            r=Requirement(raw)
            if r.marker is not None and not r.marker.evaluate({"extra":""}):continue
            dep=canonicalize_name(r.name)
            need(dep in VERSIONS and r.url is None and r.specifier.contains(VERSIONS[dep],prereleases=True),"actual active dependency edge")
            edges.append({"from":name,"to":dep,"specifier":str(r.specifier),"marker":str(r.marker) if r.marker else None})
    need(len(edges)==22 and len({(x["from"],x["to"],x["specifier"],x["marker"]) for x in edges})==22,"actual active dependency graph size")
    outer=[x for x in edges if x["from"]=="pydantic" and x["to"]=="pydantic-core"]
    need(len(outer)==1,"actual outer Pydantic requires core")
    constraint=Requirement("pydantic-core"+outer[0]["specifier"]).specifier
    need(constraint.contains("2.50.5") and constraint.contains("2.50.5+jy10.1"),"actual PEP440 base/local compatibility")
    core=actual["pydantic-core"];root=pathlib.Path(core.locate_file("")).resolve()
    need(core.version=="2.50.5+jy10.1" and ident(WHEEL)=={"bytes":2377340,"sha256":WHEEL_SHA},"exact maintained wheel")
    direct=json.loads(core.read_text("direct_url.json"))
    origin_form=exact_direct_origin(direct)
    with zipfile.ZipFile(WHEEL) as z:
        names=z.namelist();need(len(names)==len(set(names))==12 and z.testzip() is None,"actual wheel CRC/member set")
        recname=next(x for x in names if x.endswith(".dist-info/RECORD"))
        rows=list(csv.reader(io.StringIO(z.read(recname).decode())))
        need(len(rows)==len(names) and all(len(row)==3 for row in rows) and {row[0] for row in rows}==set(names),"actual RECORD complete")
        for name,h,n in rows:
            rel=pathlib.PurePosixPath(name);need(not rel.is_absolute() and all(k not in (".","..") for k in rel.parts) and "\\" not in name,"safe wheel member")
            if name==recname:need(not h and not n,"RECORD self entry");continue
            b=z.read(name);digest=base64.urlsafe_b64encode(hashlib.sha256(b).digest()).decode().rstrip("=")
            loc=pathlib.Path(core.locate_file(name))
            need(h=="sha256="+digest and int(n)==len(b) and loc.resolve().is_relative_to(root) and ident(loc)=={"bytes":len(b),"sha256":hashlib.sha256(b).hexdigest()},"actual installed wheel payload/RECORD")
    installed={}
    for name,(size,sha) in ELFS.items():
        loc=pathlib.Path(core.locate_file(name));info=ident(loc)
        with loc.open("rb") as f:header=f.read(20)
        need(info=={"bytes":size,"sha256":sha} and header[:6]==b"\x7fELF\x02\x01" and struct.unpack_from("<HH",header,16)==(3,62),"actual native ELF")
        installed[name]=(loc.resolve(),info)
    import pydantic
    import pydantic_core
    import pydantic_core._pydantic_core as native
    need(pydantic.__version__=="2.14.4" and pydantic_core.__version__=="2.50.5" and pathlib.Path(native.__file__).resolve()==installed[EXT][0],"actual extension and runtime source identity")
    class Probe(pydantic.BaseModel):
        value: int
    need(Probe.model_validate({"value":"42"}).value==42,"minimal actual validation")
    mapped=set()
    for line in pathlib.Path("/proc/self/maps").read_text().splitlines():
        parts=line.split(None,5)
        if len(parts)==6 and parts[5].startswith("/") and not parts[5].endswith(" (deleted)"):
            mapped.add(pathlib.Path(parts[5]).resolve())
    need(all(loc in mapped and ident(loc)==info for loc,info in installed.values()),"actual loaded ext/graft same bytes")
    musl={loc for loc in mapped if loc.name in {"ld-musl-x86_64.so.1","libc.musl-x86_64.so.1"}}
    need(len(musl)==1,"actual external system musl")
    alp=pathlib.Path("/etc/alpine-release").read_text().strip()
    need(alp.startswith("3.25."),"actual TillWeave Alpine3.25 consumer")
    libc=next(iter(musl))
    return {"schema":"tillweave-maintained-native-build-consumer-actual-v1","platform":tag,"actualAlpineRelease":alp,
            "actualPython":sys.version.split()[0],"actualPipVersion":pip.__version__,"actualPep440ToolVersion":packaging_version,
            "actualDistributionVersions":VERSIONS,"actualActiveDependencyEdges":sorted(edges,key=lambda x:(x["from"],x["to"],x["specifier"])),
            "actualOuterCoreConstraint":outer[0]["specifier"],"actualCargoSourceRootVersion":"2.50.5",
            "actualMaintainedWheel":ident(WHEEL),"actualDirectWheelURIForm":origin_form,"actualWheelPayloadRegularFilesVerified":11,
            "actualNativeMembers":{k:v[1] for k,v in installed.items()},"actualExternalSystemMusl":{"path":str(libc),**ident(libc)},
            "actualMinimalNativeValidation":True,"actualProjectTestsStillRequired":True,"actualFullStageScanStillRequired":True,
            "publicDistributionAllowed":False,"formalCandidate":False}

if __name__=="__main__":
    print(json.dumps(verify(),sort_keys=True))
