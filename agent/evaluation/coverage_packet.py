"""Blinded, allowlisted output for independent grading of this synthetic trial only."""
import hashlib
import json
from pathlib import Path
import re


def project(card,report):
    t=card["trace"]
    rows=[]
    for row in report["rows"]:
        item={"code":row["store"]["code"]}
        for period in ("current","baseline"):
            item[period]={k:row[period]["amounts"][k] for k in ("paid","refund","net")}
        rows.append(item)
    facts={key:{k:f[k] for k in ("label","value","sku") if k in f and f[k] is not None}
           for key,f in card["facts"].items()}
    refs=t["refs"]
    if not isinstance(refs,list) or any(k not in facts for k in refs):
        raise ValueError("returned reference does not point to available evidence")
    return {"synthetic":True,"status":t["status"],"question":t["question"],"storeRows":rows,"facts":facts,
            "selectedReferences":refs,"proposedCheck":t.get("check"),"displayedNextCheck":card["nextCheck"],
            "actualCalls":[{"tool":x["tool"],"position":x["position"]} for x in t["tools"]],
            "metrics":{key:t.get(key) for key in ("requests","inputTokens","outputTokens","cachedTokens","elapsedMs")},
            "modelWasPresent":t.get("model") is not None}


def destination(root,trial):
    if not re.fullmatch(r"tillweave-app-test-[a-f0-9]{12}",trial):
        raise ValueError("expected this trial's opaque ephemeral label")
    root=Path(root).resolve(strict=True); base=root/".local"/"acceptance"
    for path in (base.parent,base):
        if path.is_symlink() or path.is_junction() or path.resolve()!=path:
            raise ValueError("blinded evidence must remain in the private project acceptance directory")
        path.mkdir(mode=0o700,exist_ok=True)
    packet=base/("independent-store-evidence-"+trial.rsplit("-",1)[1])
    packet.mkdir(mode=0o700,exist_ok=False)
    return packet


def record(out,case,data):
    if case not in {"case-5","case-6","case-10","missing","ownership-and-stale"}:raise ValueError("unknown case")
    payload=(json.dumps(data,ensure_ascii=False,sort_keys=True,separators=(",",":"))+"\n").encode()
    with (out/(case+".json")).open("xb") as f:f.write(payload)
    return hashlib.sha256(payload).hexdigest()
