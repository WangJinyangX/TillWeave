"""Authenticated synthetic 5/6/10-store receipt reconciliation and stale reference tests."""
from decimal import Decimal
from pathlib import Path
from coverage_packet import destination, project, record
import json, os, subprocess
from acceptance import MODEL, Session, wait_for_api
from candidate_guard import candidate_deadline, remaining, require_ephemeral_database

def amount(n):
    return format(Decimal(n)/100, ".2f")

def query(s, source, expected):
    resp=s.http.get(s.base+"/overview",params={"day":"2026-12-08","source":source})
    resp.raise_for_status(); report=resp.json()
    assert len(report["rows"])==expected
    p=s.base+"/inquiries"; obj=s.post(p,201,json={"trace":report["trace"]})
    return report, p+"/"+obj["id"], obj

def payload_bytes(batches):
    # Same serialization as the provider adapter's function_call_output, not a token or billing estimate.
    return sum(len(json.dumps(values,ensure_ascii=False).encode("utf-8")) for values in batches)

def evidence_comparison(session, path, inquiry, n, trace, facts):
    # Baseline v1.1.2 uses aggregate + every store for <=5, otherwise aggregate only.
    # Replay the unchanged, read-only legacy breakdown API on these very same version pairs.
    # This measures minimum required tool payload in both policies, not old live-model usage.
    previous=[0,*range(1,n+1)] if n<=5 else [0]
    old=[]
    for pos in previous:
        data=session.http.get(path+"/evidence/breakdown",params={"position":pos}).raise_for_status().json()
        assert data["scope"]==inquiry["scope"]
        old.append({f"breakdown.{pos}."+f["key"]:f["value"] for f in data["facts"]})
    new=[]
    for call in trace["tools"]:
        prefix=f'{call["tool"]}.{call["position"]}.'
        new.append({k:f["value"] for k,f in facts.items() if k.startswith(prefix)})
    assert len(new)==len(trace["tools"]) and all(new) and all(old)
    return {"baselineTag":"v1.1.2","baselineMethod":"same-snapshot required breakdown replay (no provider)",
            "baselineRequiredToolCalls":len(previous),"baselineGuaranteedStoreBreakdowns":len(previous)-1,
            "baselineRequiredToolOutputBytes":payload_bytes(old),"currentActualToolCalls":len(new),
            "currentVerifiedStoreBreakdowns":n,"currentActualToolOutputBytes":payload_bytes(new)}

def check_card(n, mode, packet=None):
    s=Session("coverage_"+str(n))
    report,path,inq=query(s,"batch-complete",n)
    card=s.ask("bounded-batch-"+str(n),path,inq,"explain")
    if packet is not None: record(packet,"case-"+str(n),project(card,report))
    t=card["trace"]; facts=card["facts"]
    if mode in {"existing-live-service","exact-candidate-live-service"}:
        # A fixture, different provider model or unmetered response is not live evidence.
        # Session.ask already printed the actual trace, also when this gate rejects it.
        assert t["model"]==MODEL and t["requests"]>0 and t["inputTokens"]>0 and t["outputTokens"]>0
    assert t["status"]=="complete" and t["tools"][0]=={"tool":"store_products","position":0}
    assert 1<=len(t["tools"])<=6 and t["requests"]==len(t["tools"])+1
    assert t["inputTokens"]>0 and t["elapsedMs"]<=30000 and "store_products.0.covered" in t["refs"]
    assert facts["store_products.0.covered"]["value"]==f"{n}/{n}" and card["nextCheck"] in ("stock_log","orders","refund_records","observe","none")
    paid=refund=0
    for j,row in enumerate(report["rows"],1):
        i={"A":1,"B":2}.get(row["store"]["code"])
        if i is None: i=int(row["store"]["code"][1:])
        prefix=f"store_products.0.s{j}_"; p=i*719;r=(i%2==0)*719
        paid+=p;refund+=r
        for key,want in (("paid",p),("refund",r),("net",p-r)):
            assert facts[prefix+key]["value"]==amount(want)
            assert Decimal(row["current"]["amounts"][key])-Decimal(row["baseline"]["amounts"][key])==Decimal(amount(want))
        sku={f["sku"]:f["value"] for k,f in facts.items() if k.startswith(prefix+"item_")}
        assert sku["RICE"]==amount(719 if i%2 else -719)
        assert sum(map(Decimal,sku.values()))+Decimal(facts[prefix+"other"]["value"])+Decimal(facts[prefix+"pending"]["value"])==Decimal(amount(p))
    assert [facts["compare.0."+k]["value"] for k in ("paid","refund","net")]==list(map(amount,[paid,refund,paid-refund]))
    print("COVERAGE", json.dumps({"stores":n,"providerMode":mode,"verifiedStores":n,"requests":t["requests"],
        "inputTokens":t["inputTokens"],"outputTokens":t["outputTokens"],"elapsedMs":t["elapsedMs"],
        "evidenceBytes":len(json.dumps(facts,ensure_ascii=False,separators=(",",":")).encode()),
        "selectedCheck":card["nextCheck"],"model":t["model"],
        "sameSnapshotEvidence":evidence_comparison(s,path,inq,n,t,facts)},separators=(",",":")),flush=True)
    return s,path

def main():
    mode=os.getenv("TW_COVERAGE_PROVIDER_MODE")
    if not __debug__ or mode not in {"isolated-fixture","existing-live-service","exact-candidate-live-service"}: raise SystemExit("synthetic mode required")
    db=os.environ["TW_COVERAGE_DB"]
    deadline=candidate_deadline()
    def timeout():
        return {"timeout":remaining(deadline)} if deadline is not None else {}
    def owned():
        if mode=="exact-candidate-live-service":
            project=os.environ["TW_CANDIDATE_TRIAL_PROJECT"]
            if deadline is None or db!=os.environ["TW_TEST_DB"] or os.environ.get("TW_AGENT_ACCEPTANCE")!="synthetic":
                raise ValueError("invalid exact candidate trial")
            require_ephemeral_database(db,project,deadline=deadline)
        else:
            # Require the precise integration shell's fresh, explicitly labelled tmpfs test DB.
            fmt='{{.Id}}|{{index .Config.Labels "io.tillweave.integration"}}|{{json .HostConfig.Tmpfs}}'
            ident,label,tmpfs=subprocess.check_output(["docker","inspect","--format",fmt,db],text=True,**timeout()).strip().split("|",2)
            assert ident==db and label==os.environ["TW_COVERAGE_LABEL"] and "/var/lib/postgresql" in json.loads(tmpfs)
    owned()
    def sql(statement):
        owned()
        subprocess.run(["docker","exec",db,"psql","-Xq","-v","ON_ERROR_STOP=1","-U","postgres","-d","tillweave","-c",statement],check=True,**timeout())
    owned()
    packet=(destination(Path(__file__).resolve().parents[2],os.environ["TW_CANDIDATE_TRIAL_PROJECT"])
            if mode=="exact-candidate-live-service" else None)
    test_scope=os.getenv("TW_COVERAGE_TEST_SCOPE","all")
    if test_scope not in {"all","negative"} or (test_scope=="negative" and mode!="isolated-fixture"):
        raise ValueError("negative-only checks are isolated fixture regressions")
    # The negative-only mode reconstitutes just the two successful cards needed
    # for permission and stale-reference tests; all real-provider runs remain full.
    wait_for_api(); runs={n:check_card(n,mode,packet) for n in ((6,10) if test_scope=="negative" else (5,6,10))}
    s,path=runs[6]
    totalreport,total,inq=query(s,"batch-total-gap",6)
    card=s.ask("bounded-batch-total-gap",total,inq,"explain")
    assert totalreport["comparable"]==5 and card["trace"]["status"]=="gap"
    assert card["trace"]["requests"]==0 and card["trace"]["model"] is None and card["nextCheck"] is None
    assert not any(k.startswith("store_products.") for k in card["facts"])
    gapreport,gap,inq=query(s,"batch-line-gap",6)
    assert gapreport["comparable"]==6
    card=s.ask("bounded-batch-line-gap",gap,inq,"explain")
    if packet is not None: record(packet,"missing",project(card,gapreport))
    assert card["trace"]["status"]=="product_gap" and card["trace"]["requests"]==0 and card["trace"]["model"] is None
    assert card["facts"]["store_products.0.covered"]["value"]=="5/6"
    assert card["nextCheck"] is None
    pos=next(i for i,row in enumerate(gapreport["rows"],1) if row["store"]["code"]=="S6")
    prefix=f"store_products.0.s{pos}_"
    assert "本期" in card["facts"][prefix+"gap"]["value"]
    assert not any(k.startswith(prefix+"item_") for k in card["facts"])
    assert any(k.endswith("_gap") and "本期" in v["value"] for k,v in card["facts"].items())
    # Negative cases on isolated synthetic identities and data only, after all business checks.
    sql("DELETE FROM tw.store_grant g USING tw.store s,tw.account a WHERE g.store_id=s.store_id AND g.account_id=a.account_id AND a.login='coverage_10' AND s.code='S10'")
    s10,p10=runs[10]
    for route in ("/answer","/evidence/store_products?position=0"):
        res=s10.http.get(p10+route);assert res.status_code==404 and '"facts"' not in res.text
    sql("INSERT INTO tw.store_calendar SELECT c.tenant_id,c.store_id,c.business_date,c.revision+1,c.region_id,c.shift_hours FROM tw.store_calendar c JOIN tw.store s USING(tenant_id,store_id) WHERE s.tenant_id='a0000000-0000-0000-0000-000000000001' AND s.code='S6' AND c.business_date='2026-12-08'")
    for route in ("/answer","/evidence/store_products?position=0"):
        res=s.http.get(path+route);assert res.status_code==409 and '"facts"' not in res.text
    if packet is not None:
        record(packet,"ownership-and-stale",{"synthetic":True,"revoked":{"answer":404,"newEvidence":404},
                                               "stale":{"answer":409,"newEvidence":409},"noFactsReturned":True})
        print("Retained synthetic blinded evidence:",packet.name,flush=True)
    print("COVERAGE missing=5/6 modelRequests=0; revoked=404; stale=409",flush=True)
    for c,_ in runs.values(): c.http.close()

if __name__=="__main__":main()
