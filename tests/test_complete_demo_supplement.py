import json
import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from demo.generate import generate
from tests.fixtures.complete_demo_supplement import complete_batch, main


class FocusedDemoSupplementTests(unittest.TestCase):
    def test_ordinary_environment_refused_before_worker_import(self):
        with patch.dict(os.environ, {}, clear=True):
            with self.assertRaises(SystemExit):
                main()

    def test_only_same_partial_demo_delivery_completed(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            generate(root / "original", "complete")
            generate(root / "initial", "partial")
            focus = root / "focused"
            focus.mkdir()
            complete_batch(focus)
            original = root / "original" / "first" / "B-2026-12-08"
            partial = root / "initial" / "first" / "B-2026-12-08"
            paths = lambda d: {x.relative_to(d).as_posix(): x.read_bytes()
                               for x in d.rglob("*") if x.is_file()}
            actual = paths(focus)
            expected = {"B-2026-12-08/" + k: v for k, v in paths(original).items()}
            self.assertEqual(actual, expected)
            self.assertEqual(set(paths(original)) - set(paths(partial)),
                             {"payment-2.csv", "line-2.csv"})
            for name, raw in paths(partial).items():
                self.assertEqual(raw, paths(original)[name])
            manifest = json.loads(expected["B-2026-12-08/manifest.json"])
            self.assertEqual(manifest["store"], "B")


if __name__ == "__main__":
    unittest.main()
