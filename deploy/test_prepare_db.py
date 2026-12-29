import copy
import hashlib
import json
import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from deploy import prepare_db as db

ID = "sha256:" + "a" * 64
LAYER = "sha256:" + "b" * 64
RECIPE = "c" * 64
REF = db.verified_ref(ID)
RAW = {"Id": ID, "RootFS": {"Layers": [LAYER]}, "Os": "linux", "Architecture": "amd64"}
IMAGE = {"id": ID, "ref": REF, "orderedDiffIds": [LAYER]}
RAW_REPORT = b'{"fixture":true}\n'
SCAN = {"reportSha256": hashlib.sha256(RAW_REPORT).hexdigest(), "exitCode": 0, "resultCount": 2,
        "packageCounts": {"os-pkgs": 17, "lang-pkgs": 3},
        "configurationChecks": {"passed": 0, "failed": 0},
        "findingCounts": {"Vulnerabilities": 0, "Secrets": 0, "Misconfigurations": 0}, "status": "clear"}
RECEIPT = {"schemaVersion": 1, "recipeSHA256": RECIPE, "scannerVersion": db.SCANNER_VERSION,
           "image": IMAGE, "scan": SCAN}


def inspect(*args):
    if args[-1] != REF:
        raise AssertionError("unexpected image inspection")
    return json.dumps(RAW)


def raw_scan(summary):
    def fake(scanner, kind, ref, path, selected, *, stage):
        path.write_bytes(RAW_REPORT)
        return summary
    return fake


class PrepareDatabaseTest(unittest.TestCase):
    def test_current_recipe_exact_allowlist(self):
        self.assertRegex(db.recipe_digest(), r"^[0-9a-f]{64}$")

    def test_missing_or_extra_recipe_file_fails(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory)
            for rel in db.INPUTS:
                p = path / rel
                p.parent.mkdir(parents=True, exist_ok=True)
                p.write_bytes(b"fixture")
            before = db.recipe_digest(path)
            (path / db.INPUTS[0]).write_bytes(b"changed")
            self.assertNotEqual(db.recipe_digest(path), before)
            extra = path / "unexpected"
            extra.write_bytes(b"fixture")
            with self.assertRaises(ValueError):
                db.recipe_digest(path)
            extra.unlink()
            (path / db.INPUTS[0]).unlink()
            with self.assertRaises(ValueError):
                db.recipe_digest(path)

    def test_valid_receipt_checks_actual_ref(self):
        self.assertEqual(db.require(RECEIPT, RECIPE, inspect), IMAGE)

    def test_wrong_recipe_or_scanner_or_schema_fails(self):
        for change in ({"recipeSHA256": "e"*64}, {"scannerVersion": "other"}, {"schemaVersion": True}, {"unknown": True}):
            with self.subTest(change=change), self.assertRaises(ValueError):
                db.require({**RECEIPT, **change}, RECIPE, inspect)

    def test_not_clear_or_missing_scope_or_missing_report_fails(self):
        for change in ({"exitCode": 1}, {"status": "findings"}, {"reportSha256": "bad"},
                       {"findingCounts": {"Vulnerabilities": 1, "Secrets": 0, "Misconfigurations": 0}},
                       {"packageCounts": {"os-pkgs": 0, "lang-pkgs": 9}},
                       {"packageCounts": {"os-pkgs": 17, "lang-pkgs": 0}},
                       {"findingCounts": {"Vulnerabilities": 0}}, {"resultCount": 0}):
            with self.subTest(change=change), self.assertRaises(ValueError):
                db.require({**RECEIPT, "scan": {**SCAN, **change}}, RECIPE, inspect)

    def test_reference_must_be_content_tag_and_real_identity(self):
        with self.assertRaises(ValueError):
            db.require({**RECEIPT, "image": {**IMAGE, "ref": "postgres:18.7"}}, RECIPE, inspect)
        for change in ({"Id": "sha256:"+"f"*64}, {"Architecture": "arm64"}, {"RootFS": {"Layers": ["sha256:"+"f"*64]}}, {"RootFS": None}):
            with self.subTest(change=change), self.assertRaises(ValueError):
                db.require(RECEIPT, RECIPE, lambda *a: json.dumps({**RAW, **change}))

    def test_prepare_uses_actual_build_scan_and_recheck(self):
        with tempfile.TemporaryDirectory() as directory:
            receipt = Path(directory)/"receipt.json"
            with patch.object(db, "recipe_digest", return_value=RECIPE), \
                    patch.object(db, "docker", side_effect=[ID, ""] ) as docker, \
                    patch.object(db, "identity", return_value=IMAGE) as actual, \
                    patch.object(db, "scan", side_effect=raw_scan(SCAN)) as scan:
                db.prepare("fixed-scanner", receipt)
                self.assertEqual(docker.call_count, 2)
                self.assertEqual(docker.call_args_list[0].args[:4], ("build", "--quiet", "--platform", "linux/amd64"))
                self.assertEqual(docker.call_args_list[1].args, ("tag", ID, REF))
                self.assertEqual(actual.call_count, 2)
                self.assertEqual(scan.call_args.args[:3], ("fixed-scanner", "image", REF))
                self.assertEqual(scan.call_args.args[4], IMAGE)
                self.assertEqual(scan.call_args.kwargs, {"stage": "db"})
            self.assertEqual(json.loads(receipt.read_text()), RECEIPT)
            raw = db.raw_report_path(receipt)
            self.assertEqual(raw.read_bytes(), RAW_REPORT)
            with patch.object(db, "recipe_digest", return_value=RECIPE):
                self.assertEqual(db.load_required(receipt, inspect), IMAGE)
                raw.write_bytes(b"changed")
                with self.assertRaisesRegex(ValueError, "digest mismatch"):
                    db.load_required(receipt, inspect)
                raw.unlink()
                with self.assertRaisesRegex(ValueError, "Missing original"):
                    db.load_required(receipt, inspect)

    def test_scan_or_image_change_cannot_produce_receipt(self):
        with tempfile.TemporaryDirectory() as directory:
            receipt = Path(directory)/"receipt.json"
            for number, (summary, identities) in enumerate((({**SCAN, "exitCode":1}, [IMAGE]), (SCAN, [IMAGE, {**IMAGE,"id":"sha256:"+"f"*64}]))):
                receipt = Path(directory)/f"receipt-{number}.json"
                with patch.object(db, "recipe_digest", return_value=RECIPE), \
                        patch.object(db, "docker", side_effect=[ID, ""]), \
                        patch.object(db, "identity", side_effect=identities), \
                        patch.object(db, "scan", side_effect=raw_scan(summary)):
                    with self.assertRaises(ValueError): db.prepare("fixed-scanner", receipt)
                    self.assertFalse(receipt.exists())
                    self.assertEqual(db.raw_report_path(receipt).read_bytes(), RAW_REPORT)

    def test_missing_receipt_prevents_test_and_existing_receipt_not_overwritten(self):
        with patch.dict(os.environ, {}, clear=True):
            with self.assertRaises(KeyError): db.main(["ref"])
        with tempfile.TemporaryDirectory() as directory:
            p = Path(directory)/"receipt.json"
            p.write_text("old")
            with patch.object(db, "docker") as docker:
                with self.assertRaises(ValueError): db.prepare("fixed-scanner", p)
                docker.assert_not_called()
            self.assertEqual(p.read_text(), "old")

    def test_containers_must_use_verified_real_image_id(self):
        with patch.dict(os.environ, {"TW_DB_VERIFICATION": "fixture"}), patch.object(db, "load_required", return_value=IMAGE), \
                patch.object(db, "docker", return_value=ID) as docker:
            db.main(["containers", "a"*64, "b"*64])
            self.assertEqual(docker.call_count, 2)
            docker.return_value = "sha256:" + "f"*64
            with self.assertRaises(ValueError): db.main(["containers", "a"*64])
            with self.assertRaises(ValueError): db.main(["containers", "not-an-id"])

    def test_original_workflow_has_one_gate_per_database_job_and_private_receipt(self):
        workflow = (db.ROOT / ".github/workflows/verify.yml").read_text(encoding="utf-8")
        action = (db.ROOT / ".github/actions/prepare-database/action.yml").read_text(encoding="utf-8")
        self.assertEqual(workflow.count("uses: ./.github/actions/prepare-database"), 4)
        self.assertIn("sha256sum --check", action)
        self.assertIn("python -m deploy.prepare_db prepare", action)
        self.assertNotIn("upload-artifact", action)
        self.assertNotIn("continue-on-error", action)


if __name__ == "__main__":
    unittest.main()
