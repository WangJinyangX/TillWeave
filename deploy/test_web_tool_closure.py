import json, tempfile, unittest
from pathlib import Path
from deploy import web_tool_closure as c


class WebClosureTest(unittest.TestCase):
    def test_each_native_stage_actually_invokes_the_compiler(self):
        import shlex
        f=(Path(__file__).resolve().parents[1]/"web/Dockerfile").read_text()
        for abi in ("gnu","musl"):
            stage=f.split(" AS css-"+abi+"\n",1)[1].split("\nFROM ",1)[0]
            calls=[shlex.split(l[4:].split(" && ",1)[0]) for l in stage.splitlines() if l.startswith("RUN ")]
            self.assertIn(["python3","/recipe/build_binding.py","/build/source.zip","/build/source",
                           "--abi",abi,"--evidence","/out/proof","--output","/out/lightningcss.node"],calls)

    def test_pagination_keeps_originals_and_separate_ecosystems(self):
        calls=[]
        def request(rows):
            calls.append(rows)
            raw=({"results":[{"vulns":[{"id":"EXAMPLE-A"}],"next_page_token":"second"},{}]} if len(calls)==1
                else {"results":[{"vulns":[{"id":"EXAMPLE-B"}]}]})
            return json.dumps(raw).encode()
        with tempfile.TemporaryDirectory() as root:
            dest=Path(root)/"out"
            r=c.audit([("crates.io","alpha","1"),("npm","alpha","1")],dest,request)
            self.assertEqual(r["rawFindings"],[["crates.io","alpha","1",["EXAMPLE-A","EXAMPLE-B"]]])
            self.assertEqual(r["coordinateCount"],2)
            self.assertEqual(calls[1][0]["page_token"],"second")
            self.assertEqual(len(list(dest.glob("*-response.json"))),2)

    def test_reject_missing_scope_or_infinite_pagination(self):
        for raw in [b'{"results":[]}',b'{"results":[{"unknown":"x"}]}',b'{"results":[{"next_page_token":"repeated"}]}']:
            with self.subTest(raw=raw),tempfile.TemporaryDirectory() as root,self.assertRaises(ValueError):
                c.audit([("crates.io","alpha","1")],Path(root)/"out",lambda rows:raw)

    def test_incomplete_compiler_binding_fails(self):
        root=Path(__file__).resolve().parents[1]
        with tempfile.TemporaryDirectory() as tmp:
            proof=Path(tmp); (proof/"receipt.json").write_text('{"sourceArchive":"not from accepted source"}')
            with self.assertRaisesRegex(ValueError,"scope"):
                c.checked(proof,"sha256:"+"0"*64,"gnu",root)


if __name__=="__main__":
    unittest.main()
