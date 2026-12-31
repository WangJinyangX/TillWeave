"""Install the explicitly identified modified tool only into a fresh, verified build tree."""
import hashlib
import json
from pathlib import Path
import shutil
import sys


def sha(p):
    with p.open("rb") as f:
        return hashlib.file_digest(f,"sha256").hexdigest()


def install(root, delivered, receipt_dir, lock_inventory, receipt_path):
    recipe=json.loads(Path(__file__).with_name("materials.json").read_bytes())
    inventory=json.loads(lock_inventory.read_bytes())
    build=json.loads((receipt_dir/"receipt.json").read_bytes())
    libc=inventory["platform"]["libc"]
    abi={"glibc":"gnu","musl":"musl"}[libc]
    lock=root/"package-lock.json"
    if inventory["schema"]!="tillweave-physical-npm-lock-v1" or sha(lock)!=inventory["lockSha256"]:
        raise ValueError("Actual lock inventory not bound to checkout")
    if build["target"]!=recipe["abiTargets"][abi] or build["sourceArchive"]!=recipe["sourceSHA256"] or build["maintainedLock"]!=recipe["lockAfter"] or build["originalLock"]!=recipe["lockBefore"]:
        raise ValueError("Mismatched ABI, source archive, or modified lock")
    if build["sourceLicense"]!=recipe["sourceLicenseSHA256"] or sha(receipt_dir/"LICENSE")!=build["sourceLicense"]:
        raise ValueError("Upstream license differs")
    digest=sha(delivered)
    if digest!=build["nativeSha256"] or delivered.stat().st_size!=build["nativeBytes"] or delivered.is_symlink():
        raise ValueError("Modified binary does not match compiler receipt")
    name=f"lightningcss-linux-x64-{abi}"
    rel="node_modules/"+name
    key=f"lightningcss.linux-x64-{abi}.node"
    items=[x for x in inventory["packages"] if x["path"]==rel and x["name"]==name and x["version"]=="1.33.0"]
    if len(items)!=1 or [x["sha256"] for x in items[0]["files"] if x["path"]==key]!=[recipe["upstreamBindingSha256"][abi]]:
        raise ValueError("Missing physical upstream package inventory")
    dest=root/rel/key
    if dest.resolve()!=root.resolve()/rel/key or dest.is_symlink() or sha(dest)!=recipe["upstreamBindingSha256"][abi] or sha(dest)==digest:
        raise ValueError("Expected unchanged upstream binary in fresh build workspace")
    if receipt_path.exists() or not receipt_path.parent.is_dir():
        raise ValueError("Choose a new evidence receipt")
    # Never replace the public artifact or claim the modified file has its SRI.
    shutil.copyfile(delivered,dest)
    if sha(dest)!=digest:
        raise ValueError("Installed modified byte identity differs")
    record={"upstreamPackage":name,"upstreamVersion":"1.33.0","upstreamArtifactIntegrity":items[0]["artifact"]["integrity"],
            "fullOriginalInventorySha256":sha(lock_inventory),"originalNativeSha256":recipe["upstreamBindingSha256"][abi],
            "modifiedNativeSha256":digest,"compiledReceiptSha256":sha(receipt_dir/"receipt.json"),
            "sourceRevision":recipe["revision"],"modifiedCargoLock":build["maintainedLock"],"target":build["target"],"installedPath":rel+"/"+key}
    with receipt_path.open("x",encoding="utf8") as f:
        json.dump(record,f,indent=2);f.write("\n")


if __name__=="__main__":
    if len(sys.argv)!=6:
        raise SystemExit("Usage: install_binding.py NEW_PROJECT BUILT_NATIVE COMPILER_EVIDENCE UPSTREAM_INVENTORY NEW_RECEIPT")
    install(*(Path(v).resolve() for v in sys.argv[1:]))
