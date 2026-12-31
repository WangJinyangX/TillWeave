"""Small, isolated two-date intake ledger; never reads daily data or model credentials."""
import json
import os
import tempfile
from pathlib import Path
from uuid import UUID

from demo.generate import delivery


def separate_product_gap(original, destination):
    # Preserve the exact controlled totals and original missing product declaration
    # across two legitimate, independently postable batches in the same window.
    data = json.loads((original / "manifest.json").read_bytes())
    for suffix, select, upload in (
        ("-totals", False, True), ("-products", True, False)
    ):
        batch = data["batch"] + suffix
        folder = destination / batch
        folder.mkdir(parents=True)
        files = [f for f in data["files"] if f["file"].startswith("line-") == select]
        assert files
        (folder / "manifest.json").write_text(
            json.dumps({**data, "batch": batch, "files": files}), encoding="utf-8")
        if upload:
            for entry in files:
                name = entry["file"]
                (folder / name).write_bytes((original / name).read_bytes())


def generate_cases(root):
    shops = ["A", "B", *[f"S{i}" for i in range(3, 11)]]
    cases = ("batch-complete", "batch-line-gap", "batch-total-gap")
    for source in cases:
        dest = root / source
        for i, shop in enumerate(shops, 1):
            for day, number, rice, returns in [(-7, 6, 2, 0), (0, 6+i, 3 if i%2 else 1, int(i%2==0))]:
                if source == "batch-line-gap" and shop == "S6" and day == 0:
                    staged = root / "unloaded-complete-line-fixture"
                    delivery(staged, shop, day, number, (rice, 0, 0), unit=719, returns=returns)
                    separate_product_gap(staged / "S6-2026-12-08", dest)
                    continue
                delivery(dest, shop, day, number, (rice, 0, 0), unit=719, returns=returns)
                if source == "batch-total-gap" and shop == "S6" and day == 0:
                    missing = (dest / (shop+"-2026-12-08") / "line-1.csv").resolve()
                    assert missing.is_relative_to(root.resolve()) and missing.is_file()
                    missing.unlink()  # Only the freshly generated synthetic file.
    return shops, cases


def main():
    if os.environ.get("TW_COVERAGE_FIXTURE") != "synthetic":
        raise SystemExit("isolated fixture only")
    import psycopg
    from demo.prepare import load
    from worker.publication import calculate, publish

    tenant = UUID("a0000000-0000-0000-0000-000000000001")
    with tempfile.TemporaryDirectory() as tmp, psycopg.connect(autocommit=True) as conn:
        root = Path(tmp)
        shops, cases = generate_cases(root)
        windows = []
        for source in cases:
            windows += load(conn, root / source, tenant, set(shops), source)
        # Two distinct input batches contribute to one publication window.
        publish(conn, tenant, calculate(conn, tenant, list(dict.fromkeys(windows))))


if __name__ == "__main__":
    main()
