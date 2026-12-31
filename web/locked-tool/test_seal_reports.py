"""Synthetic, path-limited coverage tests. No personal credentials or external requests."""
import json
import tempfile
import unittest
from pathlib import Path
import seal_reports as sr
import host_node


class HostedReceipts(unittest.TestCase):
    def test_ubuntu_diversion_is_not_an_owner(self):
        line="diversion by libc6:amd64 from: /lib64/ld-linux-x86-64.so.2"
        out=host_node.parse_dpkg_owners([line,"libc6:amd64: /usr/lib64/ld-linux-x86-64.so.2"])
        self.assertEqual(out["owners"],["libc6:amd64"])
        self.assertEqual(out["diversions"],[line])
        self.assertEqual(out["paths"][0]["path"],"/usr/lib64/ld-linux-x86-64.so.2")
        with self.assertRaises(ValueError):host_node.parse_dpkg_owners(["unknown metadata"])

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
