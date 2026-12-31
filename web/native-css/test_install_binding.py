from pathlib import Path
import unittest,tempfile,json,hashlib,sys,types
from unittest.mock import patch
sys.path.insert(0,str(Path(__file__).resolve().parent))
import install_binding as target


class ReplacementIdentityTest(unittest.TestCase):
    def test_only_explicit_original_to_compiled_receipt(self):
        with tempfile.TemporaryDirectory() as tmp:
            base=Path(tmp);root=base/"workspace";root.mkdir();proof=base/"proof";proof.mkdir()
            lock=root/"package-lock.json";lock.write_bytes(b"synthetic lock")
            d=root/"node_modules/lightningcss-linux-x64-musl";d.mkdir(parents=True)
            old=d/"lightningcss.linux-x64-musl.node";old.write_bytes(b"synthetic upstream")
            new=base/"compiled.node";new.write_bytes(b"synthetic compiled")
            lic=proof/"LICENSE";lic.write_bytes(b"synthetic licence")
            inv=base/"inventory.json";inv.write_text(json.dumps({"schema":"tillweave-physical-npm-lock-v1","platform":{"libc":"musl"},"lockSha256":target.sha(lock),
              "packages":[{"path":"node_modules/lightningcss-linux-x64-musl","name":"lightningcss-linux-x64-musl","version":"1.33.0",
              "artifact":{"integrity":"synthetic-sri"},"files":[{"path":old.name,"sha256":target.sha(old)}]}]}))
            recipe={"abiTargets":{"musl":"linux-musl"},"sourceSHA256":"upstream-source","lockBefore":"before","lockAfter":"after","revision":"unit",
                    "sourceLicenseSHA256":target.sha(lic),"upstreamBindingSha256":{"musl":target.sha(old)}}
            (base/"materials.json").write_text(json.dumps(recipe))
            record={"target":"linux-musl","sourceArchive":"upstream-source","maintainedLock":"after","originalLock":"before","sourceLicense":target.sha(lic),
                    "nativeSha256":target.sha(new),"nativeBytes":new.stat().st_size}
            r=proof/"receipt.json";out=base/"result.json"
            with patch.object(target,"__file__",str(base/"install_binding.py")):
                for field in ("target","nativeSha256","maintainedLock","originalLock"):
                    with self.subTest(field=field),self.assertRaises(ValueError):
                        r.write_text(json.dumps({**record,field:"wrong"}));target.install(root,new,proof,inv,out)
                    self.assertEqual(old.read_bytes(),b"synthetic upstream")
                r.write_text(json.dumps(record));target.install(root,new,proof,inv,out)
                self.assertEqual(old.read_bytes(),new.read_bytes())
                self.assertNotEqual(json.loads(out.read_bytes())["originalNativeSha256"],json.loads(out.read_bytes())["modifiedNativeSha256"])
                with self.assertRaises(ValueError): target.install(root,new,proof,inv,base/"duplicate.json")

if __name__=="__main__": unittest.main()
