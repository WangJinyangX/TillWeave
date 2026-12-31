"""Restore only the B-store synthetic delivery normally completed by the initial browser suite."""
import os
import tempfile
from pathlib import Path
from uuid import UUID

from demo.generate import delivery


def complete_batch(root):
    # Identical batch, revision, store, date, and shards to demo.generate("complete").
    delivery(root, "B", 0, 90, split=True)


def main():
    if (os.environ.get("TW_COVERAGE_FIXTURE") != "synthetic"
            or os.environ.get("PGHOST") != "127.0.0.1"
            or os.environ.get("PGDATABASE") != "tillweave"
            or os.environ.get("PGUSER") != "tw_worker"):
        raise SystemExit("isolated synthetic worker fixture only")
    import psycopg
    from demo.prepare import load
    from worker.publication import calculate, publish

    tenant = UUID("a0000000-0000-0000-0000-000000000001")
    with tempfile.TemporaryDirectory() as tmp, psycopg.connect(autocommit=True) as conn:
        root = Path(tmp)
        complete_batch(root)
        (inventory,) = conn.execute(
            "SELECT to_regclass('tw.continuous_inventory') IS NOT NULL"
        ).fetchone()
        windows = load(conn, root, tenant, {"B"}, continuous_inventory=inventory)
        if len(windows) != 1:
            raise RuntimeError("Expected exactly one completed B delivery")
        publish(conn, tenant, calculate(conn, tenant, windows))


if __name__ == "__main__":
    main()
