from pathlib import Path
import tempfile
import unittest

from tests.fixtures.store_coverage_seed import generate_cases
from worker.quality import validate


def delivery_fixture(folder):
    return (folder / "manifest.json").read_bytes(), {
        p.name: p.read_bytes() for p in folder.glob("*.csv")
    }


class StoreGapFixtureTests(unittest.TestCase):
    def test_same_s6_amounts_but_two_distinct_valid_independent_batches(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            shops, cases = generate_cases(root)
            base = "S6-2026-12-08"
            full, complete_files = delivery_fixture(root / "batch-complete" / base)
            total, total_files = delivery_fixture(root / "batch-total-gap" / base)
            self.assertEqual(full, total)
            self.assertEqual(set(complete_files) - set(total_files), {"line-1.csv"})
            self.assertEqual(validate(total, total_files, set(shops)).missing, ("line-1.csv",))
            amounts, files = delivery_fixture(root / "batch-line-gap" / (base+"-totals"))
            products, missing_files = delivery_fixture(root / "batch-line-gap" / (base+"-products"))
            summary = validate(amounts, files, set(shops))
            absent = validate(products, missing_files, set(shops))
            original = validate(full, complete_files, set(shops))
            self.assertNotEqual(summary.manifest["batch"], absent.manifest["batch"])
            for name in ("source", "store", "revision", "start", "end", "deadline"):
                self.assertEqual(summary.manifest[name], original.manifest[name])
                self.assertEqual(absent.manifest[name], original.manifest[name])
            self.assertEqual(summary.missing, ())
            self.assertEqual(absent.missing, ("line-1.csv",))
            self.assertEqual(set(files), set(complete_files) - {"line-1.csv"})
            self.assertEqual(files, {k: complete_files[k] for k in files})
            self.assertEqual({f["file"] for f in summary.manifest["files"]}, set(files))
            self.assertEqual(absent.manifest["files"], [f for f in original.manifest["files"] if f["file"].startswith("line-")])
            self.assertEqual(len(list((root / "batch-line-gap").glob("*/manifest.json"))), 21)
            self.assertEqual(len(list((root / "batch-complete").glob("*/manifest.json"))), 20)
            self.assertEqual(len(list((root / "batch-total-gap").glob("*/manifest.json"))), 20)
            # All nineteen other source-window fixtures remain byte-identical.
            for child in (root / "batch-complete").iterdir():
                if child.name == base:
                    continue
                self.assertEqual(delivery_fixture(child), delivery_fixture(root / "batch-line-gap" / child.name))
                self.assertEqual(delivery_fixture(child), delivery_fixture(root / "batch-total-gap" / child.name))


if __name__ == "__main__":
    unittest.main()
