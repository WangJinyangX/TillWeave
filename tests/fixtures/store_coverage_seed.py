"""Small, isolated two-date intake ledger; never reads daily data or model credentials."""
import os, tempfile
from pathlib import Path
from uuid import UUID
import psycopg
from demo.generate import delivery
from demo.prepare import load
from worker.publication import calculate, publish

if os.environ.get("TW_COVERAGE_FIXTURE") != "synthetic": raise SystemExit("isolated fixture only")
tenant=UUID("a0000000-0000-0000-0000-000000000001")
shops=["A","B",*[f"S{i}" for i in range(3,11)]]
with tempfile.TemporaryDirectory() as tmp, psycopg.connect(autocommit=True) as conn:
    root=Path(tmp)
    windows=[]
    for source in ("batch-complete","batch-line-gap"):
        for i,shop in enumerate(shops,1):
            dest=root/source
            for day,number,rice,returns in [(-7,6,2,0),(0,6+i,3 if i%2 else 1, int(i%2==0))]:
                delivery(dest,shop,day,number,(rice,0,0),unit=719,returns=returns)
                if source=="batch-line-gap" and shop=="S6" and day==0:
                    missing=(dest/(shop+"-2026-12-08")/"line-1.csv").resolve()
                    assert missing.is_relative_to(root.resolve()) and missing.is_file()
                    missing.unlink()  # withhold precisely the freshly generated synthetic line slice
        windows+=load(conn,dest,tenant,set(shops),source)
    publish(conn,tenant,calculate(conn,tenant,windows))
