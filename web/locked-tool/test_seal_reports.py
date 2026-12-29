"""Synthetic, path-limited coverage tests. No personal credentials or external requests."""
import json
import tempfile
import unittest
from pathlib import Path
import seal_reports as sr


class HostedReceipts(unittest.TestCase):
    def test_aggregate_must_have_exact_originals(self):
        with tempfile.TemporaryDirectory() as tmp:
            base=Path(tmp)
            for k,names in sr.FILES.items():
                d=base/k;d.mkdir()
                for n in names: (d/n).write_bytes(n.encode())
            args=(base,"a"*40,"10","2")
            original=sr.manifest(*args,"success")
            self.assertEqual(len(original["files"]),sum(map(len,sr.FILES.values())))
            (base/"upstream/browser.json").unlink()
            with self.assertRaisesRegex(ValueError,"missing"):sr.manifest(*args,"success")
            self.assertNotIn("upstream/browser.json",sr.manifest(*args,"failure")["files"])
            (base/"upstream/unknown.txt").write_text("unapproved")
            with self.assertRaisesRegex(ValueError,"Unrecognized"):sr.manifest(*args,"failure")


if __name__=="__main__": unittest.main()
