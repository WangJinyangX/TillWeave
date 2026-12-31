"""Prepare only fixed TillWeave Agent dependency inputs, then verify them in the actual build.

Public asset transport adapted from the same owner ManuLattice maintained-native helper
(verified source SHA256 0d56590c57380b2c7b520d14854b064f6cd7da96d36256d68342a7fb67a524d6).
No provider calls, product release, arbitrary mirror, or dependency resolver fallback.
"""
import argparse
import hashlib
import http.client
import json
import os
from pathlib import Path, PurePosixPath
import zipfile
import re
import ssl
import stat
import sys
import urllib.error
import urllib.parse
import urllib.request

ROOT = Path(__file__).resolve().parents[1]
LOCK_FILE = Path(__file__).with_name("materials-lock.json")
LOCK_SHA256 = "6943164b2209b0fe89826f06af3785e1afd8dae58a2460c7cf215ebd7656171f"
NATIVE_ENV = "TW_AGENT_NATIVE_CONTEXT"
PURE_ENV = "TW_AGENT_WHEEL_CONTEXT"
DEFAULT_PARENT = ".local/release/maintained-agent-900b7c6f"

OWNER_REPO = "WangJinyangX/ManuLattice"
REPO_ID = 1481669416
TAG = "native-pydantic-core-2.50.5-jy10.1"
RELEASE_ID = 504700047
TAG_COMMIT = "972bf6bdc814e5318723270a28d696878c9880f3"
API = f"https://api.github.com/repos/{OWNER_REPO}"
CHUNK = 32 * 1024 * 1024
ROWS = (({'filename': 'pydantic_core-2.50.5+jy10.1-source-notices.zip', 'size': 111085004, 'sha256': 'be09264a557053e81cbd886d079709dd61cc2c2ab5459ea03d14e8a99c3f8ced'}, 974932540), ({'filename': 'pydantic_core-2.50.5+jy10.1-cp313-cp313-musllinux_1_2_x86_64.whl', 'size': 2377340, 'sha256': '900b7c6f3b59766fd2c9920c386d26d93eac8c23815515693c52f9007bac7988'}, 974991913))


def require(ok, category):
    if not ok:
        raise ValueError(category)


def public_url(row):
    return f"https://github.com/{OWNER_REPO}/releases/download/{TAG}/" + urllib.parse.quote(row["filename"], safe="")


def match_release(data):
    require(data.get("id") == RELEASE_ID and data.get("tag_name") == TAG
            and data.get("target_commitish") == TAG_COMMIT and data.get("draft") is False
            and data.get("prerelease") is True, "maintained-release-identity")
    assets = data.get("assets")
    require(isinstance(assets, list) and len(assets) == 2, "maintained-asset-roster")
    for row, asset_id in ROWS:
        matches = [a for a in assets if a.get("id") == asset_id]
        require(len(matches) == 1, "maintained-asset-id")
        a = matches[0]
        require(a.get("name") == row["filename"] and a.get("state") == "uploaded"
                and a.get("size") == row["size"] and a.get("digest") == "sha256:" + row["sha256"]
                and a.get("browser_download_url") == public_url(row), "maintained-asset-identity")


def match_tag(data):
    require(data.get("ref") == "refs/tags/" + TAG and data.get("object", {}).get("type") == "commit"
            and data["object"].get("sha") == TAG_COMMIT, "maintained-tag-identity")


def match_repo(data):
    require(data.get("id") == REPO_ID and data.get("full_name") == OWNER_REPO
            and data.get("private") is False, "maintained-public-repository")


def no_duplicates(pairs):
    result = {}
    for k, v in pairs:
        require(k not in result, "maintained-metadata-duplicate-key")
        result[k] = v
    return result


class NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


def request(opener, url, headers):
    try:
        return opener.open(urllib.request.Request(url, headers=headers), timeout=90)
    except urllib.error.HTTPError as exc:
        # Caller validates only fixed HTTP statuses or the one standard asset redirect.
        return exc


def metadata(opener, suffix):
    with request(opener, API + suffix, {"Accept": "application/vnd.github+json",
                                        "X-GitHub-Api-Version": "2022-11-28",
                                        "User-Agent": "TillWeave-maintained-dependency",
                                        "Cache-Control": "no-cache"}) as rsp:
        require(rsp.code == 200, "maintained-metadata-http")
        body = rsp.read(512 * 1024 + 1)
        require(len(body) <= 512 * 1024, "maintained-metadata-size")
        return json.loads(body, object_pairs_hook=no_duplicates)


def official_redirect(location):
    p = urllib.parse.urlsplit(location)
    return (p.scheme == "https" and p.netloc == "release-assets.githubusercontent.com"
            and not p.fragment and bool(p.query)
            and re.fullmatch(r"/github-production-release-asset(?:-[a-z0-9]+)?/"
                             rf"{REPO_ID}/[0-9A-Za-z-]+", p.path) is not None)


def asset_response(opener, url, headers):
    rsp = request(opener, url, headers)
    if rsp.code in (301, 302, 303, 307, 308):
        location = rsp.headers.get("Location", "")
        rsp.close()
        require(official_redirect(location), "maintained-asset-redirect")
        return request(opener, location, headers)
    return rsp


def response_identity(rsp, first, last, total, previous_etag):
    code = rsp.code
    require(code == 206 or (code == 200 and first == 0 and last == total - 1 and not previous_etag),
            f"maintained-asset-http-{code}")
    require(rsp.headers.get("Content-Length") == str(last - first + 1)
            and rsp.headers.get("Content-Encoding") in (None, "identity"), "maintained-asset-length")
    if code == 206:
        require(rsp.headers.get("Content-Range") == f"bytes {first}-{last}/{total}", "maintained-content-range")
    etag = rsp.headers.get("ETag")
    strong = isinstance(etag, str) and re.fullmatch(r'"[^"]+"', etag) is not None
    if code == 206 or previous_etag:
        require(strong and (previous_etag is None or etag == previous_etag), "maintained-asset-etag")
    return etag if strong else None


def ordinary(path, directory=False):
    for q in (*reversed(path.parents), path):
        st = q.lstat()
        require(not q.is_symlink() and not getattr(st, "st_file_attributes", 0) & 0x400
                and (stat.S_ISDIR(st.st_mode) if q != path or directory
                     else stat.S_ISREG(st.st_mode) and st.st_nlink == 1), "maintained-transport-path")
    return st


def same_fd_bytes(path, max_bytes):
    before = ordinary(path)
    key = lambda st: (st.st_dev,st.st_ino,st.st_mode,st.st_nlink,st.st_size,st.st_mtime_ns,st.st_ctime_ns)
    require(0 < before.st_size <= max_bytes, "agent-material-typed-size")
    with path.open("rb") as f:
        fd = os.fstat(f.fileno())
        require(key(before)[:6] == key(fd)[:6], "agent-material-typed-file")
        raw = f.read(max_bytes+1)
        require(len(raw) == before.st_size and key(before) == key(path.lstat())
                and key(fd) == key(os.fstat(f.fileno())), "agent-material-typed-drift")
    return raw


def identity(path, row):
    before = ordinary(path)
    key = lambda s: (s.st_dev, s.st_ino, s.st_mode, s.st_nlink, s.st_size, s.st_mtime_ns, s.st_ctime_ns)
    with path.open("rb") as f:
        fd = os.fstat(f.fileno())
        require(key(before)[:6] == key(fd)[:6] and fd.st_size == row["size"]
                and hashlib.file_digest(f, "sha256").hexdigest() == row["sha256"]
                and key(before) == key(path.lstat()) and key(fd) == key(os.fstat(f.fileno())),
                "maintained-transport-sha")


def download(opener, row, path, chunk=CHUNK):
    """Bounded public ranges; retain bytes already received within this invocation."""
    size = row["size"]
    etag = None
    offset = 0
    with path.open("xb") as output:
        while offset < size:
            last = min(offset + chunk - 1, size - 1)
            attempts = 0
            while offset <= last:
                attempts += 1
                require(attempts <= 3, "maintained-transport-interrupted")
                headers = {"User-Agent": "TillWeave-maintained-dependency",
                           "Range": f"bytes={offset}-{last}"}
                if etag:
                    headers["If-Range"] = etag
                start = offset
                with asset_response(opener, public_url(row), headers) as rsp:
                    etag = response_identity(rsp, offset, last, size, etag)
                    while offset <= last:
                        try:
                            body = rsp.read(min(1024 * 1024, last - offset + 1))
                        except (http.client.HTTPException, OSError):
                            # Only after a successfully verified actual response header.
                            break
                        if not body:
                            break
                        require(offset + len(body) <= last + 1, "maintained-range-overflow")
                        output.write(body)
                        offset += len(body)
                output.flush()
                if offset <= last:
                    require(etag is not None and offset >= start, "maintained-range-resume-identity")
        output.flush()
        os.fsync(output.fileno())
    identity(path, row)


def ensure_dir(path):
    if not path.exists():
        ensure_dir(path.parent)
        path.mkdir()
    ordinary(path, True)



def locked_manifest():
    raw = same_fd_bytes(LOCK_FILE, 128 * 1024)
    require(hashlib.sha256(raw).hexdigest() == LOCK_SHA256, "agent-materials-lock-sha")
    lock = json.loads(raw, object_pairs_hook=no_duplicates)
    require(lock["schema"] == "tillweave-maintained-agent-materials-v1", "agent-materials-lock-schema")
    assets = lock["nativeAssets"]["assetsInRequiredPreparationOrder"]
    require(len(assets) == 2 and all((a["name"], a["bytes"], a["sha256"], a["assetID"]) ==
            (b["filename"], b["size"], b["sha256"], i) for a, (b, i) in zip(assets, ROWS)),
            "agent-native-lock-binding")
    pure = lock["pureWheelOfficialRoster"]
    require(len(pure) == len({r["filename"] for r in pure}) == 15, "agent-pure-wheel-count")
    for r in pure:
        u = urllib.parse.urlsplit(r["url"])
        require(u.scheme == "https" and u.netloc == "files.pythonhosted.org" and not u.query and not u.fragment
                and re.fullmatch(r"/packages/[a-f0-9]{2}/[a-f0-9]{2}/[a-f0-9]+/[A-Za-z0-9_.+-]+\.whl", u.path)
                and u.path.rsplit("/", 1)[1] == r["filename"] and r["filename"].endswith("-py3-none-any.whl")
                and type(r["size"]) is int and 0 < r["size"] <= 2 * 1024 * 1024
                and re.fullmatch(r"[a-f0-9]{64}", r["sha256"]), "agent-pure-wheel-identity")
    return lock


def context_path(kind, root=ROOT, selected=None):
    require(kind in ("native", "pure"), "agent-context-kind")
    env = NATIVE_ENV if kind == "native" else PURE_ENV
    supplied = selected if selected is not None else os.environ.get(env)
    q = Path(supplied) if supplied else root / DEFAULT_PARENT / kind
    if not q.is_absolute():
        q = root / q
    require(q == Path(os.path.abspath(q)) and "\n" not in str(q) and "\r" not in str(q), "agent-context-path")
    return q


def exact_context(path, rows, *, check_files=True):
    ordinary(path, True)
    require({p.name for p in path.iterdir()} == {row["filename"] for row in rows}, "agent-exact-context-roster")
    if check_files:
        for row in rows:
            identity(path / row["filename"], row)
    return path


def prepare_native(root=ROOT, selected=None, opener=None):
    target = context_path("native", root, selected)
    rows = [row for row, _ in ROWS]
    if selected is not None or os.environ.get(NATIVE_ENV) or target.exists():
        return exact_context(target, rows)
    ordinary(root, True)
    ensure_dir(target.parent)
    staging = target.parent / "native-transport"
    ensure_dir(staging)
    require({p.name for p in staging.iterdir()} <= {r["filename"] for r in rows}, "agent-native-staging-roster")
    opener = opener or urllib.request.build_opener(NoRedirect(), urllib.request.HTTPSHandler(context=ssl.create_default_context()))
    match_repo(metadata(opener, ""))
    match_tag(metadata(opener, "/git/ref/tags/" + TAG))
    match_release(metadata(opener, "/releases/tags/" + TAG))
    # Source companion must be complete before the wheel is downloaded or admitted.
    for row in rows:
        q = staging / row["filename"]
        if q.exists():
            identity(q, row)
        else:
            download(opener, row, q)
    target.mkdir(exist_ok=False)
    ordinary(target, True)
    for row in rows:
        q = target / row["filename"]
        require(not q.exists(), "agent-native-overwrite")
        (staging / row["filename"]).rename(q)
    staging.rmdir()
    return exact_context(target, rows)


def download_pure(opener, row, target):
    with request(opener, row["url"], {"User-Agent": "TillWeave-maintained-dependency", "Accept-Encoding": "identity"}) as rsp:
        require(rsp.code == 200 and rsp.geturl() == row["url"]
                and rsp.headers.get("Content-Encoding") in (None, "identity")
                and rsp.headers.get("Content-Length") == str(row["size"]), "agent-public-wheel-http-identity")
        total = 0
        digest = hashlib.sha256()
        with target.open("xb") as out:
            while total < row["size"]:
                block = rsp.read(min(65536, row["size"] - total))
                require(bool(block), "agent-public-wheel-short")
                total += len(block)
                digest.update(block)
                out.write(block)
            require(not rsp.read(1) and digest.hexdigest() == row["sha256"], "agent-public-wheel-hash")
            out.flush()
            os.fsync(out.fileno())
    identity(target, row)


def prepare_pure(lock, root=ROOT, selected=None, opener=None):
    target = context_path("pure", root, selected)
    rows = lock["pureWheelOfficialRoster"]
    if selected is not None or os.environ.get(PURE_ENV) or target.exists():
        return exact_context(target, rows)
    ordinary(root, True)
    ensure_dir(target.parent)
    staging = target.parent / "pure-transport"
    ensure_dir(staging)
    require({p.name for p in staging.iterdir()} <= {r["filename"] for r in rows}, "agent-pure-staging-roster")
    opener = opener or urllib.request.build_opener(NoRedirect(), urllib.request.HTTPSHandler(context=ssl.create_default_context()))
    for row in rows:
        q = staging / row["filename"]
        if q.exists():
            identity(q, row)
        else:
            download_pure(opener, row, q)
    target.mkdir(exist_ok=False)
    ordinary(target, True)
    for row in rows:
        q = target / row["filename"]
        require(not q.exists(), "agent-pure-overwrite")
        (staging / row["filename"]).rename(q)
    staging.rmdir()
    return exact_context(target, rows)


def safe_member(n):
    p = PurePosixPath(n)
    require(n and p.parts and not p.is_absolute() and p.as_posix() == n and ".." not in p.parts
            and "\\" not in n and ":" not in n and not any(ord(c) < 32 or ord(c) == 127 for c in n),
            "agent-maintained-notice-path")
    return p


def companion_notices(bundle, lock):
    """Read only the finite source/notice role files from the exact public companion.

    The whole source companion digest is independently verified and the producer
    already verified its complete source roster. This build selects the 68 exact
    notice/provenance/native-SBOM files; no source tarball payload is extracted.
    """
    source, wheel = (x[0] for x in ROWS)
    co = lock["nativeAssets"]["sourceBundle"]
    x = ordinary(bundle)
    key = lambda st: (st.st_dev, st.st_ino, st.st_mode, st.st_size, st.st_mtime_ns, st.st_nlink)
    require(x.st_size == source["size"], "agent-companion-size")
    with bundle.open("rb") as stream:
        fd = os.fstat(stream.fileno())
        require(key(fd) == key(x) and hashlib.file_digest(stream,"sha256").hexdigest() == source["sha256"], "agent-companion-sha")
        stream.seek(0)
        with zipfile.ZipFile(stream) as z:
            members = {}
            folded = set()
            for a in z.infolist():
                n = a.filename
                safe_member(n)
                require(n.casefold() not in folded and not a.is_dir() and (a.external_attr >> 16) & 0o170000 == stat.S_IFREG,
                        "agent-companion-ordinary-member")
                folded.add(n.casefold())
                members[n] = a
            require(len(members) == co["memberCount"] == 204, "agent-companion-members")
            def read(n, size, h):
                a = members[n]
                require(a.file_size == size and 0 < size <= 1024 * 1024, "agent-notice-size")
                b = z.read(a)
                require(len(b) == size and hashlib.sha256(b).hexdigest() == h, "agent-notice-sha")
                return b
            manifest_raw = read("manifest.json", members["manifest.json"].file_size, co["manifestSHA256"])
            manifest = json.loads(manifest_raw, object_pairs_hook=no_duplicates)
            material = manifest["files"]
            require(len(material) == co["materialCount"] == 201 and set(members) == set(material)|{"manifest.json","NOTICE-ROLES.json","REBUILD.md"}
                    and manifest["wheel"]["sha256"] == wheel["sha256"] and manifest["wheel"]["bytes"] == wheel["size"], "agent-companion-wheel-binding")
            roles_raw = read("NOTICE-ROLES.json", members["NOTICE-ROLES.json"].file_size, co["noticeRolesSHA256"])
            roles = json.loads(roles_raw, object_pairs_hook=no_duplicates)["noticeRoles"]
            require(len(roles) == 157 and sum(r["ownerKind"]=="cargo-crate" for r in roles) == 152, "agent-notice-roles")
            selected = {"manifest.json":manifest_raw,"NOTICE-ROLES.json":roles_raw,"REBUILD.md":read("REBUILD.md", members["REBUILD.md"].file_size, co["rebuildSHA256"])}
            for r in roles:
                n = r["bodyPath"]
                a = material[n]
                require((a["bytes"],a["sha256"]) == (r["bytes"],r["sha256"]),"agent-notice-attribution")
                selected[n] = read(n,r["bytes"],r["sha256"])
            bodies = {n for n in material if n.startswith("notices/bodies/")}
            require(len(bodies)==59,"agent-notice-body-count")
            for n in bodies:
                a = material[n]
                selected[n] = read(n,a["bytes"],a["sha256"])
            a = material["sbom/native-graft.cdx.json"]
            require(a["sha256"] == lock["nativeGraftSBOMSha256"], "agent-native-graft-sbom")
            selected["sbom/native-graft.cdx.json"] = read("sbom/native-graft.cdx.json",a["bytes"],a["sha256"])
            require(len(selected)==68,"agent-exact-runtime-notice-roster")
        require(key(bundle.lstat())==key(x) and key(os.fstat(stream.fileno()))==key(fd)
                and bundle.lstat().st_ctime_ns==x.st_ctime_ns and os.fstat(stream.fileno()).st_ctime_ns==fd.st_ctime_ns, "agent-companion-drift")
    return selected


def notice_roster(selected):
    return {n:{"bytes":len(b),"sha256":hashlib.sha256(b).hexdigest()} for n,b in sorted(selected.items())}


def write_notices(path, selected):
    path.mkdir(parents=True, exist_ok=False)
    ordinary(path, True)
    for n,b in sorted(selected.items()):
        out = path / safe_member(n)
        out.parent.mkdir(parents=True,exist_ok=True)
        ordinary(out.parent,True)
        with out.open("xb") as f:
            f.write(b)
    verify_notice_tree(path, notice_roster(selected))


def verify_notice_tree(path, expected):
    ordinary(path, True)
    dirs = set()
    for n in expected:
        parents = safe_member(n).parents
        dirs.update(p.as_posix() for p in parents if p.as_posix() != ".")
    actual = set()
    actual_dirs = set()
    for current, children, files in os.walk(path, followlinks=False):
        base = Path(current)
        ordinary(base, True)
        for child in children:
            p = base / child
            ordinary(p, True)
            actual_dirs.add(p.relative_to(path).as_posix())
        for name in files:
            p=base/name
            n=p.relative_to(path).as_posix()
            require(n in expected and n not in actual,"agent-runtime-extra-notice")
            row=expected[n]
            identity(p, {"size":row["bytes"],"sha256":row["sha256"]})
            actual.add(n)
    require(actual==set(expected) and actual_dirs==dirs,"agent-runtime-notice-tree-closure")


def verify_build(native_context, pure_context, notices, *, lock=None):
    lock = lock or locked_manifest()
    rows = [row for row,_ in ROWS]
    exact_context(native_context, rows, check_files=False)
    identity(native_context/rows[1]["filename"], rows[1])
    exact_context(pure_context, lock["pureWheelOfficialRoster"])
    selected = companion_notices(native_context/rows[0]["filename"],lock)
    write_notices(notices,selected)
    return {"schema":"tillweave-agent-maintained-build-notice-observation-v1","materialLockSha256":LOCK_SHA256,
            "sourceCompanionSha256":rows[0]["sha256"],"wheelSha256":rows[1]["sha256"],
            "actualNoticeRoles":157,"actualNoticeBodyFiles":59,"actualNoticeFileCount":len(selected),
            "actualNoticeRoster":notice_roster(selected),"actualPureWheelCount":15,"promotionAllowed":False}


def main():
    parser=argparse.ArgumentParser()
    sub=parser.add_subparsers(dest="command",required=True)
    p=sub.add_parser("prepare");p.add_argument("--github-env",action="store_true")
    q=sub.add_parser("path");q.add_argument("kind",choices=("native","pure"))
    v=sub.add_parser("verify-build");v.add_argument("--native",type=Path,required=True);v.add_argument("--pure",type=Path,required=True);v.add_argument("--notices",type=Path,required=True)
    args=parser.parse_args()
    lock=locked_manifest()
    if args.command=="path":
        rows=[r for r,_ in ROWS] if args.kind=="native" else lock["pureWheelOfficialRoster"]
        print(exact_context(context_path(args.kind),rows));return
    if args.command=="verify-build":
        print(json.dumps(verify_build(args.native,args.pure,args.notices,lock=lock),sort_keys=True));return
    a=prepare_native();b=prepare_pure(lock)
    if args.github_env:
        with open(os.environ["GITHUB_ENV"],"a",encoding="utf8") as f:
            f.write(f"{NATIVE_ENV}={a}\n{PURE_ENV}={b}\n")
    print(json.dumps({NATIVE_ENV:str(a),PURE_ENV:str(b)},sort_keys=True))


if __name__=="__main__":
    try:
        main()
    except (OSError,ValueError,TypeError,KeyError,AttributeError,http.client.HTTPException,zipfile.BadZipFile):
        print("Maintained Agent material verification failed; no fallback is permitted.", file=sys.stderr)
        sys.exit(1)
