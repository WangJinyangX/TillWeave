"""Synthetic tests for exact release input and both normal/build feature contexts."""
import hashlib
import importlib.util
import json
import unittest
from pathlib import Path
import tempfile
import zipfile
from unittest.mock import patch

file = Path(__file__).with_name("build_binding.py")
spec = importlib.util.spec_from_file_location("binding", file)
m = importlib.util.module_from_spec(spec)
spec.loader.exec_module(m)


class NativeSourceChecks(unittest.TestCase):
    def test_scoped_repeated_features(self):
        data=b"a v1.0.0|std,x\na v1.0.0|x\na v1.0.0|std,x (*)\n"
        self.assertEqual(m.graph(data),[["a","1.0.0",["std,x","x"]]])

    def test_graph_cannot_accept_unknown_format(self):
        with self.assertRaises(ValueError):
            m.graph(b"a 1.0.0 unknown\n")

    def test_package_old_identity_must_match(self):
        base='version = 3\n\n[[package]]\nname = "small"\nversion = "1.0.0"\nsource = "registry+https://github.com/rust-lang/crates.io-index"\nchecksum = "' + "1"*64 + '"\n'
        after=base.replace('1.0.0','1.0.1').replace("1"*64,"2"*64)
        recipe={"lockBefore":hashlib.sha256(base.encode()).hexdigest(),"lockAfter":hashlib.sha256(after.encode()).hexdigest(),
                "updates":[{"name":"small","from":"1.0.0","fromSHA256":"1"*64,"to":"1.0.1","toSHA256":"2"*64}]}
        self.assertEqual(m.apply_updates(base.encode(),recipe),after.encode())
        for key in ["lockBefore","lockAfter"]:
            with self.subTest(key=key), self.assertRaises(ValueError):
                m.apply_updates(base.encode(),{**recipe,key:"0"*64})
        with self.assertRaises(ValueError):
            m.apply_updates(base.encode(),{**recipe,"updates":[{**recipe["updates"][0],"fromSHA256":"3"*64}]})

    def test_archive_pinned_before_extraction(self):
        with tempfile.TemporaryDirectory() as d:
            root=Path(d)
            archive=root/"short.zip"
            archive.write_bytes(b"not the approved source")
            with self.assertRaises(ValueError):
                m.prepare(archive,root/"src")
            self.assertFalse((root/"src").exists())

    def test_source_cannot_escape_destination(self):
        with tempfile.TemporaryDirectory() as d:
            root=Path(d);z=root/"s.zip"
            with zipfile.ZipFile(z,"w") as f:
                f.writestr("lightningcss-unit/../outer","sample")
            recipe={**m.RECIPE,"sourceBytes":z.stat().st_size,"sourceSHA256":m.sha(z),"revision":"unit"}
            with patch.object(m,"RECIPE",recipe), self.assertRaises(ValueError):
                m.prepare(z,root/"src")
            self.assertFalse((root/"outer").exists())


if __name__=="__main__":
    unittest.main()
